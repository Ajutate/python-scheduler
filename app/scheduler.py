"""
APScheduler-based scheduler for running the bulk processing pipeline
at configurable intervals.
"""

import logging

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger

from app.bulk_processor import run_full_pipeline
from app.config import get_settings

logger = logging.getLogger(__name__)
settings = get_settings()

scheduler = AsyncIOScheduler()

JOB_ID = "hl_bulk_processing_job"


async def _run_pipeline():
    """Async job function — called directly by AsyncIOScheduler."""
    try:
        await run_full_pipeline()
    except Exception:
        logger.exception("Scheduled pipeline run failed")


def start_scheduler(interval_seconds: int | None = None) -> None:
    """Start the bulk processing scheduler."""
    interval = interval_seconds or settings.scheduler_interval_seconds

    if scheduler.get_job(JOB_ID):
        scheduler.remove_job(JOB_ID)

    scheduler.add_job(
        _run_pipeline,
        trigger=IntervalTrigger(seconds=interval),
        id=JOB_ID,
        name="HL Bulk Processing Pipeline",
        replace_existing=True,
    )

    if not scheduler.running:
        scheduler.start()
        logger.info(f"Scheduler started — running every {interval}s")
    else:
        logger.info(f"Scheduler job updated — running every {interval}s")


def stop_scheduler() -> None:
    """Stop the scheduler gracefully."""
    if scheduler.running:
        scheduler.shutdown(wait=False)
        logger.info("Scheduler stopped")


def reschedule(interval_seconds: int) -> None:
    """Update the scheduler interval at runtime."""
    if scheduler.get_job(JOB_ID):
        scheduler.reschedule_job(JOB_ID, trigger=IntervalTrigger(seconds=interval_seconds))
        logger.info(f"Scheduler rescheduled to every {interval_seconds}s")
    else:
        start_scheduler(interval_seconds)


def is_running() -> bool:
    return scheduler.running


def get_interval() -> int:
    job = scheduler.get_job(JOB_ID)
    if job and hasattr(job.trigger, "interval"):
        return int(job.trigger.interval.total_seconds())
    return settings.scheduler_interval_seconds
