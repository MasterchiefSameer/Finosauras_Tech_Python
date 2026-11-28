"""Standalone live CLI verification for Phase 3 (Stage 2 Extract -> Stage 3 AI Summary)."""

import argparse
import asyncio
import logging
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.config import get_settings  # noqa: E402
from src.extractor import TranscriptExtractor, extract_and_update_filing  # noqa: E402
from src.storage.db import init_db, list_filings  # noqa: E402
from src.summarizer import ConcallSummarizer, summarize_and_save_filing  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run Stage 2 + Stage 3 summarization on discovered concall filings in SQLite."
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=1,
        help="Maximum number of filings to summarize in this run (default: 1).",
    )
    parser.add_argument(
        "--symbol",
        type=str,
        default="TCS",
        help="Optional NSE symbol or BSE scrip filter (default: TCS).",
    )
    return parser.parse_args()


async def run_live_summary(limit: int, symbol: str) -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
    )
    get_settings.cache_clear()
    settings = get_settings()
    await init_db(settings.db_path)

    rows = await list_filings(settings.db_path, symbol=symbol or None, limit=20)
    if not rows:
        rows = await list_filings(settings.db_path, limit=20)
    if not rows:
        print("No filings found in SQLite. Run scripts/test_watcher.py first.")
        return

    extractor = TranscriptExtractor(tesseract_cmd=settings.tesseract_cmd)
    summarizer = ConcallSummarizer(settings)

    processed = 0
    for row in rows:
        if processed >= limit:
            break
        pdf_path = Path(row["pdf_path"])
        print(f"\n=== Extracting {row['company_name']} ({pdf_path.name}) ===")
        transcript = await extract_and_update_filing(
            settings.db_path,
            row["id"],
            pdf_path,
            extractor=extractor,
        )
        if transcript is None:
            print(f"  Skipped {row['id']} (extraction rejected/failed).")
            continue

        print(
            f"  Extracted {transcript.word_count:,} words across {transcript.page_count} pages "
            f"(quarter={transcript.detected_quarter or 'N/A'}). Summarizing with LLM..."
        )
        result = await summarize_and_save_filing(
            settings.db_path,
            filing_id=row["id"],
            transcript=transcript,
            company_name=row["company_name"],
            nse_symbol=row["nse_symbol"],
            bse_scrip=row["bse_scrip"],
            call_date=row["call_date"],
            quarter=row["quarter"],
            summarizer=summarizer,
        )
        if result is None:
            raise SystemExit(f"Summarization failed for {row['id']}")

        processed += 1
        print(
            f"\n[COMPLETED] {row['id']} | Model: {result.model_used} | "
            f"Tokens: in={result.input_tokens:,}, out={result.output_tokens:,} | "
            f"Chunks: {result.chunk_count} | Dropped ungrounded metrics: "
            f"{result.dropped_ungrounded_metrics}"
        )
        print(f"Metrics extracted: {len(result.summary.key_metrics)}")
        print(f"Guidance items:    {len(result.summary.guidance)}")
        print(f"Segment items:     {len(result.summary.segment_performance)}")
        print(f"Notable Q&A items: {len(result.summary.notable_qa)}")
        print("\n--- MARKDOWN SUMMARY PREVIEW ---")
        print(result.summary_markdown[:1800])


if __name__ == "__main__":
    args = parse_args()
    asyncio.run(run_live_summary(args.limit, args.symbol))
