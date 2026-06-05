from loguru import logger

from core.database.session import async_session_maker
from core.gis_jkh import GisClient, GisPublicApi
from core.gis_jkh.exceptions import GisUnavailableError
from modules.monitoring.formatters import format_attacks_message, format_entries_message
from modules.monitoring.service import MonitoringService


async def run_monitoring_scan(ctx: dict) -> dict:
    """Full monitoring cycle. Enqueues Telegram notifications for new findings."""
    async with GisClient() as gis, async_session_maker() as session:
        api = GisPublicApi(gis)
        service = MonitoringService(session, api)
        try:
            new_attacks, new_entries = await service.scan_all()
        except GisUnavailableError as exc:
            logger.error(f"ГИС ЖКХ unavailable | {exc}")
            await ctx["redis"].enqueue_job(
                "send_admin_notification",
                "⚠️ ГИС ЖКХ unavailable — scan aborted.\n"
                "Check dom.gosuslugi.ru — likely maintenance or a breaking update.",
            )
            return {"status": "unavailable"}

    redis = ctx["redis"]
    if new_attacks:
        await redis.enqueue_job("send_admin_notification", format_attacks_message(new_attacks))
    if new_entries:
        await redis.enqueue_job("send_admin_notification", format_entries_message(new_entries))

    return {"new_attacks": len(new_attacks), "new_entries": len(new_entries)}
