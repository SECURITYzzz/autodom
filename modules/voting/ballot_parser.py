"""Ballot PDF parser — 1:1 port of PRIME_Project/PDFParser.py.

Text extraction via pdfplumber (see core.utils.extract_text_from_pdf).
Two formats supported, identical to the source:
  * _parse_old_format — glued-text PDF with no spaces
  * _parse_new_format — modern PDF with real spaces and line breaks

Field names (second_name / name / num / area / share / type / registration_*)
mirror the original dict so the uploader can pass them through unchanged.

`extract_filename_number` ports ExcelParser.get_pdf_files for the
scanned-ballots batch flow (see modules/voting/service.attach_ballots_batch).
"""
import os
import re
from dataclasses import dataclass
from pathlib import Path

from loguru import logger

from core.utils import extract_text_from_pdf, roman_to_int

_FILENAME_DIGITS_RE = re.compile(r"\d+")


@dataclass
class ParsedBallot:
    """Mirrors the dict produced by PDFParser.parse_apartment_info."""
    second_name: str = ""
    name: str = ""
    num: str = ""
    area: str = ""
    share: str = "1"
    type: str = ""  # "индивидуальная" | "долевая"
    registration_number: str = ""
    registration_date: str = ""


def _parse_old_format(text: str) -> dict | None:
    """Ported verbatim from PDFParser._parse_old_format."""
    try:
        text = text.replace("\n", "")
        text = text.replace("г.", "")
        text = text.replace("пом.", "")
        data: dict[str, str] = {}

        data["second_name"], data["name"] = text.split(
            "Ф.И.О собственника (ИЛИ) для юридических лиц наименование ЮЛ с ИНН и ОГРН"
        )[1].strip().split()[:2]
        data["name"] = "" if data["name"] == "СНИЛС" else data["name"]

        params1, params2, params3 = text.split(
            "Количествоголосов, кв.м(рассчитываетсякак «поле 3»умножить на«поле 5»)1 2 3 4 5 6"
        )[1].strip().split("от")[:3]
        num = params1.strip().split()[0]
        if not num.isdigit():
            num = str(roman_to_int(num))
        data["num"] = num
        if params2.startswith("ветом "):
            data["registration_number"] = ""
            data["registration_date"] = ""
            _, data["area"], data["share"] = params1.strip().split()[:3]
        else:
            data["registration_number"] = " ".join(params1.strip().split()[1:])
            try:
                data["registration_date"], data["area"], data["type"], data["share"] = (
                    params2.strip().split()[:4]
                )
                if data["type"].replace(",", "").replace(".", "").isdigit():
                    data["share"] = data["type"]
                    data["type"] = ""
            except ValueError:
                data["registration_date"], data["area"], data["type"], data["share"] = (
                    params3.strip().split()[:4]
                )
                if data["type"].replace(",", "").replace(".", "").isdigit():
                    data["share"] = data["type"]
                    data["type"] = ""
        share = float(data["share"].replace(",", "."))
        data["type"] = "индивидуальная" if share == 1 else "долевая"

        return data
    except Exception:
        return None


def _parse_new_format(text: str) -> dict | None:
    """Ported verbatim from PDFParser._parse_new_format."""
    try:
        lines = text.split("\n")
        data: dict[str, str] = {}

        # ФИО
        for i, line in enumerate(lines):
            if "Ф.И.О собственника" in line and i + 1 < len(lines):
                fio_line = lines[i + 1].strip().rstrip(",").strip()
                parts = fio_line.split()
                data["second_name"] = parts[0] if parts else ""
                data["name"] = parts[1] if len(parts) > 1 and parts[1] != "СНИЛС" else ""
                break

        if "second_name" not in data:
            return None

        # Данные таблицы: первая строка "1 2 3 4 5 6", берём следующую
        for i, line in enumerate(lines):
            if line.strip() == "1 2 3 4 5 6" and i + 1 < len(lines):
                data_line = lines[i + 1].strip()
                if not data_line or not data_line[0].isdigit():
                    continue

                if " от " in data_line:
                    before_ot, after_ot = data_line.split(" от ", 1)
                    before_parts = before_ot.strip().split()
                    num = before_parts[0]
                    if not num.isdigit():
                        num = str(roman_to_int(num))
                    data["num"] = num
                    data["registration_number"] = " ".join(before_parts[1:])

                    after_parts = after_ot.strip().split()
                    data["registration_date"] = after_parts[0] if after_parts else ""
                    data["area"] = after_parts[1] if len(after_parts) > 1 else ""

                    # Определить share: последнее числовое значение перед votes.
                    # Формат: date area [type_text] share votes.
                    # share — предпоследнее число.
                    numeric_indices: list[int] = []
                    for j, p in enumerate(after_parts):
                        if p.replace(",", "").replace(".", "").replace("-", "").isdigit():
                            numeric_indices.append(j)
                    if len(numeric_indices) >= 3:
                        share_idx = numeric_indices[-2]
                        data["share"] = after_parts[share_idx]
                    elif len(numeric_indices) >= 2:
                        data["share"] = after_parts[numeric_indices[-1]]
                    else:
                        data["share"] = "1"
                else:
                    # Нет "от" — нет номера регистрации
                    parts = data_line.split()
                    num = parts[0]
                    if not num.isdigit():
                        num = str(roman_to_int(num))
                    data["num"] = num
                    data["registration_number"] = ""
                    data["registration_date"] = ""
                    numeric_parts = [
                        p for p in parts[1:]
                        if p.replace(",", "").replace(".", "").replace("-", "").isdigit()
                    ]
                    data["area"] = numeric_parts[0] if numeric_parts else ""
                    data["share"] = numeric_parts[1] if len(numeric_parts) > 1 else "1"

                share = float(data["share"].replace(",", "."))
                data["type"] = "индивидуальная" if share == 1 else "долевая"
                return data

        return None
    except Exception:
        return None


def parse_apartment_info(text: str) -> dict | None:
    """Try old format first, then new — matches PDFParser.parse_apartment_info."""
    result = _parse_old_format(text)
    if result is None:
        result = _parse_new_format(text)
    return result


def _to_ballot(data: dict) -> ParsedBallot:
    return ParsedBallot(
        second_name=str(data.get("second_name", "")),
        name=str(data.get("name", "")),
        num=str(data.get("num", "")),
        area=str(data.get("area", "")),
        share=str(data.get("share", "1")),
        type=str(data.get("type", "")),
        registration_number=str(data.get("registration_number", "")),
        registration_date=str(data.get("registration_date", "")),
    )


async def parse_ballot(source: str | Path | bytes) -> ParsedBallot | None:
    """Parse a single ballot PDF via pdfplumber. Returns None if both formats fail."""
    text = await extract_text_from_pdf(source)
    if text is None:
        return None
    data = parse_apartment_info(text)
    if data is None:
        logger.warning("Не удалось распарсить бланк (оба формата)")
        return None
    return _to_ballot(data)


def extract_filename_number(filename: str) -> int | None:
    """Extract the numeric index from a ballot PDF filename.

    Port of ExcelParser.get_pdf_files (excel_parser.py:116-129). Looks for
    'за-<n>' first (lowercase, matching the source's case-sensitive `in`
    check — uppercase 'ЗА-<n>' falls through to the generic digit regex
    which finds the same number). Returns the number WITHOUT the source's
    `+ 1` offset — callers add it when looking up `excel_row`.
    """
    file_base = os.path.splitext(os.path.basename(filename))[0]
    if "за-" in file_base:
        number_part = file_base.split("за-")[-1]
    else:
        match = _FILENAME_DIGITS_RE.search(file_base)
        if not match:
            return None
        number_part = match.group()
    if not number_part.isdigit():
        return None
    return int(number_part)
