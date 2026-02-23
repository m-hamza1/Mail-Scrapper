"""
main.py — Application entry point
Starts the APScheduler background job and runs the FastAPI server via uvicorn.
"""
import signal
import sys

import uvicorn

from app.api import app
from app.database import init_db
from app.logger import get_logger
from app.scheduler import start_scheduler, stop_scheduler
from app.config import settings

logger = get_logger("main")


def handle_shutdown(signum, frame):
    logger.info("Shutdown signal received. Stopping scheduler...")
    stop_scheduler()
    sys.exit(0)


if __name__ == "__main__":
    # Register graceful shutdown handlers
    signal.signal(signal.SIGINT, handle_shutdown)
    signal.signal(signal.SIGTERM, handle_shutdown)

    # Initialize DB tables
    init_db()

    # Start background email processing scheduler
    start_scheduler()

    # Start FastAPI server
    logger.info(f"Starting FastAPI server on {settings.API_HOST}:{settings.API_PORT}")
    uvicorn.run(
        app,
        host=settings.API_HOST,
        port=settings.API_PORT,
        log_level=settings.LOG_LEVEL.lower(),
    )
