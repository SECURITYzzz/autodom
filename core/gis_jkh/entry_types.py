"""Dynamic resolver for license entry type codes → human-readable names.

ГИС ЖКХ keeps the mapping in a hashed JS chunk that changes on every deploy.
We locate the active chunk by walking the runtime script, then parse the list of
entry types out of it with a regex. The result is cached per client session.
"""
import re
from urllib.parse import urljoin

from loguru import logger

from core.gis_jkh.client import GisClient

BASE_URL = "https://dom.gosuslugi.ru/"

_RUNTIME_SRC_RE = re.compile(r'src="(\./js/runtime~main\.[a-f0-9]+\.js)"')
_CHUNK_HASH_RE = re.compile(r'[-a-z0-9_]+rls-public[-a-z0-9_]+":"([a-f0-9]+)"')
_ENTRY_LIST_RE = re.compile(r"getAllEntryTypes\(\)\s*{\s*return\s*\[([\s\S]*?)\]\s*;", re.DOTALL)
_ENTRY_PAIR_RE = re.compile(r"code:.*?\.(\w+),.*?name:\s*['\"]([^'\"]+)['\"]", re.DOTALL)


async def fetch_entry_type_mapping(client: GisClient) -> dict[str, str]:
    """Returns {CODE: human_name} for license entry types. Empty dict on failure."""
    try:
        async with client.session.get(BASE_URL) as resp:
            if resp.status != 200:
                return {}
            index_html = await resp.text()

        runtime_match = _RUNTIME_SRC_RE.search(index_html)
        if not runtime_match:
            logger.error("entry_types | runtime~main script not found on index page")
            return {}

        runtime_url = urljoin(BASE_URL, runtime_match.group(1))
        async with client.session.get(runtime_url) as resp:
            runtime_js = await resp.text()

        chunk_hash_match = _CHUNK_HASH_RE.search(runtime_js)
        if not chunk_hash_match:
            logger.error("entry_types | rls-public chunk hash not found in runtime")
            return {}

        chunk_url = (
            f"{BASE_URL}chunks/"
            f"hybrid_modules_rls-public_dist_js_services_index_js-"
            f"hybrid_modules_rls-public_dist_js_shared_-1c605e."
            f"{chunk_hash_match.group(1)}.js"
        )
        async with client.session.get(chunk_url) as resp:
            chunk_js = await resp.text()

        return _parse_entry_types(chunk_js)

    except Exception as exc:
        logger.error(f"entry_types | dynamic mapping failed | {exc}")
        return {}


def _parse_entry_types(js: str) -> dict[str, str]:
    block_match = _ENTRY_LIST_RE.search(js)
    if not block_match:
        return {}

    mapping: dict[str, str] = {}
    # Matches OpenJKHParser.parse_entry_types_from_js — upper-case the code key,
    # no further mangling. Do NOT strip underscores: source doesn't.
    for code, name in _ENTRY_PAIR_RE.findall(block_match.group(1)):
        mapping[code.upper()] = name
    return mapping
