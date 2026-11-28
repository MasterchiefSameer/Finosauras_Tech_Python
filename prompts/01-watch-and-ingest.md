# 01 — Stage 1: Watch & Ingest (NSE/BSE Clients, Deduplicator & Downloader)

- **Status:** `done`
- **Phase:** Phase 1
- **Skills / Plugins Loaded:** `github/awesome-copilot@pytest-coverage`

## Goal
Implement the unattended Stage 1 exchange watcher and ingestion layer (`src/watcher/`) that polls both NSE and BSE corporate announcement feeds for our 8-company multi-sector watchlist, handles browser headers, cookie warming, and exponential backoff on HTTP `403`/`429`/`5xx`, filters strictly for earnings call **transcripts** (excluding schedule intimations and audio-only links), deduplicates cross-exchange filings so a transcript filed on both NSE and BSE is downloaded and persisted **exactly once**, and validates live fetching via a standalone CLI script (`scripts/test_watcher.py`) and 100%-covered mock-transport tests (`tests/test_watcher.py`).

## Scope & Defaults
- **In scope:**
  - Shared polite HTTP session helper (`src/watcher/http_session.py`) with Chrome desktop headers, homepage cookie warming, automatic cookie re-warming on `401`/`403`, exponential backoff with jitter on `403`/`429`/`5xx`/network timeouts, and `%PDF-`-verified atomic PDF downloads (including BSE `AttachLive` -> `AttachHis` fallback on `404`).
  - Shared filing model & concall keyword/quarter parser (`src/watcher/models.py`) normalizing NSE (`DD-MMM-YYYY HH:MM:SS`) and BSE (`YYYY-MM-DDTHH:MM:SS`) timestamps, extracting fiscal quarters (e.g., `"Q2 FY27"` or `"ended September 30, 2026"` -> `"Q2 FY27"`), and filtering strictly for concall transcripts while rejecting schedule intimations and audio/video recording notices.
  - NSE client (`src/watcher/nse_client.py`) querying `/api/corporate-announcements?index=equities&symbol=...&from_date=...&to_date=...` after warming cookies on `https://www.nseindia.com/companies-listing/corporate-filings-announcements`.
  - BSE client (`src/watcher/bse_client.py`) querying `https://api.bseindia.com/BseIndiaAPI/api/AnnSubCategoryGetData/w` (with valid `<= today`, `<= 365d` date bounds) after warming cookies on `https://www.bseindia.com/`.
  - Cross-exchange deduplicator (`src/watcher/deduplicator.py`) deduplicating both in-memory across a single NSE+BSE poll batch and against SQLite (`filings` table) using canonical `(nse_symbol, bse_scrip)` matching within a `±2 day` call-date tolerance (so midnight NSE/BSE filing skew still resolves to one record) and deterministic SHA-256 `filing_id`s.
  - Stage 1 ingestion coordinator (`src/watcher/ingester.py`) tying NSE + BSE discovery -> deduplication -> PDF download into `data/raw_transcripts/{filing_id}.pdf` -> SQLite `DISCOVERED` persistence.
  - Standalone live verification script (`scripts/test_watcher.py`) with `--lookback-days` and `--max-downloads` flags, plus deterministic offline test suite (`tests/test_watcher.py`) using `httpx.MockTransport`.
- **Out of scope (for later phases):**
  - PDF text extraction, header/footer pruning, speaker segmentation, and OCR (Phase 2).
  - LLM summarization and Pydantic summary output validation (Phase 3).
  - FastAPI background loop integration and WebSocket broadcast (Phase 4).
- **Defaults chosen:**
  - **Default lookback window:** `90` days on initial poll so an evaluator starting the app outside live earnings hours still discovers recent quarterly transcripts across our 8 watchlist companies (`TCS`, `INFY`, `HDFCBANK`, `ICICIBANK`, `TATAMOTORS`, `MARUTI`, `SUNPHARMA`, `RELIANCE`).
  - **Politeness:** `0.75s` inter-symbol pause within a poll cycle, `>= 15–30s` cycle interval (`Settings.poll_interval_seconds`), max `3` retries with exponential backoff (`1.5s * 2^attempt + jitter`).
  - **Cross-exchange date skew window:** `±2` calendar days for the same company (`nse_symbol` / `bse_scrip`) to catch late-night BSE vs next-morning NSE submissions.

## Files to Create or Change
- `src/watcher/models.py` — `DiscoveredFiling` model, `is_concall_transcript()`, `extract_quarter_label()`, and exchange date parsers.
- `src/watcher/http_session.py` — `ExchangeHttpSession` async context manager (headers, cookie warm-up, retry/backoff, atomic `%PDF-`-validated downloader with fallback URL support).
- `src/watcher/nse_client.py` — `NSEClient` (`fetch_company_filings`, `fetch_watchlist`).
- `src/watcher/bse_client.py` — `BSEClient` (`fetch_company_filings`, `fetch_watchlist`, `build_bse_pdf_urls`).
- `src/watcher/deduplicator.py` — `compute_filing_id()` and `FilingDeduplicator` (`filter_new_filings` across in-batch NSE+BSE results and SQLite `filings` history).
- `src/watcher/ingester.py` — `WatcherIngester.poll_once()` orchestrating NSE + BSE polling, deduplication, PDF download, and `insert_filing()`.
- `src/storage/db.py` — Update `find_duplicate_filing()` (or add `list_company_filings()`) to support the `±2 day` cross-exchange date window cleanly.
- `scripts/test_watcher.py` — Standalone CLI runner to test live NSE + BSE fetching, cross-exchange deduplication, and sample PDF downloads.
- `tests/test_watcher.py` — `httpx.MockTransport` unit/integration tests covering headers, cookie re-warming on `403`, backoff on `429`, transcript filtering, NSE+BSE deduplication, PDF `%PDF-` validation, and `AttachHis` fallback.

## Step-by-Step Implementation
1. **Step 1 (Models, Filtering & DB Window):** Implement `src/watcher/models.py` (transcript classifier, quarter extractor, date parsers) and extend `src/storage/db.py` `find_duplicate_filing()` with an optional `date_window_days: int = 2` parameter.
2. **Step 2 (Polite HTTP Session & Clients):** Implement `src/watcher/http_session.py`, `src/watcher/nse_client.py`, and `src/watcher/bse_client.py`.
3. **Step 3 (Deduplicator & Ingester):** Implement `src/watcher/deduplicator.py` and `src/watcher/ingester.py`.
4. **Step 4 (Standalone Script & Unit Tests):** Create `scripts/test_watcher.py` and `tests/test_watcher.py`; run `pytest --cov=src`, `ruff`, and execute `scripts/test_watcher.py` live against NSE & BSE to confirm real transcript discovery, cross-exchange deduplication, and PDF download.

## Edge Cases & Guardrails
- **Schedule / Audio Noise Rejection:** NSE groups schedules, audio links, and transcripts under `"Analysts/Institutional Investor Meet/Con. Call Updates"`. `is_concall_transcript()` requires explicit `"transcript"` presence and rejects `"schedule of"`, `"audio recording"`, and `"link of recording"` entries that lack `"transcript"`.
- **HTML Challenge Pages Masquerading as PDFs:** `download_pdf()` checks that the downloaded stream starts with `b"%PDF-"`; if an exchange returns a `200 OK` HTML block page, it raises `InvalidPdfError` and deletes the temp file instead of corrupting `data/raw_transcripts/`.
- **Single-Exchange Outage Resilience:** If NSE times out or blocks temporarily while BSE succeeds (or vice versa), `WatcherIngester.poll_once()` logs the error and continues processing the healthy exchange's filings without crashing the daemon.
- **BSE Date Bounds:** `BSEClient` clamps `to_date <= today` and `from_date >= to_date - 365 days` to avoid BSE's HTTP `400` date-range rejection.

## Verification
Commands and concrete checks that must pass before setting `Status: done`:
1. `.\venv\Scripts\python.exe -m pytest tests/ -v --cov=src --cov-report=term-missing` — All Phase 0 + Phase 1 tests pass with high/full coverage across `src/`.
2. `.\venv\Scripts\python.exe -m ruff check .; .\venv\Scripts\python.exe -m ruff format --check .` — Zero lint or formatting issues.
3. `.\venv\Scripts\python.exe scripts/test_watcher.py --lookback-days 90 --max-downloads 2` — Live smoke test discovers concall transcripts from NSE & BSE, deduplicates cross-exchange duplicates (e.g., TCS filed on both NSE and BSE), downloads valid `%PDF-` files into `data/raw_transcripts/`, and records `DISCOVERED` rows in SQLite.

## Result
- **Outcome:** Stage 1 (Watch & Ingest) is complete and verified against both mock transports and live NSE + BSE corporate announcement endpoints across all 8 target companies.
- **Files touched:** `src/storage/db.py`, `src/watcher/__init__.py`, `src/watcher/models.py`, `src/watcher/http_session.py`, `src/watcher/nse_client.py`, `src/watcher/bse_client.py`, `src/watcher/deduplicator.py`, `src/watcher/ingester.py`, `scripts/test_watcher.py`, `tests/test_watcher.py`, `AGENT.md`.
- **Verification summary:** `pytest` passed (`10/10` tests in `4.00s`, `99%` statement coverage across `src/`); `ruff check .` and `ruff format --check .` passed cleanly; live execution of `scripts/test_watcher.py --lookback-days 90 --max-downloads 3` returned `HTTP/2 200 OK` across all 8 watchlist equities on NSE and BSE, deduplicated cross-exchange filings, downloaded 3 real concall PDFs (`TCS` 706.5 KB, `HDFCBANK` 468.7 KB, `ICICIBANK` 626.5 KB) into `data/raw_transcripts/`, and recorded `DISCOVERED` rows in `data/pipeline.db`.
