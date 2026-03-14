"""
Bulk processor orchestrates the end-to-end pipeline:
1. Fetch HL queries from external API
2. Persist to DB with audit trail
3. Process each through the LangChain agent
4. Push responses back to external API
5. Update DB status and audit trail

Each bulk request gets a unique batch_id and is tracked in:
- bulk_query_report  (batch-level summary)
- bulk_query_audit   (per-record detail)
"""

import logging
import time
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession

from app import repository
from app.agent import process_hl_query
from app.config import get_settings
from app.database import async_session_factory
from app.external_api import HLQueryAPIClient, HLResponseAPIClient
from app.models import ProcessingStatus, generate_batch_id
from app.schemas import ResponsePushPayload

logger = logging.getLogger(__name__)
settings = get_settings()


def _elapsed(start: float) -> str:
    return f"{time.time() - start:.2f}s"


async def fetch_and_store_queries() -> str:
    """
    Step 1: Fetch bulk HL queries from external API and store them in DB.
    Creates a BulkQueryReport row and a BulkQueryAudit row per record.
    Returns the batch_id.
    """
    client = HLQueryAPIClient()
    batch_id = generate_batch_id()
    offset = 0
    total_stored = 0
    pipeline_start = time.time()

    # Create the batch report row
    async with async_session_factory() as session:
        async with session.begin():
            await repository.create_bulk_query_report(
                session,
                batch_id=batch_id,
                number_of_records=0,
                processed_records=0,
                success_count=0,
                failed_count=0,
            )

    try:
        while True:
            bulk_response = await client.fetch_bulk_queries(
                limit=settings.hl_fetch_limit, offset=offset
            )

            if not bulk_response.records:
                break

            async with async_session_factory() as session:
                async with session.begin():
                    for record in bulk_response.records:
                        # Skip duplicates
                        existing = await repository.get_hl_query_by_external_id(
                            session, record.id
                        )
                        if existing:
                            logger.info(f"Skipping duplicate external_id={record.id}")
                            continue

                        hl_query = await repository.create_hl_query(
                            session,
                            external_id=record.id,
                            account_number=record.account_number,
                            mobile_number=record.mobile_number,
                            case_number=record.case_number,
                            email_body=record.email_body,
                            status=ProcessingStatus.FETCHED,
                            batch_id=batch_id,
                        )

                        # Per-record audit row
                        await repository.create_bulk_query_audit(
                            session,
                            batch_id=batch_id,
                            case_number=record.case_number,
                            status=ProcessingStatus.FETCHED.value,
                            customer_query=record.email_body,
                        )

                        await repository.create_audit_log(
                            session,
                            hl_query_id=hl_query.id,
                            action="FETCHED_FROM_EXTERNAL_API",
                            new_status=ProcessingStatus.FETCHED.value,
                            details=f"Fetched in batch {batch_id}",
                        )
                        total_stored += 1

            if not bulk_response.has_more:
                break
            offset += settings.hl_fetch_limit

    except Exception:
        logger.exception("Error fetching HL queries from external API")
        async with async_session_factory() as session:
            async with session.begin():
                await repository.update_bulk_query_report(
                    session,
                    batch_id,
                    failed_reason="Failed to fetch from external API",
                    total_processing_time=_elapsed(pipeline_start),
                )
        raise

    # Update report with record count
    async with async_session_factory() as session:
        async with session.begin():
            await repository.update_bulk_query_report(
                session, batch_id, number_of_records=total_stored
            )

    logger.info(f"Batch {batch_id}: stored {total_stored} new HL queries")
    return batch_id


async def process_pending_queries(limit: int = 50) -> dict:
    """
    Step 2 & 3: Take FETCHED queries, run them through the agent, update status.
    Updates BulkQueryReport and BulkQueryAudit rows.
    Returns dict with counts per batch.
    """
    processed_count = 0
    success_count = 0
    failed_count = 0
    failed_reasons: list[str] = []

    # Fetch pending queries
    async with async_session_factory() as session:
        async with session.begin():
            pending = await repository.get_hl_queries_by_status(
                session, ProcessingStatus.FETCHED, limit=limit
            )
            query_data = [
                {
                    "id": q.id,
                    "account_number": q.account_number,
                    "mobile_number": q.mobile_number,
                    "email_body": q.email_body,
                    "case_number": q.case_number,
                    "external_id": q.external_id,
                    "batch_id": q.batch_id,
                }
                for q in pending
            ]

    # Group by batch_id for report updates
    batch_ids = set(q["batch_id"] for q in query_data)
    batch_counters: dict[str, dict] = {
        bid: {"processed": 0, "success": 0, "failed": 0, "reasons": []}
        for bid in batch_ids
    }

    for qdata in query_data:
        bid = qdata["batch_id"]
        record_start = time.time()
        try:
            # Mark as PROCESSING
            async with async_session_factory() as session:
                async with session.begin():
                    await repository.update_hl_query_status(
                        session, qdata["id"], ProcessingStatus.PROCESSING
                    )
                    await repository.create_audit_log(
                        session,
                        hl_query_id=qdata["id"],
                        action="AGENT_PROCESSING_STARTED",
                        old_status=ProcessingStatus.FETCHED.value,
                        new_status=ProcessingStatus.PROCESSING.value,
                    )

            # Call LangChain agent
            agent_result = await process_hl_query(
                account_number=qdata["account_number"],
                email_body=qdata["email_body"],
                mobile_number=qdata["mobile_number"],
            )

            detected_intent = agent_result.get("detected_intent", "")

            # Mark as AGENT_COMPLETED
            async with async_session_factory() as session:
                async with session.begin():
                    await repository.update_hl_query_status(
                        session,
                        qdata["id"],
                        ProcessingStatus.AGENT_COMPLETED,
                        agent_response=agent_result["result"],
                    )
                    tool_calls_str = ", ".join(
                        tc["tool"] for tc in agent_result.get("tool_calls", [])
                    )
                    await repository.create_audit_log(
                        session,
                        hl_query_id=qdata["id"],
                        action="AGENT_PROCESSING_COMPLETED",
                        old_status=ProcessingStatus.PROCESSING.value,
                        new_status=ProcessingStatus.AGENT_COMPLETED.value,
                        details=f"Tools called: {tool_calls_str}" if tool_calls_str else None,
                    )

                    # Update per-record audit
                    # Find the matching audit row by batch_id + case_number
                    audits = await repository.get_bulk_query_audits_by_batch(session, bid)
                    for a in audits:
                        if a.case_number == qdata["case_number"] and a.status != ProcessingStatus.AGENT_COMPLETED.value:
                            await repository.update_bulk_query_audit(
                                session,
                                a.query_id,
                                status=ProcessingStatus.AGENT_COMPLETED.value,
                                detected_intent=detected_intent,
                                response_timestamp=datetime.now(timezone.utc),
                            )
                            break

            processed_count += 1
            success_count += 1
            batch_counters[bid]["processed"] += 1
            batch_counters[bid]["success"] += 1

        except Exception as exc:
            logger.exception(f"Error processing HL query id={qdata['id']}")
            reason = str(exc)[:200]
            failed_count += 1
            batch_counters[bid]["processed"] += 1
            batch_counters[bid]["failed"] += 1
            batch_counters[bid]["reasons"].append(f"id={qdata['id']}: {reason}")

            async with async_session_factory() as session:
                async with session.begin():
                    await repository.update_hl_query_status(
                        session,
                        qdata["id"],
                        ProcessingStatus.FAILED,
                        error_message="Agent processing failed",
                    )
                    await repository.create_audit_log(
                        session,
                        hl_query_id=qdata["id"],
                        action="AGENT_PROCESSING_FAILED",
                        old_status=ProcessingStatus.PROCESSING.value,
                        new_status=ProcessingStatus.FAILED.value,
                        details="Agent processing failed",
                    )

                    # Update per-record audit
                    audits = await repository.get_bulk_query_audits_by_batch(session, bid)
                    for a in audits:
                        if a.case_number == qdata["case_number"] and a.status != ProcessingStatus.FAILED.value:
                            await repository.update_bulk_query_audit(
                                session,
                                a.query_id,
                                status=ProcessingStatus.FAILED.value,
                                response_timestamp=datetime.now(timezone.utc),
                            )
                            break

    # Update batch reports
    for bid, counters in batch_counters.items():
        async with async_session_factory() as session:
            async with session.begin():
                combined_reasons = "; ".join(counters["reasons"]) if counters["reasons"] else None
                await repository.update_bulk_query_report(
                    session,
                    bid,
                    processed_records=counters["processed"],
                    success_count=counters["success"],
                    failed_count=counters["failed"],
                    failed_reason=combined_reasons,
                )

    logger.info(
        f"Processed {processed_count}/{len(query_data)} queries "
        f"(success={success_count}, failed={failed_count})"
    )
    return {"processed": processed_count, "success": success_count, "failed": failed_count}


async def push_completed_responses(limit: int = 50) -> int:
    """
    Step 4: Push agent-completed responses to the external response API.
    Updates BulkQueryAudit status to RESPONSE_SENT.
    Returns the number of responses pushed.
    """
    response_client = HLResponseAPIClient()
    pushed_count = 0

    async with async_session_factory() as session:
        async with session.begin():
            completed = await repository.get_hl_queries_by_status(
                session, ProcessingStatus.AGENT_COMPLETED, limit=limit
            )
            completed_data = [
                {
                    "id": q.id,
                    "external_id": q.external_id,
                    "case_number": q.case_number,
                    "account_number": q.account_number,
                    "agent_response": q.agent_response,
                    "batch_id": q.batch_id,
                }
                for q in completed
            ]

    for qdata in completed_data:
        try:
            payload = ResponsePushPayload(
                external_id=qdata["external_id"],
                case_number=qdata["case_number"],
                account_number=qdata["account_number"],
                agent_response=qdata["agent_response"] or "",
            )
            await response_client.push_response(payload)

            async with async_session_factory() as session:
                async with session.begin():
                    await repository.update_hl_query_status(
                        session, qdata["id"], ProcessingStatus.RESPONSE_SENT
                    )
                    await repository.create_audit_log(
                        session,
                        hl_query_id=qdata["id"],
                        action="RESPONSE_PUSHED_TO_EXTERNAL_API",
                        old_status=ProcessingStatus.AGENT_COMPLETED.value,
                        new_status=ProcessingStatus.RESPONSE_SENT.value,
                    )

                    # Update per-record audit status
                    audits = await repository.get_bulk_query_audits_by_batch(
                        session, qdata["batch_id"]
                    )
                    for a in audits:
                        if a.case_number == qdata["case_number"] and a.status == ProcessingStatus.AGENT_COMPLETED.value:
                            await repository.update_bulk_query_audit(
                                session,
                                a.query_id,
                                status=ProcessingStatus.RESPONSE_SENT.value,
                                response_timestamp=datetime.now(timezone.utc),
                            )
                            break

            pushed_count += 1

        except Exception:
            logger.exception(f"Error pushing response for HL query id={qdata['id']}")
            async with async_session_factory() as session:
                async with session.begin():
                    await repository.update_hl_query_status(
                        session,
                        qdata["id"],
                        ProcessingStatus.FAILED,
                        error_message="Failed to push response to external API",
                    )
                    await repository.create_audit_log(
                        session,
                        hl_query_id=qdata["id"],
                        action="RESPONSE_PUSH_FAILED",
                        old_status=ProcessingStatus.AGENT_COMPLETED.value,
                        new_status=ProcessingStatus.FAILED.value,
                        details="Failed to push response to external API",
                    )

    logger.info(f"Pushed {pushed_count}/{len(completed_data)} responses to external API")
    return pushed_count


async def run_full_pipeline() -> dict:
    """
    Execute the complete bulk processing pipeline:
    1. Fetch from external API → DB  (creates BulkQueryReport)
    2. Process via LangChain Agent   (updates report + per-record audit)
    3. Push responses back           (finalises report timing)
    """
    logger.info("Starting full bulk processing pipeline...")
    pipeline_start = time.time()

    try:
        batch_id = await fetch_and_store_queries()
    except Exception:
        logger.exception("Pipeline failed at fetch stage")
        batch_id = "FETCH_FAILED"

    process_result = await process_pending_queries()
    pushed = await push_completed_responses()

    # Finalise timing on all batches that were touched
    if batch_id != "FETCH_FAILED":
        async with async_session_factory() as session:
            async with session.begin():
                await repository.update_bulk_query_report(
                    session,
                    batch_id,
                    response_timestamp=datetime.now(timezone.utc),
                    total_processing_time=_elapsed(pipeline_start),
                )

    result = {
        "batch_id": batch_id,
        "queries_processed_by_agent": process_result.get("processed", 0) if isinstance(process_result, dict) else process_result,
        "success_count": process_result.get("success", 0) if isinstance(process_result, dict) else 0,
        "failed_count": process_result.get("failed", 0) if isinstance(process_result, dict) else 0,
        "responses_pushed": pushed,
        "total_processing_time": _elapsed(pipeline_start),
    }
    logger.info(f"Pipeline complete: {result}")
    return result
