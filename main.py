"""
Application entry point.
Runs the background scheduler that periodically pulls HL queries,
processes them through the LangChain agent, and pushes responses back.
The MCP server runs as a stdio subprocess spawned by the MCP client
when the agent processes queries — no separate thread needed.
"""

import logging
import signal

from app.config import get_settings
from app.database import init_db
from app.logging_config import setup_logging
from app.scheduler import start_scheduler, stop_scheduler

settings = get_settings()

setup_logging()
logger = logging.getLogger(__name__)


def main() -> None:
    init_db()
    logger.info("HL Bulk Processor started — scheduler running (blocking)")
    logger.info("MCP server will be spawned as stdio subprocess by the agent on demand")

    # Signal handlers — stop the scheduler so start_scheduler() unblocks
    def _handle_shutdown(signum, frame):  # noqa: ANN001
        logger.info("Shutdown signal received")
        stop_scheduler()

    signal.signal(signal.SIGINT, _handle_shutdown)
    signal.signal(signal.SIGTERM, _handle_shutdown)

    try:
        start_scheduler()  # blocks until stop_scheduler() is called
    finally:
        logger.info("HL Bulk Processor shut down cleanly")


if __name__ == "__main__":
    main()
