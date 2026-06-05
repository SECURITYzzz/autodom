"""Excel registry parser — 1:1 port of PRIME_Project/excel_parser.py::parse_apartment_row.

Field names, types and branching logic match the original verbatim, including
known quirks (see comments inline). Downstream code is expected to consume
the raw string fields and convert at persistence time.
"""
from dataclasses import dataclass, field
from io import BytesIO
from pathlib import Path

import pandas as pd
from loguru import logger

from core.utils import roman_to_int


@dataclass
class ParsedApartment:
    """Mirrors the dict layout from ExcelParser.parse_apartment_row 1:1.

    Intentionally keeps `area` and `share` as strings (as the source does) —
    the uploader's payload normalises them downstream (e.g. replace ',' with '.').
    """
    excel_row: int
    num: str = ""
    second_name: str = ""
    name: str = ""
    patronymic: str = ""
    full_name: str = ""
    type: str = ""  # "индивидуальная" | "совместная" | "долевая"
    area: str = ""
    share: str = "1"
    share_area: str = ""
    percentage: str = ""
    registration_number: str = ""
    registration_date: str = ""
    duplicate_key: str = ""


@dataclass
class RegistryParseResult:
    apartments: list[ParsedApartment] = field(default_factory=list)
    duplicates: list[str] = field(default_factory=list)  # duplicate_key values
    failed_rows: list[int] = field(default_factory=list)

    @property
    def total_area(self) -> float:
        """Sum of (area × share) — avoids double-counting co-owners.
        Best-effort: any row whose area/share won't parse contributes 0."""
        total = 0.0
        for apt in self.apartments:
            try:
                area = float(apt.area.replace(",", ".")) if apt.area else 0.0
            except ValueError:
                area = 0.0
            try:
                share = float(apt.share.replace(",", ".")) if apt.share else 1.0
            except ValueError:
                share = 1.0
            total += area * share
        return total


def _parse_apartment_row(row, row_number: int) -> ParsedApartment | None:
    """Ported verbatim from ExcelParser.parse_apartment_row (PRIME_Project).

    Returns None on any exception (matches original try/except behaviour).
    """
    try:
        data: dict[str, str | int] = {"excel_row": row_number}

        # Column A (index 0) — apartment number
        num = str(row.iloc[0]) if len(row) > 0 else ""
        if num:
            num = num.strip()
            if not num.isdigit():
                try:
                    num = str(roman_to_int(num))
                except Exception:
                    pass
            data["num"] = num
        else:
            data["num"] = ""

        # Column B (index 1) — full name
        full_name = str(row.iloc[1]) if len(row) > 1 else ""
        if full_name and full_name != "nan":
            full_name = full_name.replace(";", " ")
            name_parts = full_name.strip().split()
            if len(name_parts) > 3:
                data["second_name"] = name_parts[0]
                data["name"] = name_parts[1]
                data["patronymic"] = name_parts[2]
                data["type"] = "совместная"
            elif len(name_parts) == 3:
                data["second_name"] = name_parts[0]
                data["name"] = name_parts[1]
                data["patronymic"] = name_parts[2]
                data["type"] = "индивидуальная"
            elif len(name_parts) == 2:
                data["second_name"] = name_parts[0]
                data["name"] = name_parts[1]
                data["patronymic"] = ""
                data["type"] = "индивидуальная"
            else:
                data["second_name"] = ""
                data["name"] = ""
                data["patronymic"] = ""
        else:
            data["second_name"] = ""
            data["name"] = ""
            data["patronymic"] = ""

        # Column C (index 2) — area
        area = str(row.iloc[2]) if len(row) > 2 else ""
        if area and area != "nan":
            area = area.replace(",", ".").strip()
            data["area"] = area
        else:
            data["area"] = ""

        # Column D (index 3) — registration "№... от DD.MM.YYYY"
        registration_info = str(row.iloc[3]) if len(row) > 3 else ""
        if registration_info and registration_info != "nan":
            registration_info = registration_info.strip()
            if " от " in registration_info:
                reg_parts = registration_info.split(" от ")
                data["registration_number"] = reg_parts[0].strip()
                data["registration_date"] = reg_parts[1].strip()
            else:
                data["registration_number"] = registration_info
                data["registration_date"] = ""
        else:
            data["registration_number"] = ""
            data["registration_date"] = ""

        # Column E (index 4) — share (kept as string to match source)
        share = str(row.iloc[4]) if len(row) > 4 else ""
        data["share"] = share if share and share != "nan" else "1"

        # Column F (index 5) — share area
        share_area = str(row.iloc[5]) if len(row) > 5 else ""
        data["share_area"] = share_area if share_area and share_area != "nan" else ""

        # Column G (index 6) — percentage
        percentage = str(row.iloc[6]) if len(row) > 6 else ""
        data["percentage"] = percentage if percentage and percentage != "nan" else ""

        # Ownership-type override: int(share) != 1 → долевая.
        # Note: the original throws on fractional strings like "1/2" here and
        # drops the row via the outer except — behaviour preserved verbatim.
        if int(data["share"]) != 1:
            data["type"] = "долевая"

        data["full_name"] = (
            f"{data.get('second_name', '')} {data.get('name', '')} "
            f"{data.get('patronymic', '')}"
        ).strip()

        data["duplicate_key"] = (
            f"{data['num']}_{data['full_name']}_{data['registration_number']}"
        )

        return ParsedApartment(
            excel_row=row_number,
            num=str(data.get("num", "")),
            second_name=str(data.get("second_name", "")),
            name=str(data.get("name", "")),
            patronymic=str(data.get("patronymic", "")),
            full_name=str(data.get("full_name", "")),
            type=str(data.get("type", "")),
            area=str(data.get("area", "")),
            share=str(data.get("share", "1")),
            share_area=str(data.get("share_area", "")),
            percentage=str(data.get("percentage", "")),
            registration_number=str(data.get("registration_number", "")),
            registration_date=str(data.get("registration_date", "")),
            duplicate_key=str(data.get("duplicate_key", "")),
        )

    except Exception as e:
        logger.error("Ошибка парсинга строки {}: {}", row_number, e)
        return None


def parse_registry(source: str | Path | bytes) -> RegistryParseResult:
    """Parse an Excel registry into ParsedApartment records. Dedup by duplicate_key."""
    if isinstance(source, bytes):
        df = pd.read_excel(BytesIO(source))
    else:
        df = pd.read_excel(source)

    logger.info("Начинаем парсинг Excel: {} строк", len(df))

    result = RegistryParseResult()
    seen: set[str] = set()

    for idx, row in df.iterrows():
        # +2: Excel rows are 1-based and the header sits on row 1.
        row_number = int(idx) + 2
        apartment = _parse_apartment_row(row, row_number)
        if apartment is None:
            result.failed_rows.append(row_number)
            continue

        if apartment.duplicate_key in seen:
            result.duplicates.append(apartment.duplicate_key)
            continue
        seen.add(apartment.duplicate_key)
        result.apartments.append(apartment)

    logger.info(
        "Парсинг Excel завершён: {} уникальных, {} дубликатов, {} ошибок",
        len(result.apartments), len(result.duplicates), len(result.failed_rows),
    )
    return result
