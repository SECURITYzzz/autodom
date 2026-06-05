from aiogram import Router
from aiogram.filters import Command
from aiogram.types import Message
from aiohttp import ClientSession
from loguru import logger

from core.config import settings

router = Router()


async def _get(path: str, **params) -> list[dict] | None:
    url = f"{settings.API_URL}{path}"
    async with ClientSession() as session:
        async with session.get(url, params=params) as resp:
            if resp.status != 200:
                logger.warning(f"API call failed | {path} [{resp.status}]")
                return None
            return await resp.json()


async def _post(path: str) -> dict | None:
    url = f"{settings.API_URL}{path}"
    async with ClientSession() as session:
        async with session.post(url) as resp:
            if resp.status >= 400:
                return None
            return await resp.json()


@router.message(Command("attacks"))
async def cmd_attacks(message: Message) -> None:
    attacks = await _get("/monitoring/attacks", limit=10)
    if attacks is None:
        await message.answer("Failed to reach API")
        return
    if not attacks:
        await message.answer("No attacks detected yet.")
        return

    lines = [f"⚠️ Latest attacks [{len(attacks)}]:", ""]
    for a in attacks:
        date = (a.get("published_date") or "—")[:10]
        lines.append(f"• {a['house_address']} | {a.get('competitor_name') or a['competitor_inn']} | {date}")
    await message.answer("\n".join(lines))


@router.message(Command("entries"))
async def cmd_entries(message: Message) -> None:
    entries = await _get("/monitoring/entries", limit=10)
    if entries is None:
        await message.answer("Failed to reach API")
        return
    if not entries:
        await message.answer("No license entries detected yet.")
        return

    lines = [f"❗️ Latest license entries [{len(entries)}]:", ""]
    for e in entries:
        date = (e.get("publish_date") or "—")[:16].replace("T", " ")
        lines.append(f"• {e.get('house_address') or '—'} | {e.get('entry_type_name') or e['entry_type_code']} | {date}")
    await message.answer("\n".join(lines))


@router.message(Command("scan"))
async def cmd_scan(message: Message) -> None:
    result = await _post("/monitoring/scan")
    if result is None:
        await message.answer("Failed to enqueue scan")
        return
    await message.answer(f"Scan enqueued | job: <code>{result.get('job_id')}</code>")
