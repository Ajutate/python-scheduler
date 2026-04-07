"""
Bulk processor orchestrates the end-to-end pipeline:
1. Fetch queries from external API
2. Persist to BulkQueryAudit (single source of truth)
3. Process each through the LangChain agent
4. Push responses back to external API

Each bulk request gets a unique batch_id and is tracked in:
- bulk_query_report  (batch-level summary)
- bulk_query_audit   (per-record detail)
"""

import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime

from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from app import repository
from app.agent import process_hl_query
from app.config import get_settings
from app.database import session_factory
from app.external_api import SFPullAPIClient, SFPushAPIClient
from app.simple_llm import process_simple_llm_query
from app.models import IST, ProcessingStatus, generate_batch_id
from app.schemas import ResponsePushPayload

logger = logging.getLogger(__name__)
settings = get_settings()


def _elapsed(start: float) -> str:
    return f"{time.time() - start:.2f}s"


@retry(
    retry=retry_if_exception_type(Exception),
    wait=wait_exponential(multiplier=1, min=2, max=30),
    stop=stop_after_attempt(3),
    reraise=True,
)
def _bulk_push_with_retry(
    response_client: SFPushAPIClient, payloads: list[ResponsePushPayload]
) -> dict:
    """Push all pending responses in a single bulk call with exponential-backoff retry."""
    return response_client.push_responses_bulk(payloads)


def requeue_stuck_queries(limit: int | None = None) -> int:
    """
    Reaper: find BulkQueryAudit records stuck in INITIATED longer than the configured
    timeout and reset their status to NULL so they are picked up again.
    Returns the number of records requeued.
    """
    if limit is None:
        limit = settings.stuck_requeue_limit

    with session_factory() as session:
        with session.begin():
            stuck = repository.get_stuck_processing_audits(
                session,
                older_than_minutes=settings.stuck_processing_timeout_minutes,
                limit=limit,
            )
            stuck_ids = [a.query_id for a in stuck]

    if not stuck_ids:
        return 0

    logger.warning(
        f"Found {len(stuck_ids)} stuck INITIATED records "
        f"(timeout={settings.stuck_processing_timeout_minutes}min) — "
        f"attempting requeue. query_ids={stuck_ids}"
    )
    requeued = 0
    for qid in stuck_ids:
        try:
            with session_factory() as session:
                with session.begin():
                    repository.update_bulk_query_audit(
                        session,
                        qid,
                        status=None,
                        updated_at=datetime.now(IST),
                        error_message=(
                            f"Requeued after exceeding "
                            f"{settings.stuck_processing_timeout_minutes}min timeout"
                        ),
                    )
            requeued += 1
        except Exception:
            logger.exception(f"Failed to requeue stuck query_id={qid}")

    logger.warning(f"Requeued {requeued}/{len(stuck_ids)} stuck INITIATED records")
    return requeued


_AGENTS: tuple[str, ...] = tuple(settings.agent_ids)  # configurable round-robin agent assignment


def fetch_and_store_queries() -> str:
    """
    Fetch bulk queries from external API and store one BulkQueryAudit row per record.
    Creates a BulkQueryReport for batch-level tracking.
    Returns the batch_id.
    """
    client = SFPullAPIClient()
    batch_id = generate_batch_id()
    total_stored = 0
    duplicate_skipped = 0
    pipeline_start = time.time()

    try:
        bulk_response = client.fetch_bulk_queries(limit=settings.sf_hl_fetch_limit)

        agent_idx = 0  # round-robin position across this batch

        with session_factory() as session:
            with session.begin():
                for record in bulk_response.records:
                    # Each record gets its own savepoint so one bad insert
                    # doesn't roll back the entire batch.
                    try:
                        with session.begin_nested():
                            # Guard 1: skip exact external_id duplicates
                            existing = repository.get_audit_by_external_id(
                                session, record.id
                            )
                            if existing:
                                logger.info(f"Skipping duplicate external_id={record.id}")
                                continue

                            # Guard 2: skip (case_number + no_of_interactions) exact duplicates
                            if record.no_of_interactions is not None:
                                iter_dup = repository.get_audit_by_case_number_and_iteration(
                                    session, record.case_number, record.no_of_interactions
                                )
                                if iter_dup:
                                    logger.warning(
                                        f"Skipping duplicate (case_number={record.case_number}, "
                                        f"no_of_interactions={record.no_of_interactions}) — "
                                        f"already exists as query_id={iter_dup.query_id}"
                                    )
                                    duplicate_skipped += 1
                                    continue

                            # Guard 3: skip same case_number within dedup window
                            recent = repository.get_recent_audit_by_case_number(
                                session,
                                record.case_number,
                                within_minutes=settings.case_number_dedup_window_minutes,
                            )
                            if recent:
                                logger.warning(
                                    f"Skipping case_number={record.case_number} "
                                    f"(external_id={record.id}) — already in DB within "
                                    f"{settings.case_number_dedup_window_minutes}min window "
                                    f"(query_id={recent.query_id}, status={recent.status})"
                                )
                                continue

                            repository.create_bulk_query_audit(
                                session,
                                batch_id=batch_id,
                                external_id=record.id,
                                case_number=record.case_number,
                                account_number=record.account_number,
                                mobile_number=record.mobile_number,
                                customer_query=record.email_body,
                                agent_id=_AGENTS[agent_idx % len(_AGENTS)],
                                create_timestamp=datetime.now(IST),
                                sf_status="PULL",
                                no_of_interactions=record.no_of_interactions,
                            )
                            total_stored += 1
                            agent_idx += 1
                    except Exception:
                        logger.exception(
                            f"Failed to store record external_id={record.id}, "
                            f"case_number={record.case_number} — savepoint rolled back, "
                            f"continuing with remaining records"
                        )

    except Exception as exc:
        logger.exception("Error fetching queries from external API")
        # Create the report row now so the failure is recorded
        error_detail = str(exc)[:500]
        with session_factory() as session:
            with session.begin():
                repository.create_bulk_query_report(
                    session,
                    batch_id=batch_id,
                    number_of_records=0,
                    processed_records=0,
                    success_count=0,
                    failed_count=0,
                    failed_reason=error_detail,
                )
        raise

    # API call succeeded — create the report row with actual counts
    with session_factory() as session:
        with session.begin():
            repository.create_bulk_query_report(
                session,
                batch_id=batch_id,
                number_of_records=total_stored,
                processed_records=0,
                success_count=0,
                failed_count=0,
                duplicate_count=duplicate_skipped,
            )

    logger.info(f"Batch {batch_id}: stored {total_stored} new records, duplicate_skipped={duplicate_skipped}")
    return batch_id


def _process_single_query(qdata: dict) -> dict:
    """
    End-to-end processing of a single record:
    1. Mark INITIATED in DB (with request_timestamp).
    2. Call the LLM agent.
    3. Write SUCCESS/FAILED result to DB immediately.
    Returns a summary dict for batch-level aggregation.
    """
    query_id = qdata["query_id"]

    # ── Step 1: Mark INITIATED ──
    try:
        with session_factory() as session:
            with session.begin():
                repository.update_bulk_query_audit(
                    session,
                    query_id,
                    status=ProcessingStatus.INITIATED.value,
                    request_timestamp=datetime.now(IST),
                    updated_at=datetime.now(IST),
                )
    except Exception:
        logger.exception(f"Failed to mark INITIATED for query_id={query_id}")
        return {
            "query_id": query_id, "batch_id": qdata["batch_id"],
            "case_number": qdata["case_number"], "external_id": qdata["external_id"],
            "account_number": qdata["account_number"], "success": False,
        }

    # ── Step 2: Run LLM (simple or full agent based on no_of_interactions) ──
    record_start = time.time()
    iteration = qdata.get("no_of_interactions")
    use_simple_llm = iteration is None or iteration == 0
    try:
        if use_simple_llm:
            logger.info(
                f"no_of_interactions={iteration} — using simple LLM (intent-only) "
                f"for query_id={query_id}"
            )
            agent_result = process_simple_llm_query(
                account_number=qdata["account_number"],
                email_body=qdata["email_body"],
                mobile_number=qdata["mobile_number"],
            )
        else:
            logger.info(
                f"no_of_interactions={iteration} — using full agent (with tools) "
                f"for query_id={query_id}"
            )
            agent_result = process_hl_query(
                account_number=qdata["account_number"],
                email_body=qdata["email_body"],
                mobile_number=qdata["mobile_number"],
            )
        tool_calls = agent_result.get("tool_calls", [])
        tool_results = agent_result.get("tool_results", [])
        intent_map = agent_result.get("detected_intent") or {"valid_intent": [], "invalid_intent": []}
        result = {
            "query_id": query_id, "batch_id": qdata["batch_id"],
            "case_number": qdata["case_number"], "external_id": qdata["external_id"],
            "account_number": qdata["account_number"], "success": True,
            "new_status": ProcessingStatus.SUCCESS.value,
            "agent_response": agent_result["result"], "error_message": None,
            "detected_intent": json.dumps(intent_map),
            "intent_is_valid": "VALID" if agent_result.get("intent_valid") else "INVALID",
            "tool_used_json": json.dumps(tool_calls),
            "tool_response_json": json.dumps(tool_results),
            "processing_time": _elapsed(record_start),
        }
    except Exception as exc:
        logger.exception(
            f"LLM agent failed — query_id={query_id}, "
            f"case_number={qdata['case_number']}, account_number={qdata['account_number']}"
        )
        result = {
            "query_id": query_id, "batch_id": qdata["batch_id"],
            "case_number": qdata["case_number"], "external_id": qdata["external_id"],
            "account_number": qdata["account_number"], "success": False,
            "new_status": ProcessingStatus.FAILED.value, "agent_response": None,
            "error_message": str(exc)[:500],
            "detected_intent": None, "intent_is_valid": None, "tool_used_json": None, "tool_response_json": None,
            "processing_time": _elapsed(record_start),
        }

    # ── Step 3: Write result to DB immediately ──
    try:
        with session_factory() as session:
            with session.begin():
                repository.bulk_update_audit_results(session, [result])
    except Exception:
        logger.exception(
            f"Failed to write result for query_id={query_id} — "
            f"falling back to FAILED status"
        )
        try:
            with session_factory() as session:
                with session.begin():
                    repository.update_bulk_query_audit(
                        session,
                        query_id,
                        status=ProcessingStatus.FAILED.value,
                        error_message="Result write failed; marked FAILED by fallback",
                        updated_at=datetime.now(IST),
                    )
        except Exception:
            logger.exception(
                f"Fallback FAILED write also failed for query_id={query_id} — "
                f"record will remain INITIATED until the alloter reaper rescues it"
            )

    return result


def process_pending_queries(agent_id: str, limit: int | None = None) -> dict:
    """
    Pick up records assigned to `agent_id` with status IS NULL, process them through
    the LLM agent (thread-pool bounded).  Each record writes its own SUCCESS/FAILED
    to DB immediately inside _process_single_query, so at most `parallel_workers`
    records are INITIATED at any time.
    Returns dict with total counts.
    """
    if limit is None:
        limit = settings.agent_query_limit

    with session_factory() as session:
        with session.begin():
            query_data = repository.get_pending_queries_for_agent(
                session, agent_id=agent_id, limit=limit
            )

    if not query_data:
        return {"processed": 0, "success": 0, "failed": 0}

    results: list[dict] = []
    with ThreadPoolExecutor(max_workers=settings.parallel_workers) as executor:
        futures = {executor.submit(_process_single_query, qdata): qdata for qdata in query_data}
        for future in as_completed(futures):
            try:
                results.append(future.result())
            except Exception as exc:
                qdata = futures[future]
                logger.exception(
                    f"Unhandled thread error — query_id={qdata['query_id']}, "
                    f"case_number={qdata.get('case_number')}, account_number={qdata.get('account_number')}"
                )
                results.append({
                    "query_id": qdata["query_id"], "batch_id": qdata["batch_id"],
                    "case_number": qdata["case_number"], "external_id": qdata["external_id"],
                    "account_number": qdata["account_number"], "success": False,
                })

    # Aggregate counters and update BulkQueryReport per batch
    batch_counters: dict[str, dict] = {}
    for r in results:
        bid = r["batch_id"]
        if bid not in batch_counters:
            batch_counters[bid] = {"processed": 0, "success": 0, "failed": 0, "reasons": []}
        batch_counters[bid]["processed"] += 1
        if r["success"]:
            batch_counters[bid]["success"] += 1
        else:
            batch_counters[bid]["failed"] += 1
            if r.get("error_message"):
                batch_counters[bid]["reasons"].append(
                    f"query_id={r['query_id']}: {r['error_message']}"
                )

    success_count = sum(1 for r in results if r["success"])
    failed_count = len(results) - success_count

    for bid, counters in batch_counters.items():
        with session_factory() as session:
            with session.begin():
                combined_reasons = "; ".join(counters["reasons"]) if counters["reasons"] else None
                repository.update_bulk_query_report(
                    session, bid,
                    processed_records=counters["processed"],
                    success_count=counters["success"],
                    failed_count=counters["failed"],
                    failed_reason=combined_reasons,
                    response_timestamp=datetime.now(IST),
                )

    logger.info(
        f"agent_id={agent_id}: processed {len(results)} queries "
        f"(success={success_count}, failed={failed_count})"
    )
    return {"processed": len(results), "success": success_count, "failed": failed_count}


def push_pending_responses(agent_id: str, limit: int | None = None) -> int:
    """
    Push all pending `PULL` BulkQueryAudit rows for `agent_id` to the external API,
    then set sf_status = 'PUSH' for every successfully sent record.
    Returns the number of records pushed.
    """
    if limit is None:
        limit = settings.push_batch_limit
    response_client = SFPushAPIClient()

    with session_factory() as session:
        with session.begin():
            pending_audits = repository.get_audit_records_pending_push(
                session, agent_id=agent_id, limit=limit
            )
            audit_data = [
                {
                    "query_id": a.query_id,
                    "status": a.status,
                    "agent_response": a.response,
                    "intent_is_valid": a.intent_is_valid,
                }
                for a in pending_audits
            ]

    if not audit_data:
        return 0

    payloads = [
        ResponsePushPayload(
            AgentAssistStatus_c="valid" if a["intent_is_valid"] == "VALID" else "invalid",
            AgentAssistResponse__c=a["agent_response"],
            AgentAssistFlag__c="C" if a["status"] == ProcessingStatus.SUCCESS.value else "F",
        )
        for a in audit_data
    ]

    pushed_ids = [a["query_id"] for a in audit_data]
    for a in audit_data:
        logger.info(
            f"Push payload — query_id={a['query_id']}, "
            f"status={a['status']}, "
            f"intent_is_valid={a['intent_is_valid']}, "
            f"agent_response={str(a['agent_response'])[:300]}"
        )
    try:
        _bulk_push_with_retry(response_client, payloads)
    except Exception:
        logger.exception(
            f"Bulk push API call failed — {len(payloads)} records will remain sf_status=PULL. "
            f"query_ids={pushed_ids}"
        )
        return 0

    try:
        with session_factory() as session:
            with session.begin():
                repository.bulk_mark_push_flag(session, pushed_ids)
    except Exception:
        logger.exception(
            f"Push API call succeeded but failed to mark sf_status=PUSH — "
            f"{len(pushed_ids)} records may be double-pushed on next run. "
            f"query_ids={pushed_ids}"
        )
        return 0

    logger.info(f"Bulk-pushed {len(payloads)} responses and marked sf_status=PUSH")
    return len(payloads)


def run_alloter_pipeline() -> str:
    """
    Alloter pipeline:
    1. Requeue stuck INITIATED records (reset status to NULL).
    2. Check if >= sf_hl_fetch_limit unprocessed (status IS NULL) records already exist;
       if so, skip the pull API call to avoid overwhelming the queue.
    3. Fetch queries from external API â†’ BulkQueryAudit (with round-robin agent_id).
    Returns the batch_id (or 'SKIPPED_QUEUE_FULL' / 'FETCH_FAILED' on skip/error).
    """
    logger.info("Alloter pipeline starting...")
    requeue_stuck_queries()

    with session_factory() as session:
        with session.begin():
            pending_count = repository.count_unprocessed_audits(session)

    if pending_count >= settings.sf_hl_fetch_limit:
        logger.info(
            f"Skipping pull API — {pending_count} unprocessed records already in DB "
            f"(threshold={settings.sf_hl_fetch_limit})"
        )
        return "SKIPPED_QUEUE_FULL"

    try:
        batch_id = fetch_and_store_queries()
        logger.info(f"Alloter pipeline complete — batch_id={batch_id}")
        return batch_id
    except Exception:
        logger.exception("Alloter pipeline failed at fetch stage")
        return "FETCH_FAILED"


def run_agent_pipeline(agent_id: str) -> dict:
    """
    Agent pipeline for `agent_id` ('a1' or 'a2'):
    1. Pick up ALL records with status IS NULL assigned to this agent (loop until drained).
    2. Process through the LangChain agent (thread-pool bounded).
    3. Push responses back to the external API.
    Returns a summary dict.
    """
    logger.info(f"Agent pipeline starting for agent_id={agent_id}...")
    pipeline_start = time.time()

    process_result = process_pending_queries(agent_id)
    total_processed = process_result.get("processed", 0)
    total_success = process_result.get("success", 0)
    total_failed = process_result.get("failed", 0)
    pushed = push_pending_responses(agent_id)

    result = {
        "agent_id": agent_id,
        "queries_processed": total_processed,
        "success_count": total_success,
        "failed_count": total_failed,
        "responses_pushed": pushed,
        "total_processing_time": _elapsed(pipeline_start),
    }
    logger.info(f"Agent pipeline complete: {result}")
    return result


