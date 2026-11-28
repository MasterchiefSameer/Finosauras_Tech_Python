# 05 — Phase 5: Institutional Real-Time UI, `--demo` Playback, Sample Outputs & `README.md`

- **Status:** `done`
- **Phase:** Phase 5
- **Skills / Plugins Loaded:** `anthropics/skills@frontend-design`, `fastapi/fastapi@fastapi`, `github/awesome-copilot@pytest-coverage`

## Goal
Complete the Finosauras Concall Pipeline for turn-key evaluation: build a zero-build, institutional-grade real-time web dashboard (`src/static/`), bundle real concall PDFs and verified multi-sector sample outputs (`data/samples/` & `data/sample_outputs/`), implement `run.py` supporting both unattended live exchange mode (`python run.py`) and offline streaming demo playback (`python run.py --demo`), and write a comprehensive `README.md` covering setup, architecture, trade-offs, limitations, and future roadmap.

## Design System (`frontend-design` Two-Pass Plan)
- **Aesthetic Direction ("Dalal Street Institutional Research Desk"):** Built for Indian equity analysts scanning Regulation 30 concall filings. Rejects AI clichés (no warm-cream/terracotta palette, no neon-on-black terminal tropes, no bloated rounded SaaS cards or drop-shadow washes, no ALL-CAPS eyebrow spam).
- **Color Tokens (5 Hex Values):**
  - `Canvas` `#F7F8FA` (cool mineral paper) & `Surface` `#FFFFFF`
  - `Rule` `#E2E6EE` (crisp 1px ledger hairlines)
  - `Ink` `#0F172A` & `Muted Ink` `#475569`
  - `Bourse Navy` `#1E3A8A` (active filing selection, view tabs, primary CTA)
  - `Signal Ink`: Emerald `#047857` (`COMPLETED` / live WS), Amber `#B45309` (`DISCOVERED` / `EXTRACTED` / `SUMMARIZING`), Crimson `#B91C1C` (`FAILED`)
- **Typography:**
  - `Newsreader` (optical serif) for company report headlines and `TL;DR` executive lead (`< 75ch` measure, `1.65` line-height).
  - `Plus Jakarta Sans` for UI navigation, commentary, and Q&A + `JetBrains Mono` (`tabular-nums`) strictly for financial metric columns, tickers, dates, token telemetry, and Raw JSON.
- **Layout & Signature Element ("Grounded Evidence Ledger"):**
  - Top `52px` masthead with brand title, live WebSocket connection pill, search/status filters, and `Replay demo stream` button (visible in `--demo` mode).
  - Left `350px` scrollable live filing feed rail + Right split-pane research brief with `Structured brief` | `Markdown` | `Raw JSON` tabs, `Copy JSON` action, and expandable/inline **verbatim `evidence_quote` citations** beneath every reported metric and guidance item.

## Scope & Defaults
- **In scope:**
  - Bundle 3 real concall PDFs (`TCS`, `HDFCBANK`, `SUNPHARMA`) + `manifest.json` in `data/samples/` for `--demo` mode, plus **5 verified `.json` + `.md` sample outputs across all 5 sectors** (`TCS` IT, `HDFCBANK` Banking, `TATAMOTORS` Auto, `SUNPHARMA` Pharma, `RELIANCE` Energy) in `data/sample_outputs/` exported from our real `data/pipeline.db` runs.
  - Implement `src/demo.py` (`DemoPipelineRunner` + `DemoSeededBackend`) so `python run.py --demo` works **100% offline without requiring an API key** (running real Stage 2 PyMuPDF extraction + grounded summary verification + SQLite status transitions + staggered `/ws/feed` WebSocket broadcasts into `data/demo_pipeline.db`), while also supporting `--demo --live-llm` if live LLM re-generation is desired.
  - Extend `src/server/schemas.py` (`HealthResponse.demo_mode: bool = False`) and `src/server/app.py` (`POST /api/demo/replay` active only in `--demo` mode so evaluators can trigger a fresh live WebSocket stream directly from the browser UI).
  - Build `src/static/index.html`, `src/static/styles.css`, and `src/static/app.js` (auto-reconnecting `/ws/feed` client, live status badge updates, Structured Brief / Formatted Markdown / Raw JSON tabs, Copy JSON button, search & status filters, and clear `FAILED` filing diagnostics).
  - Implement `run.py` CLI (`python run.py` and `python run.py --demo`, `--host`, `--port`, `--live-llm`).
  - Write comprehensive `README.md` + `.md/05-phase5-and-run-commands.md` + `tests/test_demo_and_ui.py`.
- **Defaults chosen:**
  - **Isolated demo DB:** `--demo` uses `data/demo_pipeline.db` so running demo mode never overwrites or wipes live filings collected in `data/pipeline.db`.
  - **Zero-build UI:** Pure HTML5 + custom CSS tokens + Vanilla ES6 JS served directly by FastAPI (`app.frontend("/", directory=...)`) with zero `npm install` required.

## Files to Create or Change
- `data/samples/` — 3 bundled concall PDFs (`tcs_q2_fy27.pdf`, `hdfcbank_q2_fy27.pdf`, `sunpharma_q2_fy27.pdf`) + `manifest.json`.
- `data/sample_outputs/` — 5 `.json` + 5 `.md` verified concall summaries across IT, Banking, Automotive, Pharma, and Energy (`TCS`, `HDFCBANK`, `TATAMOTORS`, `SUNPHARMA`, `RELIANCE`).
- `src/demo.py` — `DemoSeededBackend`, `seed_and_replay_demo()`, and demo manifest loader.
- `src/server/schemas.py` & `src/server/app.py` — Add `demo_mode: bool = False` to `HealthResponse` and optional `POST /api/demo/replay` route when `demo_mode=True`.
- `src/static/index.html`, `src/static/styles.css`, `src/static/app.js` — Institutional real-time concall research dashboard.
- `run.py` — Single-command launcher (`python run.py` and `python run.py --demo`).
- `README.md` — Complete submission documentation (architecture, setup, `--demo` vs live mode, API/WS spec, anti-hallucination & long-context design, scraper politeness & deduplication, limitations, and future improvements).
- `.md/05-phase5-and-run-commands.md` — Quick command reference for Phase 5 & full stack.
- `tests/test_demo_and_ui.py` — End-to-end tests verifying static UI serving, `--demo` replay streaming over `/ws/feed`, `POST /api/demo/replay`, `run.py` CLI argument parsing, and schema validation of all bundled `data/sample_outputs/*.json`.

## Step-by-Step Implementation
1. **Step 1 (Bundle Sample PDFs & Multi-Sector Outputs):** Export the 5 real verified summaries from `data/pipeline.db` into `data/sample_outputs/` and copy 3 compact real concall PDFs + `manifest.json` into `data/samples/`.
2. **Step 2 (Demo Runner, Server Hook & `run.py`):** Implement `src/demo.py`, add `demo_mode` + `/api/demo/replay` to `src/server/`, and implement `run.py`.
3. **Step 3 (Institutional Real-Time Dashboard UI):** Build `src/static/index.html`, `src/static/styles.css`, and `src/static/app.js` following the `frontend-design` token system.
4. **Step 4 (`README.md`, Tests & Live Browser Verification):** Write `README.md`, `.md/05-phase5-and-run-commands.md`, and `tests/test_demo_and_ui.py`; run `pytest --cov=src`, `ruff`, launch `python run.py --demo`, and visually verify live WebSocket streaming in the browser.

## Edge Cases & Guardrails
- **Offline Grading Without `.env`:** `python run.py --demo` succeeds even if `.env` does not exist or `GEMINI_API_KEY` is blank by replaying verified grounded summaries paired with live Stage 2 PyMuPDF extraction and real `/ws/feed` WebSocket events.
- **XSS-Safe Markdown & DOM Rendering:** All dynamic strings in `app.js` escape HTML entities before rendering Markdown tables/headings/lists or inserting DOM text (`textContent`), preventing script injection from external filing headlines.
- **WebSocket Reconnect Resilience:** If the server restarts while the browser tab stays open, `app.js` displays `Reconnecting…`, backs off exponentially (`1s -> 2s -> 4s -> 10s`), and refreshes `/api/filings` upon reconnect so zero summaries are missed.

## Verification
Commands and concrete checks that must pass before setting `Status: done`:
1. `.\venv\Scripts\python.exe -m pytest tests/ -v --cov=src --cov-report=term-missing` — All Phase 0–5 tests pass (including Pydantic validation of every file in `data/sample_outputs/`).
2. `.\venv\Scripts\python.exe -m ruff check .; .\venv\Scripts\python.exe -m ruff format --check .` — Zero lint or formatting issues across the entire repo.
3. Start `.\venv\Scripts\python.exe run.py --demo` and verify `http://127.0.0.1:8000` in the live browser (`browser` subagent): confirm split-pane dashboard renders cleanly, `/ws/feed` connects, `Replay demo stream` streams live status updates + summaries, and `Structured brief` / `Markdown` / `Raw JSON` + `Copy JSON` all function with zero console errors.

## Result
- **Outcome:** Phase 5 (Institutional Real-Time UI, `--demo` Playback, Multi-Sector Sample Outputs & `README.md`) is complete, bringing the entire 4-stage Finosauras Concall Pipeline to 100% evaluation readiness.
- **Files touched:** `run.py`, `src/demo.py`, `src/server/schemas.py`, `src/server/app.py`, `src/static/index.html`, `src/static/styles.css`, `src/static/app.js`, `data/samples/` (`manifest.json` + 3 concall PDFs), `data/sample_outputs/` (5 `.json` + 5 `.md` verified outputs across IT, Banking, Auto, Pharma, Energy), `README.md`, `.md/05-phase5-and-run-commands.md`, `tests/test_demo_and_ui.py`, `AGENT.md`.
- **Verification summary:** `pytest` passed (`26/26` tests across Phases 0–5, `96%` statement coverage across `1,796` statements in `src/`); `ruff check .` and `ruff format --check .` passed across all 61 files; live browser verification on `http://127.0.0.1:8015` confirmed zero JS console errors, live `/ws/feed` connection, `Replay demo stream` real-time updates, verbatim transcript quote toggles, and `Structured brief` / `Markdown` / `Raw JSON` switching across `TCS`, `HDFCBANK`, and `SUNPHARMA`.
