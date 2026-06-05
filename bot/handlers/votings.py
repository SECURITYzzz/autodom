from html import escape

from aiogram import Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from aiohttp import ClientSession
from loguru import logger

from core.config import settings

router = Router()

_STATUS_EMOJI = {
    "draft": "📝",
    "registry_loaded": "📋",
    "ballots_loaded": "🗳️",
    "submitting": "⏳",
    "submitted": "✅",
    "failed": "❌",
}


async def _get(path: str, **params) -> dict | list | None:
    url = f"{settings.API_URL}{path}"
    async with ClientSession() as session:
        async with session.get(url, params=params) as resp:
            if resp.status != 200:
                logger.warning(f"API call failed | {path} [{resp.status}]")
                return None
            return await resp.json()


async def _post(path: str) -> tuple[int, dict | None]:
    url = f"{settings.API_URL}{path}"
    async with ClientSession() as session:
        async with session.post(url) as resp:
            try:
                body = await resp.json()
            except Exception:
                body = None
            return resp.status, body


def _voting_keyboard(voting_id: int, status: str) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = [
        [InlineKeyboardButton(text="🔄 Refresh", callback_data=f"v:refresh:{voting_id}")],
    ]
    if status == "ballots_loaded":
        rows.append([
            InlineKeyboardButton(text="🚀 Submit to GIS", callback_data=f"v:submit:{voting_id}"),
        ])
    if status == "registry_loaded":
        rows.append([
            InlineKeyboardButton(text="✅ Mark ballots loaded", callback_data=f"v:mark:{voting_id}"),
        ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def _render_voting(voting_id: int) -> tuple[str, InlineKeyboardMarkup] | None:
    voting = await _get(f"/votings/{voting_id}")
    if voting is None:
        return None

    results = await _get(f"/votings/{voting_id}/results") or {}
    emoji = _STATUS_EMOJI.get(voting["status"], "•")

    def pct(x: float | None) -> str:
        return f"{(x or 0) * 100:.2f}%"

    lines = [
        f"{emoji} <b>#{voting['id']}</b> {escape(voting['title'])}",
        f"Status: <i>{escape(voting['status'])}</i>",
        f"Apartments: {len(voting.get('apartments') or [])}",
        f"Total area: {voting.get('total_house_area') or 0:.2f} m²",
        "",
        f"Quorum: {pct(results.get('quorum_fraction'))} "
        f"({'met' if results.get('quorum_met') else 'not met'})",
        f"FOR: {pct(results.get('for_fraction'))} | "
        f"AGAINST: {pct(results.get('against_fraction'))}",
        f"Result: {'✅ passed' if results.get('passed') else '⚠️ not passed'}",
    ]
    if voting.get("error_message"):
        lines.extend(["", f"❌ Error: {escape(voting['error_message'])}"])

    return "\n".join(lines), _voting_keyboard(voting_id, voting["status"])


@router.message(Command("newvoting"))
async def cmd_new_voting(message: Message) -> None:
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) < 2 or not parts[1].strip():
        await message.answer("Usage: <code>/newvoting &lt;title&gt;</code>")
        return

    title = parts[1].strip()
    url = f"{settings.API_URL}/votings"
    async with ClientSession() as session:
        async with session.post(url, json={"title": title}) as resp:
            if resp.status != 201:
                logger.warning("Create voting failed | {}", resp.status)
                await message.answer(f"❌ Failed to create voting [{resp.status}].")
                return
            body = await resp.json()

    await message.answer(
        f"✅ Created voting <b>#{body['id']}</b>: {escape(title)}\n\n"
        f"Upload the registry by sending the Excel file with caption:\n"
        f"<code>reg {body['id']}</code>"
    )


@router.message(Command("votings"))
async def cmd_votings(message: Message) -> None:
    votings = await _get("/votings", limit=10)
    if votings is None:
        await message.answer("Failed to reach API")
        return
    if not votings:
        await message.answer("No votings yet. Use POST /votings to create one.")
        return

    lines = [f"🗳️ Latest votings [{len(votings)}]:", ""]
    for v in votings:
        emoji = _STATUS_EMOJI.get(v["status"], "•")
        lines.append(
            f"{emoji} <b>#{v['id']}</b> {escape(v['title'])} — <i>{escape(v['status'])}</i>"
        )
    lines.append("")
    lines.append("Use /voting &lt;id&gt; for details.")
    await message.answer("\n".join(lines))


@router.message(Command("voting"))
async def cmd_voting_detail(message: Message) -> None:
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) < 2 or not parts[1].strip().isdigit():
        await message.answer("Usage: <code>/voting &lt;id&gt;</code>")
        return

    voting_id = int(parts[1].strip())
    rendered = await _render_voting(voting_id)
    if rendered is None:
        await message.answer(f"Voting #{voting_id} not found.")
        return

    text, keyboard = rendered
    await message.answer(text, reply_markup=keyboard)


@router.callback_query(lambda c: c.data and c.data.startswith("v:"))
async def on_voting_button(callback: CallbackQuery) -> None:
    if not callback.data:
        return
    try:
        _, action, raw_id = callback.data.split(":", 2)
        voting_id = int(raw_id)
    except ValueError:
        await callback.answer("Invalid button", show_alert=True)
        return

    if action == "refresh":
        rendered = await _render_voting(voting_id)
        if rendered is None:
            await callback.answer("Voting not found", show_alert=True)
            return
        text, keyboard = rendered
        if callback.message is not None:
            await callback.message.edit_text(text, reply_markup=keyboard)
        await callback.answer("Refreshed")
        return

    if action == "mark":
        status, _ = await _post(f"/votings/{voting_id}/ballots/mark-loaded")
        if status >= 400:
            await callback.answer(f"Failed [{status}]", show_alert=True)
            return
        rendered = await _render_voting(voting_id)
        if rendered and callback.message is not None:
            text, keyboard = rendered
            await callback.message.edit_text(text, reply_markup=keyboard)
        await callback.answer("Marked as ballots loaded")
        return

    if action == "submit":
        status, body = await _post(f"/votings/{voting_id}/submit")
        if status >= 400:
            await callback.answer(f"Failed [{status}]", show_alert=True)
            return
        job_id = (body or {}).get("job_id")
        await callback.answer(f"Submit enqueued (job {job_id})", show_alert=True)
        return

    await callback.answer()
