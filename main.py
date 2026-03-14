"""
Application entry point.
Runs the FastAPI app with Uvicorn.
The MCP server runs as a stdio subprocess spawned by the MCP client
when the agent processes queries — no separate thread needed.
"""

import logging
import sys

import uvicorn

from app.config import get_settings

settings = get_settings()

logging.basicConfig(
    level=getattr(logging, settings.log_level.upper(), logging.INFO),
    format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger(__name__)


def main():
    logger.info(f"Starting FastAPI app on {settings.app_host}:{settings.app_port}")
    logger.info("MCP server will be spawned as stdio subprocess by the agent on demand")
    uvicorn.run(
        "app.api:app",
        host=settings.app_host,
        port=settings.app_port,
        log_level=settings.log_level.lower(),
    )


if __name__ == "__main__":
    main()
