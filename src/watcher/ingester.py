"""Stage 1 orchestrator: polls NSE & BSE, deduplicates, downloads PDFs, and logs to SQLite."""

import asyncio
import logging
from collections.abc import Sequence
from datetime import date
from pathlib import Path
from typing import Self

from pydantic import BaseModel, ConfigDict

from src.config import DEFAULT_WATCHLIST, CompanyTarget, Settings
from src.storage.db import FilingStatus, init_db, insert_filing
from src.watcher.bse_client import BSEClient
from src.watcher.deduplicator import FilingDeduplicator, compute_filing_id
from src.watcher.http_session import ExchangeScraperError
from src.watcher.models import DiscoveredFiling
from src.watcher.nse_client import NSEClient

logger = logging.getLogger(__name__)


class IngestedFilingResult(BaseModel):
    """Summary of a newly discovered, downloaded, and persisted concall transcript."""

    model_config = ConfigDict(frozen=True)

    filing_id: str
    filing: DiscoveredFiling
    pdf_path: Path


class WatcherIngester:
    """Coordinates NSE + BSE polling, cross-exchange deduplication, and PDF storage."""

    def __init__(
        self,
        settings: Settings,
        *,
        watchlist: Sequence[CompanyTarget] = DEFAULT_WATCHLIST,
        nse_client: NSEClient | None = None,
        bse_client: BSEClient | None = None,
        inter_request_delay: float = 0.75,
    ) -> None:
        self.settings = settings
        self.watchlist = watchlist
        self.inter_request_delay = inter_request_delay
        self._owns_nse = nse_client is None
        self._owns_bse = bse_client is None
        self.nse_client = nse_client or NSEClient()
        self.bse_client = bse_client or BSEClient()
        self.deduplicator = FilingDeduplicator(settings.db_path)

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        """Close owned exchange clients."""
        if self._owns_nse:
            await self.nse_client.aclose()
        if self._owns_bse:
            await self.bse_client.aclose()

    async def poll_once(
        self,
        *,
        lookback_days: int = 90,
        today: date | None = None,
        max_downloads: int | None = None,
    ) -> list[IngestedFilingResult]:
        """Run one full NSE + BSE discovery, deduplication, and PDF download cycle."""
        self.settings.ensure_directories()
        await init_db(self.settings.db_path)

        nse_results, bse_results = await asyncio.gather(
            self.nse_client.fetch_watchlist(
                self.watchlist,
                lookback_days=lookback_days,
                today=today,
                inter_request_delay=self.inter_request_delay,
            ),
            self.bse_client.fetch_watchlist(
                self.watchlist,
                lookback_days=lookback_days,
                today=today,
                inter_request_delay=self.inter_request_delay,
            ),
        )

        combined = [*nse_results, *bse_results]
        unique_new = await self.deduplicator.filter_new_filings(combined)
        if max_downloads is not None:
            unique_new = unique_new[:max_downloads]

        ingested: list[IngestedFilingResult] = []
        for filing in unique_new:
            filing_id = compute_filing_id(
                filing.nse_symbol,
                filing.bse_scrip,
                filing.call_date,
            )
            dest_pdf = self.settings.raw_transcripts_dir / f"{filing_id}.pdf"

            try:
                if filing.source == "NSE":
                    await self.nse_client.download_transcript(filing, dest_pdf)
                else:
                    await self.bse_client.download_transcript(filing, dest_pdf)
            except ExchangeScraperError as exc:
                logger.warning(
                    "Failed to download PDF for %s (%s): %s",
                    filing.nse_symbol or filing.bse_scrip,
                    filing.source_url,
                    exc,
                )
                continue

            inserted = await insert_filing(
                self.settings.db_path,
                filing_id=filing_id,
                company_name=filing.company_name,
                nse_symbol=filing.nse_symbol,
                bse_scrip=filing.bse_scrip,
                quarter=filing.quarter,
                call_date=filing.call_date,
                source=filing.source,
                source_url=filing.source_url,
                pdf_path=str(dest_pdf),
                status=FilingStatus.DISCOVERED,
            )
            if inserted:
                ingested.append(
                    IngestedFilingResult(
                        filing_id=filing_id,
                        filing=filing,
                        pdf_path=dest_pdf,
                    )
                )

        return ingested
