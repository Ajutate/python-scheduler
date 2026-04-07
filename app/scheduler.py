"""
APScheduler-based scheduler with three independent cron jobs:

  - Alloter  : pulls from external API, assigns records round-robin across configured agent_ids
  - Agent 1  : processes records for agent_ids[0]
  - Agent 2  : processes records for agent_ids[1]

All pipeline functions are sync — jobs are called directly by the BlockingScheduler threads.
"""

import logging

from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.cron import CronTrigger

from app.bulk_processor import run_agent_pipeline, run_alloter_pipeline
from app.config import get_settings

logger = logging.getLogger(__name__)
settings = get_settings()

_IST = "Asia/Kolkata"

scheduler = BlockingScheduler(timezone=_IST)

ALLOTER_JOB_ID = "hl_alloter_job"
AGENT1_JOB_ID = "hl_agent1_job"
AGENT2_JOB_ID = "hl_agent2_job"


def _run_alloter() -> None:
    try:
        run_alloter_pipeline()
    except Exception:
        logger.exception("Alloter scheduled run failed")


def _run_agent1() -> None:
    try:
        run_agent_pipeline(settings.agent_ids[0])
    except Exception:
        logger.exception("Agent1 scheduled run failed")


def _run_agent2() -> None:
    try:
        run_agent_pipeline(settings.agent_ids[1])
    except Exception:
        logger.exception("Agent2 scheduled run failed")


def start_scheduler() -> None:
    """Register all three jobs and start the scheduler (blocks until stopped)."""
    for job_id in (ALLOTER_JOB_ID, AGENT1_JOB_ID, AGENT2_JOB_ID):
        if scheduler.get_job(job_id):
            scheduler.remove_job(job_id)

    scheduler.add_job(
        _run_alloter,
        trigger=CronTrigger(
            minute=settings.alloter_cron_minute,
            hour=settings.alloter_cron_hour,
            day=settings.alloter_cron_day,
            month=settings.alloter_cron_month,
            day_of_week=settings.alloter_cron_day_of_week,
        ),
        id=ALLOTER_JOB_ID,
        name="HL Alloter — Fetch & Assign",
        max_instances=settings.scheduler_max_instances,
        misfire_grace_time=settings.scheduler_misfire_grace_time,
        replace_existing=True,
    )

    scheduler.add_job(
        _run_agent1,
        trigger=CronTrigger(
            minute=settings.agent1_cron_minute,
            hour=settings.agent1_cron_hour,
            day=settings.agent1_cron_day,
            month=settings.agent1_cron_month,
            day_of_week=settings.agent1_cron_day_of_week,
        ),
        id=AGENT1_JOB_ID,
        name="HL Agent 1 — Process & Push",
        max_instances=settings.scheduler_max_instances,
        misfire_grace_time=settings.scheduler_misfire_grace_time,
        replace_existing=True,
    )

    scheduler.add_job(
        _run_agent2,
        trigger=CronTrigger(
            minute=settings.agent2_cron_minute,
            hour=settings.agent2_cron_hour,
            day=settings.agent2_cron_day,
            month=settings.agent2_cron_month,
            day_of_week=settings.agent2_cron_day_of_week,
        ),
        id=AGENT2_JOB_ID,
        name="HL Agent 2 — Process & Push",
        max_instances=settings.scheduler_max_instances,
        misfire_grace_time=settings.scheduler_misfire_grace_time,
        replace_existing=True,
    )

    logger.info(
        f"Scheduler starting — "
        f"alloter: {settings.alloter_cron_minute} {settings.alloter_cron_hour} "
        f"{settings.alloter_cron_day} {settings.alloter_cron_month} {settings.alloter_cron_day_of_week} | "
        f"agent1: {settings.agent1_cron_minute} {settings.agent1_cron_hour} "
        f"{settings.agent1_cron_day} {settings.agent1_cron_month} {settings.agent1_cron_day_of_week} | "
        f"agent2: {settings.agent2_cron_minute} {settings.agent2_cron_hour} "
        f"{settings.agent2_cron_day} {settings.agent2_cron_month} {settings.agent2_cron_day_of_week}"
    )
    scheduler.start()  # blocks until scheduler.shutdown() is called


def stop_scheduler() -> None:
    """Stop the scheduler cleanly."""
    if scheduler.running:
        scheduler.shutdown(wait=False)
        logger.info("Scheduler stopped")


def is_running() -> bool:
    return scheduler.running
