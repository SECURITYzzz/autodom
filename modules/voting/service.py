"""VotingService — orchestrates voting creation, registry/ballot ingestion,
match between ballots and registered apartments, and result calculation.
"""
import io
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from loguru import logger
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from core.database.models import Apartment, House, Voting, VotingStatus
from modules.voting.ballot_parser import (
    ParsedBallot,
    extract_filename_number,
    parse_ballot,
)
from modules.voting.registry_parser import ParsedApartment, parse_registry
from modules.voting.results import VotingResults, calculate_results


class VotingNotFoundError(Exception):
    pass


_SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._\-]+")
# Excel-mapping filename offset: source's get_pdf_files adds +1 to the
# number parsed from the filename to get the Excel row it maps to
# (excel_parser.py:128). Header is row 1; `ЗА-1.pdf` matches row 2.
_FILENAME_TO_EXCEL_OFFSET = 1


def _safe_filename(name: str, fallback: str = "ballot.pdf") -> str:
    """Strip any path components and dangerous chars from a user-provided filename."""
    base = Path(name).name  # drops directories
    base = _SAFE_FILENAME_RE.sub("_", base).strip("._")
    return base or fallback


@dataclass
class BatchIngestResult:
    matched: list[tuple[str, int]] = field(default_factory=list)  # (filename, apartment_id)
    unmatched: list[str] = field(default_factory=list)
    failed: list[tuple[str, str]] = field(default_factory=list)  # (filename, reason)
    skipped: list[str] = field(default_factory=list)


def _parse_float(value: str, default: float | None = None) -> float | None:
    if not value:
        return default
    try:
        return float(value.replace(",", ".").replace(" ", ""))
    except ValueError:
        return default


def _parse_share(value: str) -> float:
    """Accepts '1', '0.5', '1,0', '1/2' → float. Defaults to 1.0."""
    if not value:
        return 1.0
    value = value.replace(",", ".").strip()
    if "/" in value:
        try:
            num, denom = value.split("/", 1)
            return float(num) / float(denom)
        except (ValueError, ZeroDivisionError):
            return 1.0
    try:
        return float(value)
    except ValueError:
        return 1.0


class VotingService:
    def __init__(self, session: AsyncSession, ballots_dir: Path | str = "data/ballots") -> None:
        self._session = session
        self._ballots_dir = Path(ballots_dir)

    async def create(self, title: str, house_id: int | None = None) -> Voting:
        total_area: float | None = None
        if house_id is not None:
            house = await self._session.get(House, house_id)
            if house is not None:
                total_area = house.total_area

        voting = Voting(title=title, house_id=house_id, total_house_area=total_area)
        self._session.add(voting)
        await self._session.commit()
        await self._session.refresh(voting)
        return voting

    async def get(self, voting_id: int) -> Voting:
        voting = await self._session.scalar(
            select(Voting)
            .where(Voting.id == voting_id)
            .options(selectinload(Voting.apartments)),
        )
        if voting is None:
            raise VotingNotFoundError(f"Voting {voting_id} not found")
        return voting

    async def load_registry(self, voting_id: int, file_bytes: bytes) -> int:
        """Parse Excel registry and replace apartments for the voting.

        Returns the number of apartments loaded.
        """
        voting = await self.get(voting_id)
        parsed = parse_registry(file_bytes)

        for apt in list(voting.apartments):
            await self._session.delete(apt)
        await self._session.flush()

        for p in parsed.apartments:
            self._session.add(_apartment_from_parsed(p, voting.id))

        if voting.total_house_area is None and parsed.total_area > 0:
            voting.total_house_area = parsed.total_area
        voting.status = VotingStatus.REGISTRY_LOADED
        voting.error_message = None

        await self._session.commit()
        logger.info(
            "Registry loaded for voting {}: {} apartments ({} duplicates, {} failed)",
            voting.id, len(parsed.apartments), len(parsed.duplicates), len(parsed.failed_rows),
        )
        return len(parsed.apartments)

    async def attach_ballot(self, voting_id: int, filename: str, file_bytes: bytes) -> Apartment | None:
        """Parse a ballot PDF, save to disk and match it to an apartment.

        Returns the matched apartment or None if no match.
        """
        voting = await self.get(voting_id)
        ballot = await parse_ballot(file_bytes)
        if ballot is None:
            return None

        voting_dir = (self._ballots_dir / str(voting.id)).resolve()
        voting_dir.mkdir(parents=True, exist_ok=True)
        file_path = (voting_dir / _safe_filename(filename)).resolve()
        if voting_dir not in file_path.parents:
            logger.warning("Rejected ballot filename that escaped voting dir: {}", filename)
            return None
        file_path.write_bytes(file_bytes)

        apartment = self._match(voting.apartments, ballot)
        if apartment is None:
            logger.warning("Ballot {} did not match any apartment in voting {}", filename, voting.id)
            return None

        apartment.ballot_file = str(file_path)
        await self._session.commit()
        return apartment

    async def attach_ballots_batch(self, voting_id: int, zip_bytes: bytes) -> BatchIngestResult:
        """Ingest a zip of ballot PDFs. Replicates PRIME_Project's folder-drop flow.

        Two ingestion modes are tried per-file, in order:
          * Mode B (excel_parser.ExcelParser.get_pdf_files): extract the
            numeric suffix from the filename, add +1 to get the Excel row,
            match to the apartment with that `excel_row`. Used for scanned
            (non-readable) ballots where the filename is the only clue.
          * Mode A (PDFParser.get_apartments + parse_apartment_info): parse
            the PDF text, match by (num, last_name). Used for
            machine-readable ballots.

        Files already covered by Mode B skip Mode A. Files matching neither
        land in `unmatched`. Folders named `заполненные` and any `.xlsx`/
        `.xls` entries are skipped verbatim as in the source.

        Saves matched PDFs to `ballots_dir/<voting_id>/`.
        """
        voting = await self.get(voting_id)
        result = BatchIngestResult()

        try:
            archive = zipfile.ZipFile(io.BytesIO(zip_bytes))
        except zipfile.BadZipFile as exc:
            raise ValueError(f"Not a valid zip archive: {exc}") from exc

        voting_dir = (self._ballots_dir / str(voting.id)).resolve()
        voting_dir.mkdir(parents=True, exist_ok=True)

        # Pre-index apartments by excel_row for Mode B lookup.
        by_excel_row: dict[int, Apartment] = {
            a.excel_row: a for a in voting.apartments if a.excel_row is not None
        }

        for info in archive.infolist():
            if info.is_dir():
                continue

            # Normalise POSIX separators from the zip entry before dropping dirs.
            name = info.filename.replace("\\", "/")
            parts = [p for p in name.split("/") if p]
            if not parts:
                continue

            # Skip `заполненные/` folder (source convention — filled ballots
            # go there as output, not as input). Matches PDFParser.get_apartments:75.
            if any(p == "заполненные" for p in parts[:-1]):
                result.skipped.append(name)
                continue

            basename = parts[-1]
            lower = basename.lower()

            # Skip Excel mapping files (source excludes .xlsx / .xls in
            # PDFParser.get_apartments:76-77).
            if lower.endswith(".xlsx") or lower.endswith(".xls"):
                result.skipped.append(name)
                continue

            if not lower.endswith(".pdf"):
                result.skipped.append(name)
                continue

            try:
                file_bytes = archive.read(info)
            except Exception as exc:
                result.failed.append((name, f"read: {exc}"))
                continue

            apartment = await self._match_batch_file(basename, file_bytes, by_excel_row, voting.apartments)
            if apartment is None:
                result.unmatched.append(name)
                continue

            file_path = (voting_dir / _safe_filename(basename)).resolve()
            if voting_dir not in file_path.parents:
                result.failed.append((name, "unsafe filename"))
                continue
            file_path.write_bytes(file_bytes)
            apartment.ballot_file = str(file_path)
            result.matched.append((name, apartment.id))

        await self._session.commit()
        logger.info(
            "Batch ballots ingested for voting {}: matched={} unmatched={} failed={} skipped={}",
            voting.id,
            len(result.matched), len(result.unmatched), len(result.failed), len(result.skipped),
        )
        return result

    async def _match_batch_file(
        self,
        filename: str,
        file_bytes: bytes,
        by_excel_row: dict[int, Apartment],
        apartments: list[Apartment],
    ) -> Apartment | None:
        """Mode B then Mode A (see attach_ballots_batch docstring)."""
        # --- Mode B: filename-number → excel_row lookup ---
        number = extract_filename_number(filename)
        if number is not None:
            apt = by_excel_row.get(number + _FILENAME_TO_EXCEL_OFFSET)
            if apt is not None:
                return apt

        # --- Mode A: parse PDF text and match by (num, last_name) ---
        ballot = await parse_ballot(file_bytes)
        if ballot is None:
            return None
        return self._match(apartments, ballot)

    @staticmethod
    def _match(apartments: list[Apartment], ballot: ParsedBallot) -> Apartment | None:
        if not ballot.num:
            return None
        candidates = [a for a in apartments if a.number == ballot.num]
        if len(candidates) == 1:
            return candidates[0]
        if ballot.second_name:
            named = [
                a for a in candidates
                if (a.last_name or "").lower() == ballot.second_name.lower()
            ]
            if len(named) == 1:
                return named[0]
        return None

    async def mark_ballots_loaded(self, voting_id: int) -> None:
        voting = await self.get(voting_id)
        voting.status = VotingStatus.BALLOTS_LOADED
        await self._session.commit()

    async def results(self, voting_id: int) -> VotingResults:
        voting = await self.get(voting_id)
        return calculate_results(list(voting.apartments), voting.total_house_area)


def _apartment_from_parsed(p: ParsedApartment, voting_id: int) -> Apartment:
    """Persist-side normalisation of a ParsedApartment.

    The parser keeps source-faithful string types (area / share as strings);
    this helper projects them onto the typed DB columns. `ownership_type` is
    stored as the raw ru string so the uploader can map it to rightTypeCode.
    """
    return Apartment(
        voting_id=voting_id,
        excel_row=p.excel_row,
        number=p.num,
        last_name=p.second_name or None,
        first_name=p.name or None,
        middle_name=p.patronymic or None,
        area=_parse_float(p.area),
        share=_parse_share(p.share),
        ownership_type=p.type or None,
        registration_number=p.registration_number or None,
        registration_date=p.registration_date or None,
    )
