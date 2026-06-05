import asyncio
from asyncio import Semaphore
from typing import Any, Literal, Self

from aiohttp import ClientResponse, ClientSession, ClientTimeout, CookieJar
from loguru import logger

from core.gis_jkh.exceptions import GisUnavailableError

HttpMethod = Literal["GET", "POST"]


class GisClient:
    """Low-level HTTP client for ГИС ЖКХ (dom.gosuslugi.ru).

    - Optional cookies for authenticated endpoints (my.dom.gosuslugi.ru).
    - Retry with backoff on transient errors.
    - Concurrency capped via semaphore.
    - Raises GisUnavailableError on 404 / 5xx so the caller can decide how to react.
    """

    BASE_URL = "https://dom.gosuslugi.ru"

    def __init__(
        self,
        *,
        cookies: str | dict | None = None,
        max_concurrent: int = 10,
        timeout_seconds: int = 30,
    ) -> None:
        self._cookies = cookies
        self._semaphore = Semaphore(max_concurrent)
        self._timeout = ClientTimeout(total=timeout_seconds)
        self._session: ClientSession | None = None

    async def __aenter__(self) -> Self:
        await self.start()
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        await self.close()

    async def start(self) -> None:
        if self._session is not None:
            return

        jar = CookieJar()
        self._session = ClientSession(cookie_jar=jar, timeout=self._timeout)

        if isinstance(self._cookies, dict):
            self._session.cookie_jar.update_cookies(self._cookies)
        elif isinstance(self._cookies, str):
            for item in self._cookies.split("; "):
                if "=" in item:
                    k, v = item.strip().split("=", 1)
                    self._session.cookie_jar.update_cookies({k: v})

    async def close(self) -> None:
        if self._session is not None:
            await self._session.close()
            self._session = None

    @property
    def session(self) -> ClientSession:
        if self._session is None:
            raise RuntimeError("GisClient is not started — use 'async with' or call start()")
        return self._session

    async def fetch_json(
        self,
        method: HttpMethod,
        url: str,
        *,
        max_retries: int = 5,
        **kwargs: Any,
    ) -> Any | None:
        response = await self.fetch(method, url, max_retries=max_retries, **kwargs)
        if response is None:
            return None
        try:
            return await response.json()
        except Exception as exc:
            logger.warning(f"JSON decode failed | {method} {url} | {exc}")
            return None

    async def fetch(
        self,
        method: HttpMethod,
        url: str,
        *,
        max_retries: int = 5,
        **kwargs: Any,
    ) -> ClientResponse | None:
        """Perform an HTTP request with retries. Returns the response or None if all attempts failed."""
        for attempt in range(1, max_retries + 1):
            try:
                async with self._semaphore:
                    async with self.session.request(method, url, **kwargs) as response:
                        status = response.status

                        # Preload body so it stays accessible after context exit
                        if response.headers.get("content-type", "").startswith("application/json"):
                            await response.json()
                        else:
                            await response.text()

                        if status == 200:
                            return response

                        if status == 429:
                            logger.warning(f"Rate limited | {method} {url} | sleeping 10s")
                            await asyncio.sleep(10)
                            continue

                        if status == 404 or status // 100 == 5:
                            raise GisUnavailableError(
                                f"ГИС ЖКХ returned {status} | {method} {url}"
                            )

                        logger.warning(f"Unexpected status | {method} {url} [{status}]")

            except GisUnavailableError:
                raise
            except Exception as exc:
                logger.error(f"Request failed (attempt {attempt}/{max_retries}) | {method} {url} | {exc}")
                await asyncio.sleep(2)

        logger.error(f"All {max_retries} attempts exhausted | {method} {url}")
        return None
