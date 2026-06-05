"""Authenticated GIS ЖКХ voting uploader.

Endpoints, headers, payload shape and the SNILS / passport-number
generation logic are ported verbatim from PRIME_Project/GIS_JKH.py:
  * upload_pdf               — line 1007
  * get_voting_info          — line 399
  * upload_form              — line 433 (retry loop + random identifiers)
  * generate_snils           — line 631
  * verify_voting_decisions  — line 730

Why random identifiers: source registry Excel has no passport series/number
and in most cases no SNILS either. GIS ЖКХ requires both fields, so the
original project fills them with valid random values and re-tries on
`IncorrectSnilsException`. This behaviour is preserved 1:1.

Known architectural deviations from the source (not behavioural inventions —
they follow from autodom's stricter data model):

  * Per-question votes: source supports `apartment['all_votes']` (a per-
    question list) and falls back to an organization-wide `self.decisions`
    default. Autodom stores a single Vote enum per apartment, which matches
    the source's happy path (no per-question votes parsed from the ballot)
    but not the class-level default list.
  * NOT_VOTED skip: autodom has an explicit NOT_VOTED sentinel; the source
    assumes every apartment has a vote via `self.decisions`. Apartments
    marked NOT_VOTED are skipped rather than fabricated.

Authentication: operator cookies (including `suimSessionGuid`) are obtained
out-of-band from a logged-in ЕСИА session. Automating that login is out of
scope for this MVP.
"""
import asyncio
import os
import random
import uuid
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

import aiohttp
from loguru import logger

from core.database.models import Apartment, Vote, Voting

BASE = "https://my.dom.gosuslugi.ru"
UPLOAD_FILE_URL = f"{BASE}/filestore/api/rest/services/filestore/uploadFile"
VOTING_INFO_URL = f"{BASE}/voting/api/rest/services/message/{{voting_guid}}"
SUBMIT_DECISION_URL = f"{BASE}/voting/api/rest/services/owner/decision/groupAoss/writing"
VERIFY_DECISION_URL = (
    f"{BASE}/voting/api/rest/services/owner/decision/search;page=1;itemsPerPage=10000"
)

# rightTypeCode values from the live GIS API — keyed by the ownership_type
# string persisted by the registry parser. Matches PRIME_Project/GIS_JKH.py:466.
RIGHT_TYPE_CODES: dict[str, str] = {
    "индивидуальная": "001001000000",
    "совместная": "001003000000",
    "долевая": "001002000000",
}

# memberDecision values from the live GIS API.
_VOTE_MAPPING: dict[Vote, str] = {
    Vote.FOR: "TRUE",
    Vote.AGAINST: "FALSE",
    Vote.ABSTAIN: "ABSTENT",
}

# User-Agent and sec-ch-ua strings are copied verbatim from the source so
# the wire fingerprint matches GIS ЖКХ's expected client. Three variants:
# _UPLOAD_UA for filestore upload_pdf (Chrome/134, GIS_JKH.py:1060),
# _INFO_UA for get_voting_info (Chrome/136, GIS_JKH.py:405),
# _SUBMIT_UA for decision submission (Chrome/138, GIS_JKH.py:556).
_UPLOAD_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/134.0.0.0 YaBrowser/25.4.0.0 Safari/537.36"
)
_UPLOAD_SEC_CH_UA = (
    '"Chromium";v="134", "Not:A-Brand";v="24", "YaBrowser";v="25.4", "Yowser";v="2.5"'
)
_INFO_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/136.0.0.0 YaBrowser/25.6.0.0 Safari/537.36"
)
_SUBMIT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/138.0.0.0 YaBrowser/25.8.0.0 Safari/537.36"
)
_SUBMIT_SEC_CH_UA = (
    '"Not)A;Brand";v="8", "Chromium";v="138", "YaBrowser";v="25.8", "Yowser";v="2.5"'
)

_ALREADY_EXIST_TITLES = frozenset((
    "JointDecisionsAlreadyExistsException",
    "GroupDecisionAlreadyExistException",
))

_MAX_SNILS_ATTEMPTS = 5


class GisUploadError(Exception):
    pass


class GisAuthError(GisUploadError):
    """Cookies missing/expired."""


@dataclass
class UploadResult:
    submitted: int
    skipped: int
    failed: list[tuple[str, str]]  # (apartment.number, reason)


@dataclass
class VerifyResult:
    all_found: bool
    all_correct: bool
    details: dict


def generate_snils() -> str:
    """Generate a checksum-valid 11-digit SNILS. Ported from GIS_JKH.py:631.

    Returns 11 digits with no separators (same as the live API expects).
    """
    # First three digits: 001-899 excluding 666.
    while True:
        first_part = random.randint(1, 899)
        if first_part != 666:
            break
    first_part_str = f"{first_part:03d}"
    middle_part = f"{random.randint(0, 999):03d}"
    last_part = f"{random.randint(0, 999):03d}"
    base_number = first_part_str + middle_part + last_part

    # Checksum: coefficients 9..1.
    checksum = 0
    for i in range(9):
        digit = int(base_number[i])
        coefficient = 9 - i
        checksum += digit * coefficient

    if checksum < 100:
        control_number = checksum
    elif checksum in (100, 101):
        control_number = 0
    else:
        control_number = checksum % 101
        if control_number == 100:
            control_number = 0

    return base_number + f"{control_number:02d}"


def _right_type_code(ownership_type: str | None) -> str:
    """Strict dict lookup — matches `right_type_codes[apartment["type"]]`
    in GIS_JKH.py:471. Raises KeyError if ownership_type is missing/unknown;
    callers must persist a valid value (the registry parser guarantees this)."""
    if ownership_type is None:
        raise KeyError("ownership_type is None")
    return RIGHT_TYPE_CODES[ownership_type]


def _share_num_denom(
    ownership_type: str | None, share: float | None,
) -> tuple[str | None, str | None]:
    """Strict match on 'долевая' — exactly like the source (GIS_JKH.py:473-480)."""
    if ownership_type != "долевая":
        return None, None
    try:
        frac = Fraction(share or 1.0).limit_denominator(100000)
        return str(frac.numerator), str(frac.denominator)
    except (ValueError, ZeroDivisionError):
        return None, None


def _area_to_wire(value: float | None) -> str:
    """Project DB area (Float | None) back to the source's string semantics.

    Source sends `apartment["area"].replace(',', '.')` — always a string,
    empty when the registry row had no area. Port mirrors that: empty string
    when None, otherwise the str() of the float with commas normalised.
    """
    if value is None:
        return ""
    return str(value).replace(",", ".")


class GisVotingUploader:
    def __init__(self, cookies: dict[str, str]) -> None:
        self._cookies = cookies
        self._session: aiohttp.ClientSession | None = None

    async def __aenter__(self) -> "GisVotingUploader":
        if "suimSessionGuid" not in self._cookies:
            raise GisAuthError(
                "suimSessionGuid cookie missing — operator session not authenticated"
            )
        self._session = aiohttp.ClientSession(cookies=self._cookies)
        return self

    async def __aexit__(self, *_) -> None:
        if self._session is not None:
            await self._session.close()

    # ---- upload_pdf (ported from PRIME_Project/GIS_JKH.py:1007) ----
    async def upload_pdf(self, file_path: Path) -> str | None:
        if not file_path.exists():
            return None
        file_name = file_path.name
        file_size = file_path.stat().st_size
        flow_identifier = f"{file_size}-{file_name.replace('.', '')}"

        form = aiohttp.FormData()
        form.add_field("context", "voting")
        form.add_field("description", file_name)
        form.add_field("fileName", file_name)
        form.add_field("chunkNumber", "1")
        form.add_field("totalChunks", "1")
        form.add_field("fileSize", str(file_size))
        form.add_field("flowChunkNumber", "1")
        form.add_field("flowChunkSize", "5242880")  # 5 MB
        form.add_field("flowCurrentChunkSize", str(file_size))
        form.add_field("flowTotalSize", str(file_size))
        form.add_field("flowIdentifier", flow_identifier)
        form.add_field("flowFilename", file_name)
        form.add_field("flowRelativePath", file_name)
        form.add_field("flowTotalChunks", "1")

        with file_path.open("rb") as f:
            form.add_field("file", f, filename=file_name, content_type="application/pdf")

            # Headers verbatim from GIS_JKH.py:1054-1067.
            headers = {
                "Accept": "*/*",
                "Accept-Language": "ru,en;q=0.9",
                "Connection": "keep-alive",
                "Origin": BASE,
                "Referer": f"{BASE}/organization-cabinet/",
                "User-Agent": _UPLOAD_UA,
                "Sec-Fetch-Dest": "empty",
                "Sec-Fetch-Mode": "cors",
                "Sec-Fetch-Site": "same-origin",
                "sec-ch-ua": _UPLOAD_SEC_CH_UA,
                "sec-ch-ua-mobile": "?0",
                "sec-ch-ua-platform": '"Windows"',
            }
            assert self._session is not None
            async with self._session.post(UPLOAD_FILE_URL, data=form, headers=headers) as resp:
                if resp.status != 200:
                    logger.error("upload_pdf {}: HTTP {}", file_name, resp.status)
                    return None
                body = await resp.json()
                return body.get("guid")

    # ---- get_voting_info (ported from PRIME_Project/GIS_JKH.py:399) ----
    async def get_voting_info(self, voting_guid: str) -> dict | None:
        url = VOTING_INFO_URL.format(voting_guid=voting_guid)
        # Headers verbatim from GIS_JKH.py:403-406 (note Chrome/136 UA, not /138).
        headers = {"Accept": "application/json; charset=utf-8", "User-Agent": _INFO_UA}
        assert self._session is not None
        async with self._session.get(url, headers=headers) as resp:
            if resp.status != 200:
                logger.error("get_voting_info {}: HTTP {}", voting_guid, resp.status)
                return None
            return await resp.json()

    # ---- verify_voting_decisions (ported from PRIME_Project/GIS_JKH.py:730) ----
    async def verify_voting_decisions(
        self,
        apartment: Apartment,
        voting_guid: str,
        questions: list[dict],
        expected_decision: str,
    ) -> VerifyResult:
        """Post-submit check that every question now carries the expected
        memberDecision for this owner. Fires after a successful 200 OK to
        mirror GIS_JKH.py:578-603 — purely informational logging."""
        # Headers verbatim from GIS_JKH.py:746-752.
        headers = {
            "Accept": "application/json; charset=utf-8",
            "Content-Type": "application/json;charset=UTF-8",
            "Session-GUID": self._cookies["suimSessionGuid"],
            "Request-GUID": str(uuid.uuid4()),
            "State-GUID": f"/voting/message/view/{voting_guid}",
        }
        assert self._session is not None
        try:
            async with self._session.post(
                VERIFY_DECISION_URL,
                json={"votingGuid": voting_guid},
                headers=headers,
            ) as resp:
                if resp.status != 200:
                    return VerifyResult(False, False, {"error": "Не удалось получить список решений"})
                data = await resp.json()
        except Exception as e:
            return VerifyResult(False, False, {"error": str(e)})

        items = data.get("items") or []

        # Match owners by lastName+firstName (source uses second_name/name).
        our_decisions: list[dict] = []
        for item in items:
            owner = item.get("owner") or {}
            person = owner.get("person") or {}
            if person.get("lastName") == (apartment.last_name or "") \
                    and person.get("firstName") == (apartment.first_name or ""):
                our_decisions.append(item)

        if not our_decisions:
            return VerifyResult(
                False, False, {"error": "Не найдено ни одного решения для указанного ФИО"},
            )

        decisions_by_question = {d["question"]["guid"]: d for d in our_decisions}

        # Every question should carry `expected_decision` (autodom stores one
        # vote per apartment; see module docstring).
        results: dict[str, dict] = {}
        all_found = True
        all_correct = True
        for question in questions:
            q_guid = question["guid"]
            decision = decisions_by_question.get(q_guid)
            if not decision:
                results[q_guid] = {"status": "NOT_FOUND", "expected": expected_decision}
                all_found = False
                continue
            actual = decision.get("memberDecision")
            is_correct = actual == expected_decision
            results[q_guid] = {
                "status": "FOUND",
                "expected": expected_decision,
                "actual": actual,
                "correct": is_correct,
            }
            if not is_correct:
                all_correct = False

        return VerifyResult(
            all_found, all_correct,
            {"total_decisions": len(our_decisions), "results": results},
        )

    # ---- upload_form (ported from PRIME_Project/GIS_JKH.py:433) ----
    async def _submit_one(
        self,
        voting_guid: str,
        apartment: Apartment,
        questions: list[dict],
    ) -> None:
        member_decision = _VOTE_MAPPING.get(apartment.vote)
        if member_decision is None:
            raise GisUploadError(f"Cannot submit vote={apartment.vote}")

        # Source requires a ballot PDF (GIS_JKH.py:462-464). Match verbatim.
        if not apartment.ballot_file:
            raise GisUploadError("apartment has no ballot_file — refusing to submit")
        content_guid = await self.upload_pdf(Path(apartment.ballot_file))
        if content_guid is None:
            raise GisUploadError("upload_pdf failed")

        right_type_code = _right_type_code(apartment.ownership_type)
        share_num, share_denom = _share_num_denom(apartment.ownership_type, apartment.share)

        # Source collapses `votes` to one memberDecision per question. Autodom's
        # single Vote enum maps to one memberDecision repeated for every
        # question — equivalent to source's `self.decisions` default with a
        # single value. See module docstring for rationale.
        decisions = [
            {
                "question": {"guid": q["guid"]},
                "guid": None,
                "memberDecision": member_decision,
                "editable": True,
            }
            for q in questions
        ]

        ballot_path = Path(apartment.ballot_file)
        attachments = [{
            "fileName": os.path.basename(ballot_path.name),
            "description": os.path.basename(ballot_path.name),
            "contentType": "application/pdf",
            "fileSize": ballot_path.stat().st_size,
            "contentGuid": content_guid,
        }]

        # regShareDate: source unconditionally replaces '00.' with '01.'
        # (GIS_JKH.py:514) because cadastral exports occasionally carry '00.MM'
        # as a placeholder for unknown day. Preserved verbatim.
        reg_date = (apartment.registration_date or "").replace("00.", "01.")

        # --- Retry loop ported verbatim from upload_form (GIS_JKH.py:487) ---
        for attempt in range(1, _MAX_SNILS_ATTEMPTS + 1):
            if attempt == 1:
                snils = apartment.snils or generate_snils()
            else:
                snils = generate_snils()

            payload = {
                "votingGuid": voting_guid,
                "ownerInfo": {
                    "legalOwnerForm": "PHYSICAL_PERSON",
                    "lastName": apartment.last_name or "",
                    "firstName": apartment.first_name or "",
                    "snils": snils,
                    "identificationDocumentTypeCode": "1",  # Passport RF
                    # Random values — source has no passport data in registry (GIS_JKH.py:510).
                    "identificationDocumentNumber": str(random.randint(100000, 999999)),
                    "identificationDocumentSeries": str(random.randint(1000, 9999)),
                    "shares": [{
                        "regShareNumber": apartment.registration_number or "",
                        "regShareDate": reg_date,
                        "premiseNumber": apartment.number,
                        "totalSquare": _area_to_wire(apartment.area),
                        "rightTypeCode": right_type_code,
                        "shareSize": {"sizeNum": share_num, "sizeDenom": share_denom},
                        "fakeShare": True,
                    }],
                },
                "hasRepresentative": False,
                "representativeDocumentAttachments": [],
                "attachments": attachments,
                "searchDecisionGuid": None,
                "fromProtocol": False,
                "decisions": decisions,
                "userTimeZone": "Europe/Moscow",
            }

            # Headers verbatim from GIS_JKH.py:543-560.
            headers = {
                "Accept": "application/json; charset=utf-8",
                "Accept-Language": "ru,en;q=0.9",
                "Connection": "keep-alive",
                "Content-Type": "application/json;charset=UTF-8",
                "Origin": BASE,
                "Referer": f"{BASE}/organization-cabinet/",
                "Request-Guid": str(uuid.uuid4()),
                "Sec-Fetch-Dest": "empty",
                "Sec-Fetch-Mode": "cors",
                "Sec-Fetch-Site": "same-origin",
                "Session-Guid": self._cookies["suimSessionGuid"],
                "State-Guid": f"/voting/decisions/create/{voting_guid}/",
                "User-Agent": _SUBMIT_UA,
                "sec-ch-ua": _SUBMIT_SEC_CH_UA,
                "sec-ch-ua-mobile": "?0",
                "sec-ch-ua-platform": '"Windows"',
            }

            assert self._session is not None
            async with self._session.post(
                SUBMIT_DECISION_URL, json=payload, headers=headers,
            ) as resp:
                if resp.status == 200:
                    # Source gates verify on empty body (GIS_JKH.py:579-605):
                    # a non-empty 200 body is a soft-error envelope (logged)
                    # rather than a successful submission to verify.
                    content = await resp.text()
                    if content == "":
                        verify = await self.verify_voting_decisions(
                            apartment, voting_guid, questions, member_decision,
                        )
                        if not verify.all_found:
                            logger.error(
                                "Apt #{}: не все ответы найдены: {}",
                                apartment.number, verify.details,
                            )
                        if not verify.all_correct:
                            logger.error(
                                "Apt #{}: найдены некорректные ответы: {}",
                                apartment.number, verify.details,
                            )
                    else:
                        logger.error("Apt #{}: {}", apartment.number, content)
                    return

                try:
                    body = await resp.json()
                    title = body.get("title") or ""
                except Exception:
                    title = await resp.text()

                if title in _ALREADY_EXIST_TITLES:
                    logger.info("Ballot #{} already submitted", apartment.number)
                    return

                if resp.status == 400 and title == "IncorrectSnilsException":
                    if attempt < _MAX_SNILS_ATTEMPTS:
                        logger.warning(
                            "Некорректный СНИЛС для квартиры #{} (попытка {}/{}): {}",
                            apartment.number, attempt, _MAX_SNILS_ATTEMPTS, snils,
                        )
                        await asyncio.sleep(1)
                        continue
                    raise GisUploadError(
                        f"IncorrectSnilsException after {_MAX_SNILS_ATTEMPTS} attempts"
                    )

                raise GisUploadError(f"HTTP {resp.status}: {title}")

        # Unreachable: loop either returns, continues, or raises.
        raise GisUploadError("unknown upload failure")

    async def submit_voting(
        self, voting: Voting, apartments: list[Apartment],
    ) -> UploadResult:
        if not voting.voting_guid:
            raise GisUploadError("Voting has no voting_guid — link it to a GIS voting first")

        info = await self.get_voting_info(voting.voting_guid)
        if not info:
            raise GisUploadError("get_voting_info returned empty response")
        questions = info.get("madeDecisionList") or []
        if not questions:
            raise GisUploadError("Voting has no questions (madeDecisionList empty)")

        submitted = skipped = 0
        failed: list[tuple[str, str]] = []
        for apt in apartments:
            # Skipping NOT_VOTED is an autodom-specific affordance: source has
            # no such sentinel (it always submits via self.decisions default).
            if apt.vote == Vote.NOT_VOTED:
                skipped += 1
                continue
            try:
                await self._submit_one(voting.voting_guid, apt, questions)
                submitted += 1
            except GisUploadError as exc:
                failed.append((apt.number, str(exc)))
                logger.warning("Submit failed apt #{}: {}", apt.number, exc)

        return UploadResult(submitted=submitted, skipped=skipped, failed=failed)
