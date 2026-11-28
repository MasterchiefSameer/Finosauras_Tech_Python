# 00 — Project Setup, Environment & SQLite Storage

- **Status:** `done`
- **Phase:** Phase 0
- **Skills / Plugins Loaded:** `github/awesome-copilot@pytest-coverage`

## Goal
Bootstrap the complete Finosauras Concall Pipeline repository layout, initialize Git and a Python 3.12 virtual environment (`venv`), install pinned/well-justified dependencies (`requirements.txt`), configure typed `.env` settings (`src/config.py` + `.env.example`), and implement the async SQLite persistence layer (`src/storage/db.py`) for the `filings` and `summaries` tables—verified with `ruff` and 100%-covered `pytest` tests.

## Scope & Defaults
- **In scope:**
  - Initialize Git repository (`git init`) and `.gitignore` protecting `.env`, `venv/`, `data/*.db*`, `data/raw_transcripts/*.pdf`, and coverage/cache artifacts.
  - Create full module directory structure (`src/watcher`, `src/storage`, `src/extractor`, `src/summarizer`, `src/server`, `src/static`, `data/raw_transcripts`, `data/samples`, `tests`).
  - Write `requirements.txt`, `pyproject.toml` (`pytest` + `ruff` settings), and `.env.example`.
  - Implement `src/config.py` using `pydantic-settings` for environment variables, filesystem paths, server settings, LLM keys (`GEMINI_API_KEY` primary, optional `GROQ_API_KEY` / `OPENAI_API_KEY` via OpenAI-compatible client), and the default watchlist of 8 listed Indian companies across 5 sectors (`TCS`, `INFY`, `HDFCBANK`, `ICICIBANK`, `TATAMOTORS`, `MARUTI`, `SUNPHARMA`, `RELIANCE`).
  - Implement `src/storage/db.py` (`aiosqlite` with WAL mode and foreign keys) matching the `design.doc` schema (`filings` and `summaries` tables) plus async CRUD helpers for lifecycle tracking (`DISCOVERED` -> `EXTRACTED` -> `SUMMARIZING` -> `COMPLETED` / `FAILED`).
  - Create `venv` with Python 3.12, install dependencies, and write `tests/test_db.py` verifying schema initialization, status transitions, duplicate handling, summary joins, and config loading.
- **Out of scope (for later phases):**
  - NSE/BSE HTTP polling & deduplication logic (Phase 1).
  - PDF parsing & OCR extraction (Phase 2).
  - LLM prompt engineering & Pydantic summary schemas (Phase 3).
  - FastAPI routes, WebSocket broadcaster, UI, and `run.py` entrypoint (Phases 4–5).
- **Defaults chosen:**
  - **Runtime:** Python 3.12.10 (`venv` in project root).
  - **Primary LLM SDK:** `google-genai` (`gemini-2.5-flash` default model) with `openai` SDK included for optional OpenAI or Groq (`https://api.groq.com/openai/v1`) fallback.
  - **SQLite concurrency:** `PRAGMA journal_mode=WAL;` and `PRAGMA foreign_keys=ON;` enabled on connection so background Watcher writes never block FastAPI reads.

## Files to Create or Change
- `.gitignore` — Excludes `.env`, `venv/`, `__pycache__/`, `.pytest_cache/`, `.ruff_cache/`, `.coverage`, `cov_annotate/`, `data/*.db*`, and downloaded PDFs in `data/raw_transcripts/`.
- `.env.example` — Documented template of environment variables (`LLM_PROVIDER`, `GEMINI_API_KEY`, `GEMINI_MODEL`, `GROQ_API_KEY`, `OPENAI_API_KEY`, `POLL_INTERVAL_SECONDS`, `HOST`, `PORT`, `DB_PATH`, `TESSERACT_CMD`).
- `requirements.txt` — Justified dependencies grouped by pipeline stage (`fastapi`, `uvicorn[standard]`, `httpx[http2]`, `aiosqlite`, `PyMuPDF`, `pdfplumber`, `pytesseract`, `Pillow`, `pydantic`, `pydantic-settings`, `python-dotenv`, `google-genai`, `openai`, `pytest`, `pytest-asyncio`, `pytest-cov`, `ruff`).
- `pyproject.toml` — Configures `pytest` (`asyncio_mode = "auto"`, `pythonpath = ["."]`) and `ruff` (`target-version = "py312"`, `line-length = 100`).
- `src/__init__.py`, `src/watcher/__init__.py`, `src/storage/__init__.py`, `src/extractor/__init__.py`, `src/summarizer/__init__.py`, `src/server/__init__.py` — Package markers.
- `src/static/.gitkeep`, `data/raw_transcripts/.gitkeep`, `data/samples/.gitkeep` — Tracked empty asset/data folders.
- `src/config.py` — `CompanyTarget` dataclass/model, `DEFAULT_WATCHLIST` (8 diverse Indian companies with NSE symbol & BSE scrip code), `Settings` (`BaseSettings`), and `get_settings()`.
- `src/storage/db.py` — `FilingStatus` enum (`DISCOVERED`, `EXTRACTED`, `SUMMARIZING`, `COMPLETED`, `FAILED`), `init_db()`, `insert_filing()`, `get_filing()`, `list_filings()`, `find_duplicate_filing()`, `update_filing_status()`, `save_summary()`, and `get_summary()`.
- `tests/__init__.py`, `tests/test_db.py` — Async unit tests covering `src/config.py` and `src/storage/db.py` end-to-end using temporary SQLite databases (`tmp_path`).

## Step-by-Step Implementation
1. **Step 1 (Git & Scaffolding):** Run `git init`, create `.gitignore`, `.env.example`, `pyproject.toml`, `requirements.txt`, and scaffold all `src/`, `data/`, and `tests/` directories.
2. **Step 2 (Virtualenv & Dependencies):** Create `venv` using Python 3.12 (`python.exe -m venv venv`) and install `requirements.txt` into `venv`.
3. **Step 3 (Configuration Module):** Implement `src/config.py` with typed settings, directory auto-creation helper, and the 8-company multi-sector watchlist.
4. **Step 4 (Async SQLite Layer):** Implement `src/storage/db.py` with `filings` and `summaries` DDL, indexes, WAL pragma setup, and async CRUD functions.
5. **Step 5 (Test Suite & Coverage):** Implement `tests/test_db.py` testing idempotent initialization, insert/duplicate detection, full status lifecycle (`DISCOVERED` -> `COMPLETED` and `FAILED`), summary storage/retrieval, and config defaults; verify 100% coverage and clean `ruff` checks.

## Edge Cases & Guardrails
- **Idempotent Startup:** `init_db()` uses `CREATE TABLE IF NOT EXISTS` and `CREATE INDEX IF NOT EXISTS` so restarting `python run.py` never drops existing filings or summaries.
- **Duplicate Inserts:** `insert_filing()` uses `INSERT OR IGNORE` and returns `bool` (`True` if newly inserted, `False` if `id` already exists) so re-polling the same announcement is safe.
- **Failure Isolation:** `update_filing_status(..., status=FilingStatus.FAILED, error_message=...)` persists clean failure diagnostics in SQLite without raising unhandled exceptions that could halt subsequent filings.
- **Zero Secrets:** Only `.env.example` with blank key placeholders is created; `.env` is strictly gitignored.

## Verification
Commands and concrete checks that must pass before setting `Status: done`:
1. `.\venv\Scripts\python.exe -m pytest tests/ -v --cov=src --cov-report=term-missing` — All tests pass with 100% coverage on `src/config.py` and `src/storage/db.py`.
2. `.\venv\Scripts\python.exe -m ruff check . && .\venv\Scripts\python.exe -m ruff format --check .` — Zero lint or formatting issues.
3. `git status` — Shows clean untracked/staged source structure with `venv/` and any `.db` files properly ignored.

## Result
- **Outcome:** Phase 0 completed end-to-end on Python 3.12.10 with Git initialized, `venv` populated, typed settings in `src/config.py`, and WAL-mode async SQLite storage in `src/storage/db.py`.
- **Files touched:** `.gitignore`, `.env.example`, `requirements.txt`, `pyproject.toml`, `src/__init__.py`, `src/config.py`, `src/storage/__init__.py`, `src/storage/db.py`, `src/watcher/__init__.py`, `src/extractor/__init__.py`, `src/summarizer/__init__.py`, `src/server/__init__.py`, `src/static/.gitkeep`, `data/raw_transcripts/.gitkeep`, `data/samples/.gitkeep`, `tests/__init__.py`, `tests/test_db.py`, `AGENT.md`.
- **Verification summary:** `pytest` passed (`3/3` tests in `2.86s`) with `100%` line coverage across `src/config.py` (38/38) and `src/storage/db.py` (79/79); `ruff check .` and `ruff format --check .` passed with 0 issues; `git status --short` confirmed `venv/` and coverage/cache artifacts are ignored.
