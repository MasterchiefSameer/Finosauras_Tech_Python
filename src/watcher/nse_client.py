"""NSE corporate announcements watcher client."""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Sequence
from datetime import date, timedelta
from pathlib import Path
from typing import Self

from src.config import DEFAULT_WATCHLIST, CompanyTarget
from src.watcher.http_session import ExchangeHttpSession, ExchangeScraperError
from src.watcher.models import (
    DiscoveredFiling,
    extract_quarter_label,
    is_concall_transcript,
    parse_nse_date,
)

logger = logging.getLogger(__name__)

NSE_WARMUP_URL = "https://www.nseindia.com/companies-listing/corporate-filings-announcements"
NSE_ANNOUNCEMENTS_URL = "https://www.nseindia.com/api/corporate-announcements"


class NSEClient:
    """Fetches and filters concall transcript filings from NSE corporate announcements."""

    def __init__(
        self,
        *,
        session: ExchangeHttpSession | None = None,
        sleep_func: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._owns_session = session is None
        self.session = session or ExchangeHttpSession(
            warmup_url=NSE_WARMUP_URL,
            default_referer=NSE_WARMUP_URL,
            sleep_func=sleep_func,
        )
        self._sleep = sleep_func

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        """Close owned HTTP session."""
        if self._owns_session:
            await self.session.aclose()

    async def fetch_company_filings(
        self,
        target: CompanyTarget,
        *,
        from_date: date,
        to_date: date,
    ) -> list[DiscoveredFiling]:
        """Query NSE corporate announcements for a single company and filter transcripts."""
        params = {
            "index": "equities",
            "symbol": target.nse_symbol,
            "from_date": from_date.strftime("%d-%m-%Y"),
            "to_date": to_date.strftime("%d-%m-%Y"),
        }
        payload = await self.session.get_json(NSE_ANNOUNCEMENTS_URL, params=params)
        if not isinstance(payload, list):
            raise ExchangeScraperError(f"Expected list from NSE for {target.nse_symbol}")

        results: list[DiscoveredFiling] = []
        for row in payload:
            if not isinstance(row, dict):
                continue
            desc = str(row.get("desc") or "").strip()
            headline = str(row.get("attchmntText") or "").strip()
            pdf_url = str(row.get("attchmntFile") or "").strip()

            if not pdf_url or not pdf_url.lower().endswith(".pdf"):
                continue
            if not is_concall_transcript(desc, headline):
                continue

            raw_dt = str(row.get("an_dt") or row.get("exchdisstime") or "").strip()
            try:
                call_date = parse_nse_date(raw_dt)
            except ValueError:
                logger.warning("Skipping NSE filing with unparseable date %r", raw_dt)
                continue

            quarter = extract_quarter_label(f"{desc} {headline}")
            results.append(
                DiscoveredFiling(
                    company_name=target.company_name,
                    nse_symbol=target.nse_symbol,
                    bse_scrip=target.bse_scrip,
                    quarter=quarter,
                    call_date=call_date,
                    source="NSE",
                    source_url=pdf_url,
                    headline=headline or desc,
                    exchange_ref_id=str(row.get("seq_id") or ""),
                )
            )
        return results

    async def fetch_watchlist(
        self,
        watchlist: Sequence[CompanyTarget] = DEFAULT_WATCHLIST,
        *,
        lookback_days: int = 90,
        today: date | None = None,
        inter_request_delay: float = 0.75,
    ) -> list[DiscoveredFiling]:
        """Politely poll NSE announcements across all target companies."""
        end_date = today or date.today()
        start_date = end_date - timedelta(days=lookback_days)
        discovered: list[DiscoveredFiling] = []

        for idx, target in enumerate(watchlist):
            if idx > 0 and inter_request_delay > 0:
                await self._sleep(inter_request_delay)
            try:
                company_filings = await self.fetch_company_filings(
                    target,
                    from_date=start_date,
                    to_date=end_date,
                )
                discovered.extend(company_filings)
            except ExchangeScraperError as exc:
                logger.warning("NSE poll failed for %s: %s", target.nse_symbol, exc)

        return discovered

    async def download_transcript(self, filing: DiscoveredFiling, dest_path: Path) -> Path:
        """Download an NSE transcript PDF to `dest_path`."""
        return await self.session.download_pdf(
            filing.source_url,
            dest_path,
            fallback_url=filing.fallback_url,
        )
