"""Cross-exchange deduplication for NSE and BSE concall transcript filings."""

import hashlib
from collections.abc import Sequence
from datetime import date
from pathlib import Path

from src.storage.db import find_duplicate_filing
from src.watcher.models import DiscoveredFiling


def compute_filing_id(nse_symbol: str, bse_scrip: str, call_date: str) -> str:
    """Compute a deterministic, URL-safe canonical ID for a company concall filing."""
    company_key = (nse_symbol.strip().upper() or bse_scrip.strip()).lower()
    digest = hashlib.sha256(f"{company_key}:{call_date}".encode()).hexdigest()[:8]
    return f"{company_key}-{call_date}-{digest}"


def _same_company(left: DiscoveredFiling, right: DiscoveredFiling) -> bool:
    if left.nse_symbol and right.nse_symbol and left.nse_symbol == right.nse_symbol:
        return True
    return bool(left.bse_scrip and right.bse_scrip and left.bse_scrip == right.bse_scrip)


def _within_date_window(date_a: str, date_b: str, window_days: int) -> bool:
    delta = abs((date.fromisoformat(date_a) - date.fromisoformat(date_b)).days)
    return delta <= window_days


class FilingDeduplicator:
    """Ensures transcripts filed on both NSE and BSE are ingested and downloaded once."""

    def __init__(self, db_path: Path | str, *, date_window_days: int = 2) -> None:
        self.db_path = db_path
        self.date_window_days = date_window_days

    async def filter_new_filings(
        self,
        candidates: Sequence[DiscoveredFiling],
    ) -> list[DiscoveredFiling]:
        """Deduplicate `candidates` within the current batch and against SQLite history."""
        ordered = sorted(
            candidates,
            key=lambda item: (item.call_date, 0 if item.source == "NSE" else 1),
        )

        accepted: list[DiscoveredFiling] = []
        for candidate in ordered:
            in_batch_dup = any(
                _same_company(existing, candidate)
                and _within_date_window(
                    existing.call_date,
                    candidate.call_date,
                    self.date_window_days,
                )
                for existing in accepted
            )
            if in_batch_dup:
                continue

            db_dup = await find_duplicate_filing(
                self.db_path,
                call_date=candidate.call_date,
                nse_symbol=candidate.nse_symbol,
                bse_scrip=candidate.bse_scrip,
                date_window_days=self.date_window_days,
            )
            if db_dup is not None:
                continue

            accepted.append(candidate)

        return accepted
