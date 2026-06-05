from arq import cron
from loguru import logger

from core.broker import redis_settings
from core.config import settings
from workers.tasks.monitoring import run_monitoring_scan
from workers.tasks.notifications import send_admin_notification
from workers.tasks.voting import submit_voting_ballots


async def startup(ctx: dict) -> None:
    logger.info("AutoDom worker started")


async def shutdown(ctx: dict) -> None:
    logger.info("AutoDom worker stopped")


def _cron_minutes() -> set[int]:
    """Build a set of minute marks for the scheduled monitoring scan."""
    interval_min = max(1, settings.MONITORING_INTERVAL_SECONDS // 60)
    return set(range(0, 60, interval_min))


class WorkerSettings:
    functions = [run_monitoring_scan, send_admin_notification, submit_voting_ballots]
    cron_jobs = [cron(run_monitoring_scan, minute=_cron_minutes(), run_at_startup=True)]
    on_startup = startup
    on_shutdown = shutdown
    redis_settings = redis_settings
    keep_result = 300
    max_tries = 3
