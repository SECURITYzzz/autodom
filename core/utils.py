"""Shared utilities ported from PRIME_Project/functions.py."""
import asyncio
import io
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pdfplumber
from loguru import logger

_ROMAN_NUMERALS = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100, "D": 500, "M": 1000}


def roman_to_int(roman: str) -> int:
    """Ported verbatim from PRIME_Project/functions.py:roman_to_int.

    Unknown characters map to 0 (not None), matching original behaviour.
    """
    total = 0
    prev_value = 0
    for char in reversed(roman.upper()):
        value = _ROMAN_NUMERALS.get(char, 0)
        if value < prev_value:
            total -= value
        else:
            total += value
        prev_value = value
    return total


def _extract_text_sync(filepath: str | Path) -> str | None:
    """Synchronous PDF-to-text via pdfplumber. 1:1 port of functions.py:_extract_text.

    Note: `page.extract_text()` is concatenated unconditionally — if pdfplumber
    returns None for a page, the resulting TypeError is caught by the outer
    except and the whole file yields None. Preserved verbatim.
    """
    text = ""
    try:
        with pdfplumber.open(str(filepath)) as pdf:
            for page in pdf.pages:
                text += page.extract_text() + "\n"
                for table in page.extract_tables():
                    for row in table:
                        text += " ".join(str(cell) for cell in row if cell) + "\n"
        return text.strip()
    except Exception as e:
        logger.error("pdfplumber error for {}: {}", filepath, e)
        return None


def _extract_text_sync_buf(buf: bytes) -> str | None:
    """In-memory variant of _extract_text (bytes buffer).

    Kept as a thin wrapper so API callers that receive multipart uploads can
    skip the round-trip to disk. Logic is identical to _extract_text_sync.
    """
    text = ""
    try:
        with pdfplumber.open(io.BytesIO(buf)) as pdf:
            for page in pdf.pages:
                text += page.extract_text() + "\n"
                for table in page.extract_tables():
                    for row in table:
                        text += " ".join(str(cell) for cell in row if cell) + "\n"
        return text.strip()
    except Exception as e:
        logger.error("pdfplumber error (buffer): {}", e)
        return None


async def extract_text_from_pdf(source: str | Path | bytes) -> str | None:
    """Async wrapper — runs pdfplumber in a thread to avoid blocking the event loop."""
    loop = asyncio.get_event_loop()
    with ThreadPoolExecutor(max_workers=4) as executor:
        if isinstance(source, bytes):
            return await loop.run_in_executor(
                executor, _extract_text_sync_buf, source,
            )
        return await loop.run_in_executor(executor, _extract_text_sync, source)
