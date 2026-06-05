from loguru import logger
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from core.database.models import Voting, VotingStatus
from core.database.session import async_session_maker
from modules.voting.uploader import GisAuthError, GisUploadError, GisVotingUploader


async def submit_voting_ballots(ctx: dict, voting_id: int) -> dict:
    """Submit all recorded ballots for a voting to GIS ЖКХ.

    Status flow: BALLOTS_LOADED → SUBMITTING → SUBMITTED / FAILED.
    """
    async with async_session_maker() as session:
        voting = await session.scalar(
            select(Voting)
            .where(Voting.id == voting_id)
            .options(selectinload(Voting.apartments)),
        )
        if voting is None:
            logger.error("Voting {} not found", voting_id)
            return {"status": "not_found"}

        apartments = list(voting.apartments)
        voting.status = VotingStatus.SUBMITTING
        voting.error_message = None
        await session.commit()

        try:
            # Operator cookies must be injected from a secure store keyed by org
            # (not implemented: ЕСИА login automation is out of MVP scope).
            cookies = ctx.get("gis_cookies") or {}
            async with GisVotingUploader(cookies=cookies) as uploader:
                result = await uploader.submit_voting(voting, apartments)
        except (GisAuthError, GisUploadError) as exc:
            voting.status = VotingStatus.FAILED
            voting.error_message = str(exc)
            await session.commit()
            logger.error("Voting {} submit failed: {}", voting_id, exc)
            await ctx["redis"].enqueue_job(
                "send_admin_notification",
                f"❌ Voting <b>{voting.title}</b> submit failed: {exc}",
            )
            return {"status": "failed", "reason": str(exc)}

        voting.status = VotingStatus.SUBMITTED
        await session.commit()

    await ctx["redis"].enqueue_job(
        "send_admin_notification",
        f"✅ Voting <b>{voting.title}</b> submitted: "
        f"{result.submitted} ballots, {len(result.failed)} failed.",
    )
    return {
        "status": "submitted",
        "submitted": result.submitted,
        "skipped": result.skipped,
        "failed": len(result.failed),
    }
