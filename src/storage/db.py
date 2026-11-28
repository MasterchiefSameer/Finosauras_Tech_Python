"""Async SQLite storage layer for concall filings and AI summaries."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

import aiosqlite


class FilingStatus(StrEnum):
    """Lifecycle states for a discovered concall filing."""

    DISCOVERED = "DISCOVERED"
    EXTRACTED = "EXTRACTED"
    SUMMARIZING = "SUMMARIZING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS filings (
    id TEXT PRIMARY KEY,
    company_name TEXT NOT NULL,
    nse_symbol TEXT NOT NULL DEFAULT '',
    bse_scrip TEXT NOT NULL DEFAULT '',
    quarter TEXT NOT NULL DEFAULT '',
    call_date TEXT NOT NULL,
    source TEXT NOT NULL CHECK (source IN ('NSE', 'BSE', 'DEMO')),
    source_url TEXT NOT NULL,
    pdf_path TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL CHECK (
        status IN ('DISCOVERED', 'EXTRACTED', 'SUMMARIZING', 'COMPLETED', 'FAILED')
    ),
    error_message TEXT,
    discovered_at TIMESTAMP NOT NULL,
    processed_at TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_filings_dedup
    ON filings (call_date, nse_symbol, bse_scrip);

CREATE INDEX IF NOT EXISTS idx_filings_status
    ON filings (status, discovered_at DESC);

CREATE TABLE IF NOT EXISTS summaries (
    filing_id TEXT PRIMARY KEY REFERENCES filings(id) ON DELETE CASCADE,
    summary_json TEXT NOT NULL,
    summary_markdown TEXT NOT NULL,
    model_used TEXT NOT NULL,
    input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMP NOT NULL
);
"""


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(UTC).isoformat()


@asynccontextmanager
async def connect_db(db_path: Path | str) -> AsyncIterator[aiosqlite.Connection]:
    """Open an aiosqlite connection with WAL mode and foreign keys enabled."""
    conn = await aiosqlite.connect(str(db_path))
    conn.row_factory = aiosqlite.Row
    try:
        await conn.execute("PRAGMA journal_mode=WAL;")
        await conn.execute("PRAGMA foreign_keys=ON;")
        yield conn
    finally:
        await conn.close()


async def init_db(db_path: Path | str) -> None:
    """Initialize SQLite schema idempotently, creating parent directories if needed."""
    path_obj = Path(db_path)
    path_obj.parent.mkdir(parents=True, exist_ok=True)
    async with connect_db(path_obj) as conn:
        await conn.executescript(SCHEMA_SQL)
        await conn.commit()


async def insert_filing(
    db_path: Path | str,
    *,
    filing_id: str,
    company_name: str,
    call_date: str,
    source: str,
    source_url: str,
    nse_symbol: str = "",
    bse_scrip: str = "",
    quarter: str = "",
    pdf_path: str = "",
    status: FilingStatus = FilingStatus.DISCOVERED,
    discovered_at: str | None = None,
) -> bool:
    """Insert a newly discovered filing. Returns False if `filing_id` already exists."""
    timestamp = discovered_at or utc_now_iso()
    async with connect_db(db_path) as conn:
        cursor = await conn.execute(
            """
            INSERT OR IGNORE INTO filings (
                id, company_name, nse_symbol, bse_scrip, quarter,
                call_date, source, source_url, pdf_path, status, discovered_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                filing_id,
                company_name,
                nse_symbol,
                bse_scrip,
                quarter,
                call_date,
                source,
                source_url,
                pdf_path,
                str(status),
                timestamp,
            ),
        )
        await conn.commit()
        return cursor.rowcount == 1


async def find_duplicate_filing(
    db_path: Path | str,
    *,
    call_date: str,
    nse_symbol: str = "",
    bse_scrip: str = "",
    date_window_days: int = 2,
) -> dict[str, Any] | None:
    """Find an existing filing for the same company within `±date_window_days` across NSE/BSE."""
    if not nse_symbol and not bse_scrip:
        return None

    async with connect_db(db_path) as conn:
        cursor = await conn.execute(
            """
            SELECT * FROM filings
            WHERE ABS(julianday(call_date) - julianday(?)) <= ?
              AND (
                  (? != '' AND nse_symbol = ?)
                  OR (? != '' AND bse_scrip = ?)
              )
            ORDER BY ABS(julianday(call_date) - julianday(?)) ASC
            LIMIT 1
            """,
            (
                call_date,
                date_window_days,
                nse_symbol,
                nse_symbol,
                bse_scrip,
                bse_scrip,
                call_date,
            ),
        )
        row = await cursor.fetchone()
        return dict(row) if row is not None else None


async def update_filing_status(
    db_path: Path | str,
    filing_id: str,
    status: FilingStatus,
    *,
    pdf_path: str | None = None,
    quarter: str | None = None,
    error_message: str | None = None,
) -> bool:
    """Transition a filing's lifecycle status and stamp `processed_at` on completion/failure."""
    processed_at = (
        utc_now_iso() if status in (FilingStatus.COMPLETED, FilingStatus.FAILED) else None
    )
    async with connect_db(db_path) as conn:
        cursor = await conn.execute(
            """
            UPDATE filings
            SET status = ?,
                pdf_path = COALESCE(?, pdf_path),
                quarter = COALESCE(?, quarter),
                error_message = ?,
                processed_at = COALESCE(?, processed_at)
            WHERE id = ?
            """,
            (str(status), pdf_path, quarter, error_message, processed_at, filing_id),
        )
        await conn.commit()
        return cursor.rowcount == 1


async def get_filing(db_path: Path | str, filing_id: str) -> dict[str, Any] | None:
    """Fetch a single filing record by ID."""
    async with connect_db(db_path) as conn:
        cursor = await conn.execute("SELECT * FROM filings WHERE id = ?", (filing_id,))
        row = await cursor.fetchone()
        return dict(row) if row is not None else None


async def list_filings(
    db_path: Path | str,
    *,
    status: FilingStatus | None = None,
    symbol: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    """List filings ordered newest-first, optionally filtered by status or NSE/BSE identifier."""
    clauses: list[str] = []
    params: list[Any] = []

    if status is not None:
        clauses.append("status = ?")
        params.append(str(status))
    if symbol is not None:
        clauses.append("(nse_symbol = ? OR bse_scrip = ?)")
        params.extend([symbol, symbol])

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    params.append(limit)

    async with connect_db(db_path) as conn:
        cursor = await conn.execute(
            f"SELECT * FROM filings {where_sql} ORDER BY discovered_at DESC LIMIT ?",
            tuple(params),
        )
        rows = await cursor.fetchall()
        return [dict(row) for row in rows]


async def save_summary(
    db_path: Path | str,
    *,
    filing_id: str,
    summary_json: str,
    summary_markdown: str,
    model_used: str,
    input_tokens: int = 0,
    output_tokens: int = 0,
) -> None:
    """Persist or replace the structured JSON and Markdown summary for a filing."""
    async with connect_db(db_path) as conn:
        await conn.execute(
            """
            INSERT OR REPLACE INTO summaries (
                filing_id, summary_json, summary_markdown,
                model_used, input_tokens, output_tokens, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                filing_id,
                summary_json,
                summary_markdown,
                model_used,
                input_tokens,
                output_tokens,
                utc_now_iso(),
            ),
        )
        await conn.commit()


async def get_summary(db_path: Path | str, filing_id: str) -> dict[str, Any] | None:
    """Fetch a stored summary record by `filing_id`."""
    async with connect_db(db_path) as conn:
        cursor = await conn.execute(
            "SELECT * FROM summaries WHERE filing_id = ?",
            (filing_id,),
        )
        row = await cursor.fetchone()
        return dict(row) if row is not None else None
