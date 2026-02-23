"""
scheduler.py — APScheduler background job: runs process_emails() every N minutes
"""
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.interval import IntervalTrigger

from app.config import settings
from app.logger import get_logger
from app.processor import process_emails

logger = get_logger(__name__)

_scheduler: BackgroundScheduler | None = None


def start_scheduler() -> BackgroundScheduler:
    """
    Start the background scheduler.
    Runs process_emails() immediately on start, then every POLL_INTERVAL_MINUTES.
    """
    global _scheduler

    _scheduler = BackgroundScheduler(timezone="UTC")

    _scheduler.add_job(
        func=process_emails,
        trigger=IntervalTrigger(minutes=settings.POLL_INTERVAL_MINUTES),
        id="email_processor",
        name="Email Processing Job",
        replace_existing=True,
        max_instances=1,          # Prevent overlapping runs
        coalesce=True,            # Skip missed runs
    )

    _scheduler.start()
    logger.info(
        f"Scheduler started. Email processing every {settings.POLL_INTERVAL_MINUTES} minute(s)."
    )

    # Run immediately on startup
    logger.info("Running initial email processing cycle on startup...")
    try:
        process_emails()
    except Exception as e:
        logger.error(f"Initial processing cycle failed: {e}", exc_info=True)

    return _scheduler


def stop_scheduler() -> None:
    """Gracefully shut down the scheduler."""
    global _scheduler
    if _scheduler and _scheduler.running:
        _scheduler.shutdown(wait=False)
        logger.info("Scheduler stopped.")
