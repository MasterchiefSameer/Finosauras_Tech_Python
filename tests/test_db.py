"""Unit tests for Phase 0 configuration and async SQLite storage."""

from pathlib import Path

import aiosqlite
import pytest
from pydantic import ValidationError

from src.config import DEFAULT_WATCHLIST, Settings, get_settings
from src.storage.db import (
    FilingStatus,
    find_duplicate_filing,
    get_filing,
    get_summary,
    init_db,
    insert_filing,
    list_filings,
    save_summary,
    update_filing_status,
)


def test_settings_defaults_and_directories(tmp_path: Path) -> None:
    """Settings validate politeness interval, create runtime dirs, and expose watchlist."""
    assert len(DEFAULT_WATCHLIST) >= 5
    sectors = {target.sector for target in DEFAULT_WATCHLIST}
    assert len(sectors) >= 5

    custom_data = tmp_path / "runtime_data"
    settings = Settings(
        data_dir=custom_data,
        raw_transcripts_dir=custom_data / "raw_transcripts",
        samples_dir=custom_data / "samples",
        db_path=custom_data / "db" / "pipeline.db",
        poll_interval_seconds=20,
    )
    settings.ensure_directories()

    assert custom_data.is_dir()
    assert (custom_data / "raw_transcripts").is_dir()
    assert (custom_data / "samples").is_dir()
    assert (custom_data / "db").is_dir()

    with pytest.raises(ValidationError):
        Settings(poll_interval_seconds=5)

    get_settings.cache_clear()
    cached = get_settings()
    assert cached is get_settings()


async def test_init_db_is_idempotent_and_inserts_deduplicate(tmp_path: Path) -> None:
    """`init_db` runs safely multiple times and `insert_filing` ignores duplicate IDs."""
    db_path = tmp_path / "nested" / "pipeline.db"
    await init_db(db_path)
    await init_db(db_path)

    inserted = await insert_filing(
        db_path,
        filing_id="tcs-2026-q3",
        company_name="Tata Consultancy Services Ltd",
        nse_symbol="TCS",
        bse_scrip="532540",
        quarter="Q3 FY27",
        call_date="2026-10-12",
        source="NSE",
        source_url="https://nsearchives.nseindia.com/corporate/tcs_concall.pdf",
    )
    assert inserted is True

    duplicate_insert = await insert_filing(
        db_path,
        filing_id="tcs-2026-q3",
        company_name="Tata Consultancy Services Ltd",
        call_date="2026-10-12",
        source="BSE",
        source_url="https://www.bseindia.com/xml-data/corpfiling/tcs.pdf",
    )
    assert duplicate_insert is False

    assert await find_duplicate_filing(db_path, call_date="2026-10-12") is None

    by_nse = await find_duplicate_filing(
        db_path,
        call_date="2026-10-12",
        nse_symbol="TCS",
    )
    assert by_nse is not None
    assert by_nse["id"] == "tcs-2026-q3"

    by_bse = await find_duplicate_filing(
        db_path,
        call_date="2026-10-12",
        bse_scrip="532540",
    )
    assert by_bse is not None
    assert by_bse["id"] == "tcs-2026-q3"

    assert (
        await find_duplicate_filing(
            db_path,
            call_date="2026-10-12",
            nse_symbol="INFY",
        )
        is None
    )


async def test_filing_lifecycle_and_summaries(tmp_path: Path) -> None:
    """Filings progress cleanly through lifecycle states and persist linked summaries."""
    db_path = tmp_path / "pipeline.db"
    await init_db(db_path)

    assert await get_filing(db_path, "missing-id") is None
    assert await get_summary(db_path, "missing-id") is None

    await insert_filing(
        db_path,
        filing_id="hdfc-2026-q2",
        company_name="HDFC Bank Ltd",
        nse_symbol="HDFCBANK",
        bse_scrip="500180",
        call_date="2026-07-20",
        source="NSE",
        source_url="https://example.com/hdfc.pdf",
        discovered_at="2026-07-20T10:00:00+00:00",
    )
    await insert_filing(
        db_path,
        filing_id="sun-2026-q2",
        company_name="Sun Pharmaceutical Industries Ltd",
        nse_symbol="SUNPHARMA",
        bse_scrip="524715",
        call_date="2026-08-01",
        source="BSE",
        source_url="https://example.com/sun.pdf",
        discovered_at="2026-08-01T10:00:00+00:00",
    )

    updated = await update_filing_status(
        db_path,
        "hdfc-2026-q2",
        FilingStatus.EXTRACTED,
        pdf_path="data/raw_transcripts/hdfc-2026-q2.pdf",
        quarter="Q1 FY27",
    )
    assert updated is True

    in_progress = await get_filing(db_path, "hdfc-2026-q2")
    assert in_progress is not None
    assert in_progress["status"] == "EXTRACTED"
    assert in_progress["pdf_path"] == "data/raw_transcripts/hdfc-2026-q2.pdf"
    assert in_progress["quarter"] == "Q1 FY27"
    assert in_progress["processed_at"] is None

    await save_summary(
        db_path,
        filing_id="hdfc-2026-q2",
        summary_json='{"company": "HDFC Bank Ltd", "tldr": "Grounded summary"}',
        summary_markdown="# HDFC Bank Q1 FY27 Summary",
        model_used="gemini-2.5-flash",
        input_tokens=18500,
        output_tokens=950,
    )
    await update_filing_status(db_path, "hdfc-2026-q2", FilingStatus.COMPLETED)

    completed = await get_filing(db_path, "hdfc-2026-q2")
    assert completed is not None
    assert completed["status"] == "COMPLETED"
    assert completed["processed_at"] is not None

    summary = await get_summary(db_path, "hdfc-2026-q2")
    assert summary is not None
    assert summary["model_used"] == "gemini-2.5-flash"
    assert summary["input_tokens"] == 18500

    # Failure isolation check: malformed PDF marks FAILED without affecting other filings
    await update_filing_status(
        db_path,
        "sun-2026-q2",
        FilingStatus.FAILED,
        error_message="Password-protected PDF",
    )
    failed = await get_filing(db_path, "sun-2026-q2")
    assert failed is not None
    assert failed["status"] == "FAILED"
    assert failed["error_message"] == "Password-protected PDF"
    assert failed["processed_at"] is not None

    all_rows = await list_filings(db_path)
    assert [row["id"] for row in all_rows] == ["sun-2026-q2", "hdfc-2026-q2"]

    completed_only = await list_filings(db_path, status=FilingStatus.COMPLETED)
    assert [row["id"] for row in completed_only] == ["hdfc-2026-q2"]

    by_scrip = await list_filings(db_path, symbol="524715")
    assert [row["id"] for row in by_scrip] == ["sun-2026-q2"]

    # Foreign key constraint check: summary for nonexistent filing must fail
    with pytest.raises(aiosqlite.IntegrityError):
        await save_summary(
            db_path,
            filing_id="nonexistent",
            summary_json="{}",
            summary_markdown="# Missing",
            model_used="gemini-2.5-flash",
        )
