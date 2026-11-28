"""Polite async HTTP session with cookie warming, backoff retries, and PDF verification."""

import asyncio
import logging
import random
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any, Self

import httpx

logger = logging.getLogger(__name__)

DEFAULT_BROWSER_HEADERS: dict[str, str] = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Cache-Control": "no-cache",
    "Pragma": "no-cache",
}

RETRYABLE_STATUS_CODES = frozenset({401, 403, 429, 500, 502, 503, 504})


class ExchangeScraperError(RuntimeError):
    """Raised when an exchange request fails after retries or returns an invalid payload."""


class InvalidPdfError(ExchangeScraperError):
    """Raised when a downloaded attachment does not have a valid `%PDF-` signature."""


class ExchangeHttpSession:
    """Manages browser headers, cookie warming, rate-limit backoff, and PDF downloads."""

    def __init__(
        self,
        *,
        warmup_url: str,
        default_referer: str,
        extra_headers: dict[str, str] | None = None,
        timeout: float = 25.0,
        max_retries: int = 3,
        base_backoff: float = 1.5,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep_func: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.warmup_url = warmup_url
        self.default_referer = default_referer
        self.max_retries = max_retries
        self.base_backoff = base_backoff
        self._sleep = sleep_func
        self._cookies_warmed = False

        headers = {**DEFAULT_BROWSER_HEADERS, **(extra_headers or {})}
        self._client = httpx.AsyncClient(
            http2=transport is None,
            follow_redirects=True,
            timeout=timeout,
            headers=headers,
            transport=transport,
        )

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        """Close the underlying `httpx.AsyncClient`."""
        await self._client.aclose()

    def _compute_backoff(self, attempt: int, retry_after: str | None = None) -> float:
        if retry_after:
            try:
                parsed = float(retry_after)
                if parsed > 0:
                    return min(parsed, 60.0)
            except ValueError:
                pass
        jitter = random.uniform(0.05, 0.35)
        return self.base_backoff * (2**attempt) + jitter

    async def warm_cookies(self, *, force: bool = False) -> None:
        """Visit the exchange landing page to establish anti-bot session cookies."""
        if self._cookies_warmed and not force:
            return

        response = await self._client.get(
            self.warmup_url,
            headers={"Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"},
        )
        if response.status_code >= 400:
            logger.warning(
                "Cookie warm-up returned HTTP %s for %s",
                response.status_code,
                self.warmup_url,
            )
        self._cookies_warmed = True

    async def get_json(
        self,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        referer: str | None = None,
    ) -> Any:
        """GET JSON politely, re-warming cookies on 401/403 and retrying 429/5xx."""
        await self.warm_cookies()
        req_headers = {"Referer": referer or self.default_referer}

        last_error: Exception | None = None
        for attempt in range(self.max_retries + 1):
            try:
                response = await self._client.get(url, params=params, headers=req_headers)
            except httpx.TransportError as exc:
                last_error = exc
                if attempt >= self.max_retries:
                    break
                delay = self._compute_backoff(attempt)
                logger.warning("Transport error on %s (%s); retrying in %.2fs", url, exc, delay)
                await self._sleep(delay)
                continue

            if response.status_code == 200:
                try:
                    return response.json()
                except ValueError as exc:
                    raise ExchangeScraperError(f"Non-JSON response from {url}") from exc

            if response.status_code in RETRYABLE_STATUS_CODES and attempt < self.max_retries:
                delay = self._compute_backoff(attempt, response.headers.get("Retry-After"))
                logger.warning(
                    "HTTP %s from %s (attempt %d/%d); backing off %.2fs",
                    response.status_code,
                    url,
                    attempt + 1,
                    self.max_retries,
                    delay,
                )
                await self._sleep(delay)
                if response.status_code in (401, 403):
                    await self.warm_cookies(force=True)
                continue

            raise ExchangeScraperError(f"HTTP {response.status_code} from {url}")

        raise ExchangeScraperError(f"Request failed after retries for {url}: {last_error}")

    async def _download_single_pdf(self, url: str, dest_path: Path, referer: str) -> Path:
        await self.warm_cookies()
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        part_path = dest_path.with_suffix(".pdf.part")
        headers = {
            "Accept": "application/pdf,*/*;q=0.8",
            "Referer": referer,
        }

        for attempt in range(self.max_retries + 1):
            try:
                async with self._client.stream("GET", url, headers=headers) as response:
                    if response.status_code == 200:
                        header_checked = False
                        head_buffer = bytearray()
                        with part_path.open("wb") as out_file:
                            async for chunk in response.aiter_bytes(chunk_size=65536):
                                if not header_checked:
                                    head_buffer.extend(chunk[:32])
                                    if len(head_buffer) >= 5:
                                        header_checked = True
                                        if b"%PDF-" not in head_buffer:
                                            raise InvalidPdfError(
                                                f"Attachment from {url} lacks %PDF- header"
                                            )
                                out_file.write(chunk)
                        if not header_checked or b"%PDF-" not in head_buffer:
                            raise InvalidPdfError(f"Empty or invalid PDF stream from {url}")
                        part_path.replace(dest_path)
                        return dest_path

                    is_retryable = (
                        response.status_code in RETRYABLE_STATUS_CODES
                        and attempt < self.max_retries
                    )
                    if is_retryable:
                        delay = self._compute_backoff(attempt, response.headers.get("Retry-After"))
                        await self._sleep(delay)
                        if response.status_code in (401, 403):
                            await self.warm_cookies(force=True)
                        continue

                    raise ExchangeScraperError(
                        f"PDF download HTTP {response.status_code} for {url}"
                    )
            except (httpx.TransportError, InvalidPdfError) as exc:
                part_path.unlink(missing_ok=True)
                if isinstance(exc, InvalidPdfError):
                    raise
                if attempt >= self.max_retries:
                    raise ExchangeScraperError(f"PDF transport error for {url}: {exc}") from exc
                await self._sleep(self._compute_backoff(attempt))
            except Exception:
                part_path.unlink(missing_ok=True)
                raise

        raise ExchangeScraperError(f"Exhausted PDF download retries for {url}")

    async def download_pdf(
        self,
        url: str,
        dest_path: Path,
        *,
        referer: str | None = None,
        fallback_url: str | None = None,
    ) -> Path:
        """Download a concall PDF atomically, falling back to `fallback_url` if primary fails."""
        effective_referer = referer or self.default_referer
        try:
            return await self._download_single_pdf(url, dest_path, effective_referer)
        except ExchangeScraperError:
            if not fallback_url or fallback_url == url:
                raise
            logger.info("Primary PDF URL failed (%s); trying fallback %s", url, fallback_url)
            return await self._download_single_pdf(fallback_url, dest_path, effective_referer)
