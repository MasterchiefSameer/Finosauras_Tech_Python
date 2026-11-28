"""Standalone CLI smoke test for Phase 1 (NSE & BSE Watcher + Deduplicator + Downloader)."""

import argparse
import asyncio
import logging
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.config import DEFAULT_WATCHLIST, get_settings  # noqa: E402
from src.storage.db import list_filings  # noqa: E402
from src.watcher.ingester import WatcherIngester  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Test live NSE & BSE concall transcript discovery, deduplication, and download."
    )
    parser.add_argument(
        "--lookback-days",
        type=int,
        default=90,
        help="Days to look back across NSE and BSE announcements (default: 90).",
    )
    parser.add_argument(
        "--max-downloads",
        type=int,
        default=3,
        help="Maximum new PDFs to download in this test run (default: 3).",
    )
    return parser.parse_args()


async def run_smoke_test(lookback_days: int, max_downloads: int) -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
    )
    settings = get_settings()

    print(f"Polling NSE + BSE across {len(DEFAULT_WATCHLIST)} target companies...")
    async with WatcherIngester(settings, watchlist=DEFAULT_WATCHLIST) as ingester:
        ingested = await ingester.poll_once(
            lookback_days=lookback_days,
            max_downloads=max_downloads,
        )

    print(f"\nNewly ingested & downloaded filings in this run: {len(ingested)}")
    for item in ingested:
        size_kb = item.pdf_path.stat().st_size / 1024
        print(
            f"  - [{item.filing.source}] {item.filing.nse_symbol} ({item.filing.bse_scrip}) | "
            f"{item.filing.call_date} | {item.filing.quarter or 'N/A'} | "
            f"{size_kb:.1f} KB -> {item.pdf_path.name}"
        )

    stored = await list_filings(settings.db_path, limit=20)
    print(f"\nTotal filings tracked in SQLite ({settings.db_path.name}): {len(stored)}")
    for row in stored:
        print(
            f"  * {row['id']} | {row['source']} | {row['company_name']} | "
            f"{row['call_date']} | status={row['status']}"
        )


if __name__ == "__main__":
    cli_args = parse_args()
    asyncio.run(run_smoke_test(cli_args.lookback_days, cli_args.max_downloads))
