"""
FastAPI application with REST endpoints for:
- Triggering bulk processing manually
- Viewing query status and audit logs
- Managing scheduler configuration
"""

import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app import repository, scheduler as sched_module
from app.bulk_processor import (
    fetch_and_store_queries,
    process_pending_queries,
    push_completed_responses,
    run_full_pipeline,
)
from app.config import get_settings
from app.database import dispose_db, get_db, init_db
from app.models import ProcessingStatus
from app.schemas import (
    AuditLogResponse,
    BulkProcessStatus,
    BulkQueryAuditResponse,
    BulkQueryReportResponse,
    HLQueryResponse,
    SchedulerConfigUpdate,
)

logger = logging.getLogger(__name__)
settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup: init DB & scheduler. Shutdown: stop scheduler & dispose DB."""
    await init_db()
    sched_module.start_scheduler()
    logger.info("Application started")
    yield
    sched_module.stop_scheduler()
    await dispose_db()
    logger.info("Application shut down")


app = FastAPI(
    title="HL Bulk Query Processor",
    description="Bulk processing pipeline for HL queries with LangChain agent and MCP tools",
    version="1.0.0",
    lifespan=lifespan,
)


# ────────── Pipeline Endpoints ──────────


@app.post("/api/v1/pipeline/run", tags=["Pipeline"])
async def trigger_full_pipeline():
    """Manually trigger the full bulk processing pipeline."""
    result = await run_full_pipeline()
    return {"status": "completed", **result}


@app.post("/api/v1/pipeline/fetch", tags=["Pipeline"])
async def trigger_fetch():
    """Fetch HL queries from external API and store in DB."""
    batch_id = await fetch_and_store_queries()
    return {"status": "completed", "batch_id": batch_id}


@app.post("/api/v1/pipeline/process", tags=["Pipeline"])
async def trigger_process(limit: int = Query(default=50, ge=1, le=1000)):
    """Process pending HL queries through the LangChain agent."""
    result = await process_pending_queries(limit=limit)
    return {"status": "completed", **result}


@app.post("/api/v1/pipeline/push", tags=["Pipeline"])
async def trigger_push(limit: int = Query(default=50, ge=1, le=1000)):
    """Push completed agent responses to external API."""
    count = await push_completed_responses(limit=limit)
    return {"status": "completed", "responses_pushed": count}


# ────────── Query Endpoints ──────────


@app.get("/api/v1/queries", response_model=list[HLQueryResponse], tags=["Queries"])
async def list_queries(
    status: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=500),
    db: AsyncSession = Depends(get_db),
):
    """List HL queries, optionally filtered by status."""
    if status:
        try:
            ps = ProcessingStatus(status)
        except ValueError:
            raise HTTPException(status_code=400, detail=f"Invalid status: {status}")
        queries = await repository.get_hl_queries_by_status(db, ps, limit=limit)
    else:
        from sqlalchemy import select
        from app.models import HLQuery

        result = await db.execute(select(HLQuery).limit(limit))
        queries = list(result.scalars().all())
    return queries


@app.get("/api/v1/queries/{query_id}/audit", response_model=list[AuditLogResponse], tags=["Queries"])
async def get_query_audit_trail(query_id: int, db: AsyncSession = Depends(get_db)):
    """Get the full audit trail for a specific HL query."""
    logs = await repository.get_audit_logs_for_query(db, query_id)
    if not logs:
        raise HTTPException(status_code=404, detail="No audit logs found for this query")
    return logs


# ────────── Batch Report & Audit Endpoints ──────────


@app.get("/api/v1/batches", response_model=list[BulkQueryReportResponse], tags=["Batches"])
async def list_batch_reports(
    limit: int = Query(default=50, ge=1, le=500),
    db: AsyncSession = Depends(get_db),
):
    """List all batch processing reports (most recent first)."""
    reports = await repository.get_all_bulk_query_reports(db, limit=limit)
    return reports


@app.get("/api/v1/batches/{batch_id}", response_model=BulkQueryReportResponse, tags=["Batches"])
async def get_batch_report(batch_id: str, db: AsyncSession = Depends(get_db)):
    """Get a single batch report by batch_id."""
    report = await repository.get_bulk_query_report(db, batch_id)
    if not report:
        raise HTTPException(status_code=404, detail="Batch not found")
    return report


@app.get("/api/v1/batches/{batch_id}/records", response_model=list[BulkQueryAuditResponse], tags=["Batches"])
async def get_batch_records(batch_id: str, db: AsyncSession = Depends(get_db)):
    """Get all per-record audit entries for a batch."""
    records = await repository.get_bulk_query_audits_by_batch(db, batch_id)
    if not records:
        raise HTTPException(status_code=404, detail="No records found for this batch")
    return records


# ────────── Scheduler Endpoints ──────────


@app.get("/api/v1/scheduler/status", response_model=BulkProcessStatus, tags=["Scheduler"])
async def get_scheduler_status(db: AsyncSession = Depends(get_db)):
    """Get current scheduler and processing status."""
    counts = await repository.get_status_counts(db)
    return BulkProcessStatus(
        total_pending=counts.get("PENDING", 0) + counts.get("FETCHED", 0),
        total_processing=counts.get("PROCESSING", 0),
        total_completed=counts.get("RESPONSE_SENT", 0),
        total_failed=counts.get("FAILED", 0),
        scheduler_running=sched_module.is_running(),
        interval_seconds=sched_module.get_interval(),
    )


@app.put("/api/v1/scheduler/config", tags=["Scheduler"])
async def update_scheduler_config(config: SchedulerConfigUpdate):
    """Update the scheduler interval at runtime."""
    sched_module.reschedule(config.interval_seconds)
    return {
        "status": "updated",
        "interval_seconds": config.interval_seconds,
    }


@app.post("/api/v1/scheduler/start", tags=["Scheduler"])
async def start_scheduler():
    """Start the scheduler if stopped."""
    sched_module.start_scheduler()
    return {"status": "started"}


@app.post("/api/v1/scheduler/stop", tags=["Scheduler"])
async def stop_scheduler():
    """Stop the scheduler."""
    sched_module.stop_scheduler()
    return {"status": "stopped"}


# ────────── Health ──────────


@app.get("/health", tags=["Health"])
async def health_check():
    return {"status": "healthy", "scheduler_running": sched_module.is_running()}
