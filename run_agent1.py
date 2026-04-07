"""
Runs the Agent 1 pipeline on its configured cron schedule until Ctrl+C.

Usage:
    python run_agent1.py
"""

import logging

import pytz
from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.cron import CronTrigger

from app.bulk_processor import run_agent_pipeline
from app.config import get_settings
from app.database import init_db
from app.logging_config import setup_logging

setup_logging()

logger = logging.getLogger(__name__)
settings = get_settings()
IST = pytz.timezone("Asia/Kolkata")


def _run_agent1() -> None:
    run_agent_pipeline(settings.agent_ids[0])


if __name__ == "__main__":
    init_db()

    scheduler = BlockingScheduler(timezone=IST)
    cron_trigger = CronTrigger.from_crontab(settings.agent1_cron, timezone=IST)
    scheduler.add_job(
        _run_agent1,
        trigger=cron_trigger,
        id="agent1",
        max_instances=1,
    )
    logger.info(f"Agent1 scheduler running — cron: {settings.agent1_cron} (IST) — Ctrl+C to stop")
    try:
        scheduler.start()
    except KeyboardInterrupt:
        logger.info("Agent1 scheduler interrupted by user")
    except Exception:
        logger.exception("Agent1 scheduler failed")
        raise
    finally:
        if scheduler.running:
            scheduler.shutdown(wait=False)
        logger.info("Agent1 scheduler stopped")
