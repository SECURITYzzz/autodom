from arq.connections import ArqRedis
from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.dependencies import get_arq, get_db
from core.database.models import Attack, LicenseEntry
from modules.monitoring.schemas import AttackRead, LicenseEntryRead

router = APIRouter(prefix="/monitoring", tags=["monitoring"])


@router.get("/attacks", response_model=list[AttackRead])
async def list_attacks(
    limit: int = Query(100, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
) -> list[Attack]:
    stmt = (
        select(Attack)
        .order_by(Attack.detected_at.desc())
        .limit(limit)
        .offset(offset)
    )
    result = await db.execute(stmt)
    return list(result.scalars().all())


@router.get("/entries", response_model=list[LicenseEntryRead])
async def list_entries(
    limit: int = Query(100, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
) -> list[LicenseEntry]:
    stmt = (
        select(LicenseEntry)
        .order_by(LicenseEntry.detected_at.desc())
        .limit(limit)
        .offset(offset)
    )
    result = await db.execute(stmt)
    return list(result.scalars().all())


@router.post("/scan", status_code=202)
async def trigger_scan(arq: ArqRedis = Depends(get_arq)) -> dict:
    job = await arq.enqueue_job("run_monitoring_scan")
    return {"job_id": job.job_id if job else None}
