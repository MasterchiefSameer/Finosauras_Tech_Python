"""BSE corporate announcements watcher client."""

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
    parse_bse_date,
)

logger = logging.getLogger(__name__)

BSE_WARMUP_URL = "https://www.bseindia.com/"
BSE_ANNOUNCEMENTS_URL = "https://api.bseindia.com/BseIndiaAPI/api/AnnSubCategoryGetData/w"
BSE_LIVE_PDF_BASE = "https://www.bseindia.com/xml-data/corpfiling/AttachLive"
BSE_HIST_PDF_BASE = "https://www.bseindia.com/xml-data/corpfiling/AttachHis"


def build_bse_pdf_urls(attachment_name: str) -> tuple[str, str]:
    """Return `(AttachLive URL, AttachHis fallback URL)` for a BSE PDF filename."""
    clean_name = attachment_name.strip().lstrip("/")
    return (
        f"{BSE_LIVE_PDF_BASE}/{clean_name}",
        f"{BSE_HIST_PDF_BASE}/{clean_name}",
    )


class BSEClient:
    """Fetches and filters concall transcript filings from BSE corporate announcements."""

    def __init__(
        self,
        *,
        session: ExchangeHttpSession | None = None,
        sleep_func: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._owns_session = session is None
        self.session = session or ExchangeHttpSession(
            warmup_url=BSE_WARMUP_URL,
            default_referer=BSE_WARMUP_URL,
            extra_headers={"Origin": "https://www.bseindia.com"},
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
        today: date | None = None,
    ) -> list[DiscoveredFiling]:
        """Query BSE announcements for a single company and filter concall transcripts."""
        max_date = today or date.today()
        effective_to = min(to_date, max_date)
        effective_from = max(from_date, effective_to - timedelta(days=364))
        if effective_from > effective_to:
            effective_from = effective_to

        params = {
            "pageno": 1,
            "strCat": "Company Update",
            "strPrevDate": effective_from.strftime("%Y%m%d"),
            "strScrip": target.bse_scrip,
            "strSearch": "P",
            "strToDate": effective_to.strftime("%Y%m%d"),
            "strType": "C",
            "subcategory": "Earnings Call Transcript",
        }
        payload = await self.session.get_json(BSE_ANNOUNCEMENTS_URL, params=params)
        if not isinstance(payload, dict):
            raise ExchangeScraperError(f"Expected dict from BSE for {target.bse_scrip}")

        rows = payload.get("Table") or []
        if not isinstance(rows, list):
            raise ExchangeScraperError(f"Invalid Table payload from BSE for {target.bse_scrip}")

        results: list[DiscoveredFiling] = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            attachment = str(row.get("ATTACHMENTNAME") or "").strip()
            if not attachment or not attachment.lower().endswith(".pdf"):
                continue

            newssub = str(row.get("NEWSSUB") or "").strip()
            headline = str(row.get("HEADLINE") or "").strip()
            category = str(row.get("SUBCATNAME") or row.get("CATEGORYNAME") or newssub).strip()
            combined_headline = f"{newssub} - {headline}".strip(" -")

            if not is_concall_transcript(category, combined_headline):
                continue

            raw_dt = str(row.get("NEWS_DT") or row.get("DT_TM") or "").strip()
            try:
                call_date = parse_bse_date(raw_dt)
            except ValueError:
                logger.warning("Skipping BSE filing with unparseable date %r", raw_dt)
                continue

            primary_url, hist_url = build_bse_pdf_urls(attachment)
            quarter = extract_quarter_label(combined_headline)
            results.append(
                DiscoveredFiling(
                    company_name=target.company_name,
                    nse_symbol=target.nse_symbol,
                    bse_scrip=target.bse_scrip,
                    quarter=quarter,
                    call_date=call_date,
                    source="BSE",
                    source_url=primary_url,
                    fallback_url=hist_url,
                    headline=headline or newssub,
                    exchange_ref_id=str(row.get("NEWSID") or ""),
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
        """Politely poll BSE announcements across all target companies."""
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
                    today=end_date,
                )
                discovered.extend(company_filings)
            except ExchangeScraperError as exc:
                logger.warning("BSE poll failed for %s: %s", target.bse_scrip, exc)

        return discovered

    async def download_transcript(self, filing: DiscoveredFiling, dest_path: Path) -> Path:
        """Download a BSE transcript PDF (falling back to `AttachHis` if needed)."""
        return await self.session.download_pdf(
            filing.source_url,
            dest_path,
            fallback_url=filing.fallback_url,
        )
