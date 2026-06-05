from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from loguru import logger

from core.config import settings


async def send_admin_notification(ctx: dict, message: str) -> None:
    if not (settings.BOT_TOKEN and settings.GENERAL_ADMIN):
        logger.warning("BOT_TOKEN / GENERAL_ADMIN not configured — notification dropped")
        return

    bot = Bot(settings.BOT_TOKEN, default=DefaultBotProperties(parse_mode="HTML"))
    try:
        await bot.send_message(chat_id=settings.GENERAL_ADMIN, text=message)
    except Exception as exc:
        logger.error(f"Failed to send admin notification | {exc}")
    finally:
        await bot.session.close()
