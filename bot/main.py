import asyncio

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.filters import Command, CommandStart
from aiogram.types import Message
from loguru import logger

from bot.handlers import monitoring as monitoring_handlers
from bot.handlers import uploads as upload_handlers
from bot.handlers import votings as voting_handlers
from bot.middlewares.auth import AdminOnlyMiddleware
from core.config import settings

dp = Dispatcher()
dp.message.middleware(AdminOnlyMiddleware())
dp.callback_query.middleware(AdminOnlyMiddleware())
dp.include_router(monitoring_handlers.router)
dp.include_router(voting_handlers.router)
dp.include_router(upload_handlers.router)


_HELP_TEXT = (
    "<b>AutoDom</b> — automation platform for housing management companies.\n\n"
    "<b>Monitoring</b>\n"
    "/attacks — latest competitor attacks\n"
    "/entries — latest license entries\n"
    "/scan — trigger monitoring scan now\n\n"
    "<b>Online voting</b>\n"
    "/newvoting &lt;title&gt; — create a voting\n"
    "/votings — list recent votings\n"
    "/voting &lt;id&gt; — voting details, quorum & results\n\n"
    "<b>Uploading files</b>\n"
    "Send a document with caption:\n"
    "• <code>reg &lt;id&gt;</code> — Excel owners registry\n"
    "• <code>ballot &lt;id&gt;</code> — PDF ballot\n\n"
    "/help — this message"
)


@dp.message(CommandStart())
async def cmd_start(message: Message) -> None:
    await message.answer(_HELP_TEXT)


@dp.message(Command("help"))
async def cmd_help(message: Message) -> None:
    await message.answer(_HELP_TEXT)


async def main() -> None:
    if not settings.BOT_TOKEN:
        logger.error("BOT_TOKEN is not set — bot will not start")
        return

    bot = Bot(settings.BOT_TOKEN, default=DefaultBotProperties(parse_mode="HTML"))
    await bot.delete_webhook(drop_pending_updates=True)
    logger.info("AutoDom bot started")
    try:
        await dp.start_polling(bot)
    finally:
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
