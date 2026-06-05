"""Admin-only access middleware.

A Telegram user is authorized if either:
  - their telegram_id matches settings.GENERAL_ADMIN, OR
  - they have a User row with is_admin=True.

Unauthorized users get a short rejection reply. The /start handler is exempt
so a new user can always see the welcome message and their telegram_id.
"""
from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message, TelegramObject
from loguru import logger
from sqlalchemy import select

from core.config import settings
from core.database.models import User
from core.database.session import async_session_maker

_PUBLIC_COMMANDS = {"/start"}


async def _is_authorized(telegram_id: int) -> bool:
    if telegram_id == settings.GENERAL_ADMIN:
        return True
    async with async_session_maker() as session:
        user = await session.scalar(select(User).where(User.telegram_id == telegram_id))
    return user is not None and user.is_admin


class AdminOnlyMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        if isinstance(event, Message):
            if event.from_user is None:
                return await handler(event, data)
            first_token = (event.text or "").split(maxsplit=1)[:1]
            if first_token and first_token[0].split("@", 1)[0] in _PUBLIC_COMMANDS:
                return await handler(event, data)
            telegram_id = event.from_user.id
            if await _is_authorized(telegram_id):
                return await handler(event, data)
            logger.info("Rejected unauthorized user | telegram_id={}", telegram_id)
            await event.answer(
                "⛔ Access denied. Contact the administrator to be granted access.\n"
                f"Your Telegram ID: <code>{telegram_id}</code>"
            )
            return None

        if isinstance(event, CallbackQuery):
            if event.from_user is None or not await _is_authorized(event.from_user.id):
                await event.answer("⛔ Access denied", show_alert=True)
                return None
            return await handler(event, data)

        return await handler(event, data)
