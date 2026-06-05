from datetime import datetime

from pydantic import BaseModel, ConfigDict

from core.database.models import Vote, VotingStatus


class VotingCreate(BaseModel):
    title: str
    house_id: int | None = None


class ApartmentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    number: str
    last_name: str | None
    first_name: str | None
    middle_name: str | None
    area: float | None
    share: float
    vote: Vote
    ballot_file: str | None
    submitted_at: datetime | None


class VotingRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    house_id: int | None
    title: str
    voting_guid: str | None
    total_house_area: float | None
    status: VotingStatus
    error_message: str | None
    created_at: datetime
    updated_at: datetime


class VotingDetail(VotingRead):
    apartments: list[ApartmentRead] = []


class ResultsRead(BaseModel):
    total_house_area: float
    participating_area: float
    votes_for: float
    votes_against: float
    votes_abstain: float
    not_voted_area: float
    quorum_fraction: float
    quorum_met: bool
    for_fraction: float
    against_fraction: float
    passed: bool


class RegistryUploadResult(BaseModel):
    loaded_apartments: int


class BallotUploadResult(BaseModel):
    matched_apartment_id: int | None
    filename: str


class BallotBatchResult(BaseModel):
    matched: list[tuple[str, int]]  # (filename, apartment_id)
    unmatched: list[str]
    failed: list[tuple[str, str]]  # (filename, reason)
    skipped: list[str]
