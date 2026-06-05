from datetime import date, datetime

from pydantic import BaseModel, ConfigDict


class AttackRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    competitor_inn: str
    competitor_name: str | None
    contract_number: str
    contract_date: date | None
    managed_date_start: date | None
    managed_date_end: date | None
    published_date: date | None
    house_guid: str
    house_address: str
    public_url: str | None
    detected_at: datetime


class LicenseEntryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_inn: str
    organization_name: str | None
    gis_guid: str
    entry_type_code: str
    entry_type_name: str | None
    publish_date: datetime | None
    house_address: str | None
    is_actual: bool
    public_url: str | None
    detected_at: datetime


class ScanResult(BaseModel):
    new_attacks: int
    new_entries: int
