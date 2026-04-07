"""
Runs the Alloter pipeline on its configured cron schedule until Ctrl+C.

Usage:
    python run_alloter.py
"""

import logging

import pytz
from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.cron import CronTrigger

from app.bulk_processor import run_alloter_pipeline
from app.config import get_settings
from app.database import init_db
from app.logging_config import setup_logging

setup_logging()

logger = logging.getLogger(__name__)
settings = get_settings()
IST = pytz.timezone("Asia/Kolkata")


if __name__ == "__main__":
    init_db()

    scheduler = BlockingScheduler(timezone=IST)
    cron_trigger = CronTrigger.from_crontab(settings.alloter_cron, timezone=IST)
    scheduler.add_job(
        run_alloter_pipeline,
        trigger=cron_trigger,
        id="alloter",
        max_instances=1,
    )
    logger.info(f"Alloter scheduler running — cron: {settings.alloter_cron} (IST) — Ctrl+C to stop")
    try:
        scheduler.start()
    except KeyboardInterrupt:
        logger.info("Alloter scheduler interrupted by user")
    except Exception:
        logger.exception("Alloter scheduler failed")
        raise
    finally:
        if scheduler.running:
            scheduler.shutdown(wait=False)
        logger.info("Alloter scheduler stopped")
