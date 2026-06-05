from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.exc import IntegrityError

from api.dependencies import get_db
from core.database.models import Organization, OrganizationType

router = APIRouter(prefix="/organizations", tags=["organizations"])


class OrganizationCreate(BaseModel):
    inn: str = Field(..., min_length=10, max_length=12)
    type: OrganizationType


class OrganizationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    inn: str
    name: str | None
    root_guid: str | None
    type: OrganizationType
    created_at: datetime


@router.get("", response_model=list[OrganizationRead])
async def list_organizations(
    type: OrganizationType | None = None,
    db: AsyncSession = Depends(get_db),
) -> list[Organization]:
    stmt = select(Organization).order_by(Organization.id)
    if type is not None:
        stmt = stmt.where(Organization.type == type)
    result = await db.execute(stmt)
    return list(result.scalars().all())


@router.post("", response_model=OrganizationRead, status_code=status.HTTP_201_CREATED)
async def create_organization(
    payload: OrganizationCreate,
    db: AsyncSession = Depends(get_db),
) -> Organization:
    org = Organization(inn=payload.inn, type=payload.type)
    db.add(org)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "Organization with this INN already exists")
    await db.refresh(org)
    return org


@router.delete("/{org_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_organization(org_id: int, db: AsyncSession = Depends(get_db)) -> None:
    org = await db.get(Organization, org_id)
    if not org:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Organization not found")
    await db.delete(org)
    await db.commit()
