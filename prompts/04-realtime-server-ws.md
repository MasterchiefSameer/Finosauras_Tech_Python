# 04 — Stage 4: Real-Time FastAPI Server, WebSocket Broadcaster & Pipeline Coordinator

- **Status:** `done`
- **Phase:** Phase 4
- **Skills / Plugins Loaded:** `fastapi/fastapi@fastapi`, `github/awesome-copilot@pytest-coverage`

## Goal
Implement Stage 4 (`src/server/`) exposing typed FastAPI REST endpoints (`/api/health`, `/api/companies`, `/api/filings`, `/api/filings/{filing_id}`, `/api/summaries/{filing_id}`), a fault-tolerant `/ws/feed` WebSocket broadcaster, and an unattended async `PipelineCoordinator` managed via FastAPI `lifespan` that continuously drives **Stage 1 (Watch & Ingest) -> Stage 2 (PDF Extract) -> Stage 3 (AI Summarize) -> WebSocket Broadcast (`FILING_STATUS` & `NEW_SUMMARY`)** without manual intervention.

## Scope & Defaults
- **In scope:**
  - Typed REST & WebSocket Pydantic v2 schemas (`src/server/schemas.py`) following `fastapi` skill conventions (no `...` ellipses, explicit return types, `Annotated` parameters/dependencies).
  - Fault-tolerant WebSocket manager (`src/server/websocket.py`: `WebSocketConnectionManager`) supporting concurrent client subscriptions on `/ws/feed`, initial `CONNECTED` handshake frame, `"ping"` -> `HEARTBEAT` keepalive, and automatic dead-socket pruning on disconnect/send errors.
  - Background task coordinator (`src/server/coordinator.py`: `PipelineCoordinator`) gluing `WatcherIngester.poll_once()` -> `extract_and_update_filing()` -> `summarize_and_save_filing()` -> `ws_manager.broadcast()`, resuming any pending `DISCOVERED` rows in SQLite on startup, isolating per-filing errors, and shutting down instantly via an `asyncio.Event` wakeup.
  - FastAPI application factory (`src/server/app.py`: `create_app` + default `app`) with async `lifespan`, router-level `/api` prefix, CORS middleware, `/ws/feed` endpoint, and automatic `app.frontend("/", directory=...)` static mounting when `src/static/index.html` is present.
  - Add `[tool.fastapi] entrypoint = "src.server.app:app"` to `pyproject.toml`.
  - Standalone live smoke script (`scripts/test_server.py`) + comprehensive test suite (`tests/test_server.py`) covering REST routes, WebSocket connect/disconnect/dead-socket resilience, and end-to-end Stage 1 -> 2 -> 3 -> `/ws/feed` broadcast.
- **Out of scope (for later phases):**
  - Dashboard HTML/Tailwind/JS frontend (`src/static/index.html`), `run.py --demo` offline replay entrypoint, bundled sample outputs, and final `README.md` (Phase 5).
- **Defaults chosen:**
  - **Dual summary route support:** Both `/api/filings/{filing_id}` (from `design.doc` / `AGENT.md`) and `/api/summaries/{filing_id}` (from `PHASE_PROMPTS.md`) are exposed with `FilingSummaryResponse` so both the UI and automated evaluators work seamlessly.
  - **Startup backlog drain:** Each `PipelineCoordinator.run_once()` polls exchanges (when `enable_live_polling=True`) and then processes up to `max_summaries_per_cycle` (default `3`) `DISCOVERED` filings in SQLite, preventing burst overload while ensuring zero dropped filings across restarts.
  - **Graceful shutdown:** Uses `asyncio.wait_for(stop_event.wait(), timeout=poll_interval)` rather than `asyncio.sleep()` so `Ctrl+C` / server shutdown exits immediately without waiting 30s.

## Files to Create or Change
- `pyproject.toml` — Add `[tool.fastapi] entrypoint = "src.server.app:app"`.
- `src/server/schemas.py` — `HealthResponse`, `CompanyInfoResponse`, `FilingRecordResponse`, `FilingSummaryResponse`, and `WebSocketEvent`.
- `src/server/websocket.py` — `WebSocketConnectionManager` (`connect`, `disconnect`, `broadcast`, `active_count`).
- `src/server/coordinator.py` — `PipelineCoordinator` (`run_once`, `process_filing`, `start`, `stop`, `is_running`).
- `src/server/app.py` — `create_app()`, `lifespan()`, `/api/*` REST endpoints, `/ws/feed` WebSocket route, and module-level `app`.
- `src/server/__init__.py` — Public Stage 4 exports.
- `scripts/test_server.py` — Standalone verification script testing live REST queries (against our summarized `TCS` record in `data/pipeline.db`) and `/ws/feed` WebSocket frames.
- `tests/test_server.py` — Unit & integration tests for all REST routes, `404` states, WebSocket multi-client broadcast + dead-socket cleanup, and full Stage 1 -> Stage 2 -> Stage 3 -> `/ws/feed` background loop execution.

## Step-by-Step Implementation
1. **Step 1 (Schemas & WebSocket Manager):** Implement `src/server/schemas.py` and `src/server/websocket.py`.
2. **Step 2 (Unattended Pipeline Coordinator):** Implement `src/server/coordinator.py` wiring Stage 1 -> Stage 2 -> Stage 3 -> SQLite updates -> WebSocket `FILING_STATUS` and `NEW_SUMMARY` broadcasts.
3. **Step 3 (FastAPI App & Routes):** Implement `src/server/app.py`, `src/server/__init__.py`, and `[tool.fastapi]` in `pyproject.toml`.
4. **Step 4 (Tests & Live Smoke Verification):** Implement `tests/test_server.py` and `scripts/test_server.py`; verify `pytest --cov=src`, `ruff`, and live REST + WebSocket behavior.

## Edge Cases & Guardrails
- **Dead WebSocket Clients:** If a browser tab closes abruptly without a clean close frame, `ws_manager.broadcast()` catches the exception per socket, removes the stale client, and delivers the event to all remaining healthy subscribers without crashing `PipelineCoordinator`.
- **Non-Blocking Extraction:** Stage 2 PDF parsing runs inside `asyncio.to_thread()` (via `extract_and_update_filing`), keeping the FastAPI event loop and `/ws/feed` responsive even while parsing 48-page PDFs.
- **Top-Level Daemon Resilience:** Unexpected exceptions inside a poll cycle are logged via `logger.exception` and isolated so the background polling loop stays alive for the next interval.

## Verification
Commands and concrete checks that must pass before setting `Status: done`:
1. `.\venv\Scripts\python.exe -m pytest tests/ -v --cov=src --cov-report=term-missing` — All Phase 0–4 tests pass with `>= 95%` coverage across `src/`.
2. `.\venv\Scripts\python.exe -m ruff check .; .\venv\Scripts\python.exe -m ruff format --check .` — Zero lint or formatting issues.
3. `.\venv\Scripts\python.exe scripts/test_server.py` — Confirms `/api/health`, `/api/companies`, `/api/filings`, `/api/summaries/{id}` (returning the real `TCS` summary from `pipeline.db`), and `/ws/feed` WebSocket streaming all succeed with HTTP `200` / clean WS frames.

## Commands to Run & Test

Run all commands from the project root (`f:\Web_D\Projects\Finosauras Tasks`) in Windows PowerShell:

~~~powershell
# 1. (Optional) Activate the virtual environment in your current terminal
.\venv\Scripts\Activate.ps1

# 2. Run the standalone Phase 4 REST + WebSocket smoke test against data/pipeline.db
.\venv\Scripts\python.exe scripts/test_server.py

# 3. Start the live FastAPI server + WebSocket broadcaster + unattended Watcher daemon
.\venv\Scripts\python.exe -m uvicorn src.server.app:app --host 127.0.0.1 --port 8000

# 4. In a second PowerShell terminal (while the server is running), query the REST APIs:
Invoke-RestMethod http://127.0.0.1:8000/api/health
Invoke-RestMethod http://127.0.0.1:8000/api/companies
Invoke-RestMethod http://127.0.0.1:8000/api/filings
Invoke-RestMethod http://127.0.0.1:8000/api/filings/tcs-2026-10-14-a74c1623
Invoke-RestMethod http://127.0.0.1:8000/api/summaries/tcs-2026-10-14-a74c1623

# Interactive Swagger / OpenAPI UI in browser:
# http://127.0.0.1:8000/docs
# Live WebSocket endpoint:
# ws://127.0.0.1:8000/ws/feed

# 5. Run the Phase 0–4 unit & integration test suite with coverage
.\venv\Scripts\python.exe -m pytest tests/ -v --cov=src --cov-report=term-missing

# 6. Run Ruff linter and formatting checks
.\venv\Scripts\python.exe -m ruff check .; .\venv\Scripts\python.exe -m ruff format --check .
~~~

## Result
- **Outcome:** Stage 4 (Real-Time FastAPI Server, WebSocket Broadcaster & Unattended Pipeline Coordinator) is complete and verified across unit/integration tests and live queries against `data/pipeline.db`.
- **Files touched:** `pyproject.toml`, `src/server/__init__.py`, `src/server/schemas.py`, `src/server/websocket.py`, `src/server/coordinator.py`, `src/server/app.py`, `scripts/test_server.py`, `tests/test_server.py`, `AGENT.md`.
- **Verification summary:** `pytest` passed (`23/23` tests in `31.13s`, `96%` statement coverage across `src/`, `100%` on `src/server/schemas.py` and `src/server/websocket.py`, `99%` on `src/server/app.py`); `ruff check .` and `ruff format --check .` passed across all 49 files; `scripts/test_server.py` verified `GET /api/health`, `GET /api/companies` (8 equities), `GET /api/filings` (6 filings), `GET /api/summaries/tcs-2026-10-14-a74c1623` (`HTTP 200`, 8 grounded metrics), and `/ws/feed` (`CONNECTED` + `HEARTBEAT` frames).
