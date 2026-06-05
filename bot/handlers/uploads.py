"""File-upload handler.

Usage: send a document to the bot with a caption:
  - "reg <voting_id>"     — upload Excel registry
  - "ballot <voting_id>"  — upload a single PDF ballot
  - "ballots <voting_id>" — upload a zip archive of PDF ballots (batch)

The bot downloads the file from Telegram, forwards it to the API as multipart,
and replies with the result.
"""
import io
import re

from aiogram import F, Router
from aiogram.types import Message
from aiohttp import ClientSession, FormData
from loguru import logger

from core.config import settings

router = Router()

_REG_RE = re.compile(r"^\s*reg\s+(\d+)\s*$", re.IGNORECASE)
# Note: _BALLOTS_RE is checked BEFORE _BALLOT_RE so the plural doesn't shadow.
_BALLOTS_RE = re.compile(r"^\s*ballots\s+(\d+)\s*$", re.IGNORECASE)
_BALLOT_RE = re.compile(r"^\s*ballot\s+(\d+)\s*$", re.IGNORECASE)


async def _upload(api_path: str, filename: str, content: bytes) -> tuple[int, dict | None]:
    form = FormData()
    form.add_field("file", io.BytesIO(content), filename=filename)
    url = f"{settings.API_URL}{api_path}"
    async with ClientSession() as session:
        async with session.post(url, data=form) as resp:
            try:
                body = await resp.json()
            except Exception:
                body = None
            return resp.status, body


@router.message(F.document)
async def handle_document(message: Message) -> None:
    caption = (message.caption or "").strip()
    if not caption:
        await message.reply(
            "Add a caption:\n"
            "• <code>reg &lt;voting_id&gt;</code> — Excel registry\n"
            "• <code>ballot &lt;voting_id&gt;</code> — single PDF ballot\n"
            "• <code>ballots &lt;voting_id&gt;</code> — zip of PDF ballots"
        )
        return

    reg_match = _REG_RE.match(caption)
    # Plural MUST be checked before singular — `_BALLOT_RE` would otherwise
    # also match "ballots 5" (the trailing 's' is consumed by \s+).
    batch_match = _BALLOTS_RE.match(caption)
    ballot_match = _BALLOT_RE.match(caption) if not batch_match else None
    if not (reg_match or ballot_match or batch_match):
        await message.reply(
            "Unknown caption. Use <code>reg &lt;id&gt;</code>, "
            "<code>ballot &lt;id&gt;</code> or <code>ballots &lt;id&gt;</code>."
        )
        return

    doc = message.document
    if doc is None:
        return
    default_name = (
        "registry.xlsx" if reg_match
        else "ballots.zip" if batch_match
        else "ballot.pdf"
    )
    filename = doc.file_name or default_name

    buf = io.BytesIO()
    await message.bot.download(doc, destination=buf)
    content = buf.getvalue()

    if reg_match:
        voting_id = int(reg_match.group(1))
        status, body = await _upload(f"/votings/{voting_id}/registry", filename, content)
        if status == 200 and body:
            await message.reply(f"✅ Registry loaded: {body.get('loaded_apartments')} apartments.")
        elif status == 404:
            await message.reply(f"Voting #{voting_id} not found.")
        else:
            logger.warning("Registry upload failed | voting={} status={}", voting_id, status)
            await message.reply(f"❌ Registry upload failed [{status}].")
        return

    if batch_match:
        voting_id = int(batch_match.group(1))
        status, body = await _upload(
            f"/votings/{voting_id}/ballots/batch", filename, content,
        )
        if status == 200 and body:
            matched = len(body.get("matched") or [])
            unmatched = len(body.get("unmatched") or [])
            failed = len(body.get("failed") or [])
            skipped = len(body.get("skipped") or [])
            await message.reply(
                f"✅ Batch processed:\n"
                f"• matched: {matched}\n"
                f"• unmatched: {unmatched}\n"
                f"• failed: {failed}\n"
                f"• skipped: {skipped}"
            )
        elif status == 400:
            await message.reply(f"❌ Bad archive: {(body or {}).get('detail', 'invalid zip')}")
        elif status == 404:
            await message.reply(f"Voting #{voting_id} not found.")
        else:
            logger.warning("Batch upload failed | voting={} status={}", voting_id, status)
            await message.reply(f"❌ Batch upload failed [{status}].")
        return

    voting_id = int(ballot_match.group(1))  # type: ignore[union-attr]
    status, body = await _upload(f"/votings/{voting_id}/ballots", filename, content)
    if status == 200 and body:
        matched = body.get("matched_apartment_id")
        if matched:
            await message.reply(f"✅ Ballot matched apartment #{matched}.")
        else:
            await message.reply("⚠️ Ballot saved but did not match any apartment in the registry.")
    elif status == 404:
        await message.reply(f"Voting #{voting_id} not found.")
    else:
        logger.warning("Ballot upload failed | voting={} status={}", voting_id, status)
        await message.reply(f"❌ Ballot upload failed [{status}].")
