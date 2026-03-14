"""
Repository (CRUD) layer for HL Queries and Audit Logs.
All functions accept an AsyncSession and operate within the caller's transaction.
"""

import logging
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AuditLog, BulkQueryAudit, BulkQueryReport, HLQuery, ProcessingStatus

logger = logging.getLogger(__name__)


# ────────── HLQuery CRUD ──────────


async def create_hl_query(session: AsyncSession, **kwargs) -> HLQuery:
    query = HLQuery(**kwargs)
    session.add(query)
    await session.flush()
    return query


async def get_hl_query_by_external_id(session: AsyncSession, external_id: str) -> Optional[HLQuery]:
    result = await session.execute(select(HLQuery).where(HLQuery.external_id == external_id))
    return result.scalars().first()


async def get_hl_queries_by_status(
    session: AsyncSession, status: ProcessingStatus, limit: int = 100
) -> list[HLQuery]:
    result = await session.execute(
        select(HLQuery).where(HLQuery.status == status).limit(limit)
    )
    return list(result.scalars().all())


async def update_hl_query_status(
    session: AsyncSession,
    query_id: int,
    new_status: ProcessingStatus,
    agent_response: Optional[str] = None,
    error_message: Optional[str] = None,
) -> None:
    values: dict = {
        "status": new_status,
        "updated_at": datetime.now(timezone.utc),
    }
    if agent_response is not None:
        values["agent_response"] = agent_response
    if error_message is not None:
        values["error_message"] = error_message

    await session.execute(update(HLQuery).where(HLQuery.id == query_id).values(**values))


async def create_audit_log(
    session: AsyncSession,
    hl_query_id: int,
    action: str,
    old_status: Optional[str] = None,
    new_status: Optional[str] = None,
    details: Optional[str] = None,
) -> AuditLog:
    log = AuditLog(
        hl_query_id=hl_query_id,
        action=action,
        old_status=old_status,
        new_status=new_status,
        details=details,
    )
    session.add(log)
    await session.flush()
    return log


async def get_audit_logs_for_query(session: AsyncSession, hl_query_id: int) -> list[AuditLog]:
    result = await session.execute(
        select(AuditLog).where(AuditLog.hl_query_id == hl_query_id).order_by(AuditLog.timestamp)
    )
    return list(result.scalars().all())


async def get_status_counts(session: AsyncSession) -> dict[str, int]:
    result = await session.execute(
        select(HLQuery.status, func.count(HLQuery.id)).group_by(HLQuery.status)
    )
    return {row[0].value if hasattr(row[0], "value") else str(row[0]): row[1] for row in result}


# ────────── BulkQueryReport CRUD ──────────


async def create_bulk_query_report(session: AsyncSession, **kwargs) -> BulkQueryReport:
    report = BulkQueryReport(**kwargs)
    session.add(report)
    await session.flush()
    return report


async def get_bulk_query_report(session: AsyncSession, batch_id: str) -> Optional[BulkQueryReport]:
    result = await session.execute(
        select(BulkQueryReport).where(BulkQueryReport.batch_id == batch_id)
    )
    return result.scalars().first()


async def update_bulk_query_report(session: AsyncSession, batch_id: str, **kwargs) -> None:
    await session.execute(
        update(BulkQueryReport).where(BulkQueryReport.batch_id == batch_id).values(**kwargs)
    )


async def get_all_bulk_query_reports(session: AsyncSession, limit: int = 50) -> list[BulkQueryReport]:
    result = await session.execute(
        select(BulkQueryReport).order_by(BulkQueryReport.request_timestamp.desc()).limit(limit)
    )
    return list(result.scalars().all())


# ────────── BulkQueryAudit CRUD ──────────


async def create_bulk_query_audit(session: AsyncSession, **kwargs) -> BulkQueryAudit:
    audit = BulkQueryAudit(**kwargs)
    session.add(audit)
    await session.flush()
    return audit


async def get_bulk_query_audits_by_batch(session: AsyncSession, batch_id: str) -> list[BulkQueryAudit]:
    result = await session.execute(
        select(BulkQueryAudit)
        .where(BulkQueryAudit.batch_id == batch_id)
        .order_by(BulkQueryAudit.request_timestamp)
    )
    return list(result.scalars().all())


async def update_bulk_query_audit(session: AsyncSession, query_id: int, **kwargs) -> None:
    await session.execute(
        update(BulkQueryAudit).where(BulkQueryAudit.query_id == query_id).values(**kwargs)
    )
