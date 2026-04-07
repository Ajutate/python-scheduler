"""
Repository (CRUD) layer — all state is held in BulkQueryAudit and BulkQueryReport.
All functions accept a Session and operate within the caller's transaction.
"""

import logging
from datetime import datetime, timedelta
from typing import Optional

from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session

from app.models import BulkQueryAudit, BulkQueryReport, IST, ProcessingStatus

logger = logging.getLogger(__name__)


# ────────── BulkQueryAudit — fetch/dedup guards ──────────


def get_audit_by_external_id(
    session: Session, external_id: str
) -> Optional[BulkQueryAudit]:
    return session.execute(
        select(BulkQueryAudit).where(BulkQueryAudit.external_id == external_id)
    ).scalars().first()


def get_recent_audit_by_case_number(
    session: Session, case_number: str, within_minutes: int = 30
) -> Optional[BulkQueryAudit]:
    """
    Deduplication guard: return a non-FAILED BulkQueryAudit for the given case_number
    created TODAY and within the last `within_minutes` minutes.
    Used to skip records re-returned by the external API before the push flag is updated.
    """
    now = datetime.now(IST)
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    window_start = now - timedelta(minutes=within_minutes)
    return session.execute(
        select(BulkQueryAudit)
        .where(BulkQueryAudit.case_number == case_number)
        .where(BulkQueryAudit.status != ProcessingStatus.FAILED.value)
        .where(BulkQueryAudit.create_timestamp >= today_start)
        .where(BulkQueryAudit.create_timestamp >= window_start)
        .limit(1)
    ).scalars().first()


def get_audit_by_case_number_and_iteration(
    session: Session, case_number: str, no_of_interactions: int
) -> Optional[BulkQueryAudit]:
    """Dedup guard: return existing audit for exact (case_number, no_of_interactions) pair."""
    return session.execute(
        select(BulkQueryAudit)
        .where(BulkQueryAudit.case_number == case_number)
        .where(BulkQueryAudit.no_of_interactions == no_of_interactions)
        .limit(1)
    ).scalars().first()


# ────────── BulkQueryAudit — CRUD ──────────


def create_bulk_query_audit(session: Session, **kwargs) -> BulkQueryAudit:
    audit = BulkQueryAudit(**kwargs)
    session.add(audit)
    session.flush()
    return audit


def get_bulk_query_audits_by_batch(
    session: Session, batch_id: str
) -> list[BulkQueryAudit]:
    return list(session.execute(
        select(BulkQueryAudit)
        .where(BulkQueryAudit.batch_id == batch_id)
        .order_by(BulkQueryAudit.request_timestamp)
    ).scalars().all())


def update_bulk_query_audit(
    session: Session, query_id: int, **kwargs
) -> None:
    session.execute(
        update(BulkQueryAudit).where(BulkQueryAudit.query_id == query_id).values(**kwargs)
    )


# ────────── BulkQueryAudit — stuck-record reaper ──────────


def count_unprocessed_audits(session: Session) -> int:
    """Return the number of BulkQueryAudit rows whose status is NULL (not yet picked up by an agent)."""
    return session.execute(
        select(func.count()).select_from(BulkQueryAudit).where(
            BulkQueryAudit.status.is_(None)
        )
    ).scalar_one()


def get_stuck_processing_audits(
    session: Session, older_than_minutes: int = 10, limit: int | None = None
) -> list[BulkQueryAudit]:
    """Return INITIATED records whose updated_at is older than older_than_minutes."""
    if limit is None:
        raise ValueError("limit must be provided for get_stuck_processing_audits()")

    cutoff = datetime.now(IST) - timedelta(minutes=older_than_minutes)
    return list(session.execute(
        select(BulkQueryAudit)
        .where(BulkQueryAudit.status == ProcessingStatus.INITIATED.value)
        .where(BulkQueryAudit.updated_at <= cutoff)
        .limit(limit)
    ).scalars().all())


# ────────── BulkQueryAudit — agent pipelines ──────────


def get_pending_queries_for_agent(
    session: Session, agent_id: str, limit: int
) -> list[dict]:
    """
    Return records assigned to `agent_id` whose status is NULL
    (not yet picked up by an agent processor).
    """
    return [
        {
            "query_id": a.query_id,
            "account_number": a.account_number,
            "mobile_number": a.mobile_number,
            "email_body": a.customer_query,
            "case_number": a.case_number,
            "external_id": a.external_id,
            "batch_id": a.batch_id,
            "no_of_interactions": a.no_of_interactions,
        }
        for a in session.execute(
            select(BulkQueryAudit)
            .where(BulkQueryAudit.agent_id == agent_id)
            .where(BulkQueryAudit.status.is_(None))
            .limit(limit)
        ).scalars().all()
    ]


def bulk_update_audit_results(
    session: Session, results: list[dict]
) -> None:
    """Write LLM outcomes (status, response, intent, tools, error) back to BulkQueryAudit."""
    for r in results:
        new_status = r["new_status"]
        values: dict = {
            "status": new_status.value if hasattr(new_status, "value") else new_status,
            "response_timestamp": datetime.now(IST),
            "updated_at": datetime.now(IST),
        }
        if r.get("agent_response") is not None:
            values["response"] = r["agent_response"]
        if r.get("detected_intent") is not None:
            values["detected_intent"] = r["detected_intent"]
        if r.get("intent_is_valid") is not None:
            values["intent_is_valid"] = r["intent_is_valid"]
        if r.get("tool_used_json") is not None:
            values["tool_used"] = r["tool_used_json"]
        if r.get("tool_response_json") is not None:
            values["tool_response"] = r["tool_response_json"]
        if r.get("error_message") is not None:
            values["error_message"] = r["error_message"]
        if r.get("processing_time") is not None:
            values["processing_time"] = r["processing_time"]
        session.execute(
            update(BulkQueryAudit)
            .where(BulkQueryAudit.query_id == r["query_id"])
            .values(**values)
        )


def get_audit_records_pending_push(
    session: Session, agent_id: str, limit: int
) -> list[BulkQueryAudit]:
    """Return rows for `agent_id` where sf_status = 'PULL' and processing has completed."""
    return list(session.execute(
        select(BulkQueryAudit)
        .where(BulkQueryAudit.agent_id == agent_id)
        .where(BulkQueryAudit.sf_status == "PULL")
        .where(BulkQueryAudit.status.in_([
            ProcessingStatus.SUCCESS.value,
            ProcessingStatus.FAILED.value,
        ]))
        .limit(limit)
    ).scalars().all())


def bulk_mark_push_flag(session: Session, query_ids: list[int]) -> None:
    """Set sf_status = 'PUSH' for all given query_ids in one statement."""
    session.execute(
        update(BulkQueryAudit)
        .where(BulkQueryAudit.query_id.in_(query_ids))
        .values(sf_status="PUSH")
    )


# ────────── BulkQueryReport CRUD ──────────


def create_bulk_query_report(session: Session, **kwargs) -> BulkQueryReport:
    report = BulkQueryReport(**kwargs)
    session.add(report)
    session.flush()
    return report


def get_bulk_query_report(
    session: Session, batch_id: str
) -> Optional[BulkQueryReport]:
    return session.execute(
        select(BulkQueryReport).where(BulkQueryReport.batch_id == batch_id)
    ).scalars().first()


def update_bulk_query_report(
    session: Session, batch_id: str, **kwargs
) -> None:
    """
    Update BulkQueryReport for `batch_id`.
    Numeric counter fields (processed_records, success_count, failed_count) are
    incremented atomically so that writes from a1 and a2 both land correctly.
    total_processing_time is computed as NOW()-request_timestamp in SQL only when
    response_timestamp is also being set (i.e. written by an agent, not the alloter).
    All other fields are SET directly.
    """
    _INCREMENTAL = {"processed_records", "success_count", "failed_count", "duplicate_count"}
    col = BulkQueryReport.__table__.c

    # Drop caller-supplied total_processing_time — we compute it in SQL instead
    kwargs.pop("total_processing_time", None)

    increment_values = {
        k: col[k] + v for k, v in kwargs.items() if k in _INCREMENTAL
    }
    set_values = {k: v for k, v in kwargs.items() if k not in _INCREMENTAL}

    # Only set total_processing_time when an agent is finalising the batch
    # (i.e. response_timestamp is being written). Alloter calls skip this.
    if "response_timestamp" in set_values:
        set_values["total_processing_time"] = text(
            "EXTRACT(EPOCH FROM (NOW() - request_timestamp))::int || 's'"
        )

    all_values = {**increment_values, **set_values}
    if all_values:
        session.execute(
            update(BulkQueryReport)
            .where(BulkQueryReport.batch_id == batch_id)
            .values(**all_values)
        )


def get_all_bulk_query_reports(
    session: Session, limit: int
) -> list[BulkQueryReport]:
    return list(session.execute(
        select(BulkQueryReport)
        .order_by(BulkQueryReport.request_timestamp.desc())
        .limit(limit)
    ).scalars().all())


def get_status_counts(session: Session) -> dict[str, int]:
    result = session.execute(
        select(BulkQueryAudit.status, func.count(BulkQueryAudit.query_id))
        .group_by(BulkQueryAudit.status)
    )
    return {(row[0] or "NULL"): row[1] for row in result}

