from arq.connections import ArqRedis
from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from api.dependencies import get_arq, get_db
from core.database.models import Voting
from modules.voting.schemas import (
    ApartmentRead,
    BallotBatchResult,
    BallotUploadResult,
    RegistryUploadResult,
    ResultsRead,
    VotingCreate,
    VotingDetail,
    VotingRead,
)
from modules.voting.service import VotingNotFoundError, VotingService

router = APIRouter(prefix="/votings", tags=["votings"])


@router.get("", response_model=list[VotingRead])
async def list_votings(
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
) -> list[Voting]:
    stmt = select(Voting).order_by(Voting.created_at.desc()).limit(limit).offset(offset)
    result = await db.execute(stmt)
    return list(result.scalars().all())


@router.post("", response_model=VotingRead, status_code=201)
async def create_voting(payload: VotingCreate, db: AsyncSession = Depends(get_db)) -> Voting:
    return await VotingService(db).create(title=payload.title, house_id=payload.house_id)


@router.get("/{voting_id}", response_model=VotingDetail)
async def get_voting(voting_id: int, db: AsyncSession = Depends(get_db)) -> Voting:
    voting = await db.scalar(
        select(Voting)
        .where(Voting.id == voting_id)
        .options(selectinload(Voting.apartments)),
    )
    if voting is None:
        raise HTTPException(404, "Voting not found")
    return voting


@router.get("/{voting_id}/apartments", response_model=list[ApartmentRead])
async def list_apartments(voting_id: int, db: AsyncSession = Depends(get_db)) -> list:
    try:
        voting = await VotingService(db).get(voting_id)
    except VotingNotFoundError:
        raise HTTPException(404, "Voting not found")
    return list(voting.apartments)


@router.post("/{voting_id}/registry", response_model=RegistryUploadResult)
async def upload_registry(
    voting_id: int,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
) -> RegistryUploadResult:
    content = await file.read()
    try:
        count = await VotingService(db).load_registry(voting_id, content)
    except VotingNotFoundError:
        raise HTTPException(404, "Voting not found")
    return RegistryUploadResult(loaded_apartments=count)


@router.post("/{voting_id}/ballots", response_model=BallotUploadResult)
async def upload_ballot(
    voting_id: int,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
) -> BallotUploadResult:
    content = await file.read()
    try:
        apartment = await VotingService(db).attach_ballot(
            voting_id, file.filename or "ballot.pdf", content,
        )
    except VotingNotFoundError:
        raise HTTPException(404, "Voting not found")
    return BallotUploadResult(
        matched_apartment_id=apartment.id if apartment else None,
        filename=file.filename or "ballot.pdf",
    )


@router.post("/{voting_id}/ballots/batch", response_model=BallotBatchResult)
async def upload_ballots_batch(
    voting_id: int,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
) -> BallotBatchResult:
    """Batch ballot upload — zip of PDFs.

    Restores PRIME_Project's folder-drop flow for ballots. See
    VotingService.attach_ballots_batch for the two ingestion modes.
    """
    content = await file.read()
    try:
        result = await VotingService(db).attach_ballots_batch(voting_id, content)
    except VotingNotFoundError:
        raise HTTPException(404, "Voting not found")
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return BallotBatchResult(
        matched=result.matched,
        unmatched=result.unmatched,
        failed=result.failed,
        skipped=result.skipped,
    )


@router.post("/{voting_id}/ballots/mark-loaded", response_model=VotingRead)
async def mark_ballots_loaded(voting_id: int, db: AsyncSession = Depends(get_db)) -> Voting:
    service = VotingService(db)
    try:
        await service.mark_ballots_loaded(voting_id)
        return await service.get(voting_id)
    except VotingNotFoundError:
        raise HTTPException(404, "Voting not found")


@router.get("/{voting_id}/results", response_model=ResultsRead)
async def get_results(voting_id: int, db: AsyncSession = Depends(get_db)) -> ResultsRead:
    try:
        results = await VotingService(db).results(voting_id)
    except VotingNotFoundError:
        raise HTTPException(404, "Voting not found")
    return ResultsRead(
        total_house_area=results.total_house_area,
        participating_area=results.participating_area,
        votes_for=results.votes_for,
        votes_against=results.votes_against,
        votes_abstain=results.votes_abstain,
        not_voted_area=results.not_voted_area,
        quorum_fraction=results.quorum_fraction,
        quorum_met=results.quorum_met,
        for_fraction=results.for_fraction,
        against_fraction=results.against_fraction,
        passed=results.passed,
    )


@router.post("/{voting_id}/submit", status_code=202)
async def submit_voting(
    voting_id: int,
    db: AsyncSession = Depends(get_db),
    arq: ArqRedis = Depends(get_arq),
) -> dict:
    try:
        await VotingService(db).get(voting_id)
    except VotingNotFoundError:
        raise HTTPException(404, "Voting not found")
    job = await arq.enqueue_job("submit_voting_ballots", voting_id)
    return {"job_id": job.job_id if job else None}
