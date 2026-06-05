"""Quorum and voting results calculator.

Russian housing law: one vote per square metre of owned area. Quorum threshold
is > 50% of the total house area by default. A decision passes if votes FOR
exceed votes AGAINST (simple majority of those who voted); some decisions
require > 2/3 of total — callers can pick the threshold.
"""
from dataclasses import dataclass

from core.database.models import Apartment, Vote

QUORUM_FRACTION = 0.5


@dataclass(frozen=True)
class VotingResults:
    total_house_area: float
    participating_area: float
    votes_for: float
    votes_against: float
    votes_abstain: float
    not_voted_area: float

    @property
    def quorum_fraction(self) -> float:
        if self.total_house_area <= 0:
            return 0.0
        return self.participating_area / self.total_house_area

    @property
    def quorum_met(self) -> bool:
        return self.quorum_fraction > QUORUM_FRACTION

    @property
    def for_fraction(self) -> float:
        if self.participating_area <= 0:
            return 0.0
        return self.votes_for / self.participating_area

    @property
    def against_fraction(self) -> float:
        if self.participating_area <= 0:
            return 0.0
        return self.votes_against / self.participating_area

    @property
    def passed(self) -> bool:
        """Simple-majority outcome: passes if FOR strictly beats AGAINST and quorum is met."""
        return self.quorum_met and self.votes_for > self.votes_against


def _weight(apartment: Apartment) -> float:
    area = apartment.area or 0.0
    return area * (apartment.share or 1.0)


def calculate_results(apartments: list[Apartment], total_house_area: float | None) -> VotingResults:
    votes_for = votes_against = votes_abstain = not_voted = 0.0

    for apt in apartments:
        weight = _weight(apt)
        match apt.vote:
            case Vote.FOR:
                votes_for += weight
            case Vote.AGAINST:
                votes_against += weight
            case Vote.ABSTAIN:
                votes_abstain += weight
            case Vote.NOT_VOTED:
                not_voted += weight

    participating = votes_for + votes_against + votes_abstain
    total = total_house_area if total_house_area and total_house_area > 0 else (
        participating + not_voted
    )

    return VotingResults(
        total_house_area=total,
        participating_area=participating,
        votes_for=votes_for,
        votes_against=votes_against,
        votes_abstain=votes_abstain,
        not_voted_area=not_voted,
    )
