# 04 — Phase 3 & Phase 4 Run & Verification Commands

Run all commands below from your project root (`f:\Web_D\Projects\Finosauras Tasks`) in Windows PowerShell using `.\venv\Scripts\python.exe`.

---

# Part 1: Phase 3 Commands (AI Summarizer, Pydantic Schemas & Grounding)

## 1. Run Live Stage 2 -> Stage 3 AI Summarization (`scripts/test_summarizer.py`)

### Summarize a Single Company (`TCS`, `ICICIBANK`, `INFY`, `MARUTI`, `RELIANCE`, `HDFCBANK`)
```powershell
.\venv\Scripts\python.exe scripts/test_summarizer.py --symbol ICICIBANK
```

### Summarize Up to 3 Companies in One Run
```powershell
.\venv\Scripts\python.exe scripts/test_summarizer.py --symbol "" --limit 3
```
- **What this does:** Runs PDF extraction (`Stage 2`) -> grounded Gemini Interactions API summarization (`Stage 3`) with automatic `gemini-4-hydrogen` -> `gemini-3.5-flash-lite` -> `gemini-3.1-flash-lite` failover -> numeric grounding check -> saves JSON + Markdown to SQLite (`COMPLETED`).

---

## 2. Inspect Saved Summaries & Statuses in SQLite (`data/pipeline.db`)

### View All Filings & Current Lifecycle Status
```powershell
.\venv\Scripts\python.exe -c "import sqlite3; conn = sqlite3.connect('data/pipeline.db'); [print(r) for r in conn.execute('SELECT id, nse_symbol, quarter, status FROM filings').fetchall()]"
```

### View Token Usage & Active Model Used for Each Summary
```powershell
.\venv\Scripts\python.exe -c "import sqlite3; conn = sqlite3.connect('data/pipeline.db'); [print(r) for r in conn.execute('SELECT filing_id, model_used, input_tokens, output_tokens, created_at FROM summaries').fetchall()]"
```

### Print the Latest Full Markdown Summary
```powershell
.\venv\Scripts\python.exe -c "import sqlite3; conn = sqlite3.connect('data/pipeline.db'); print(conn.execute('SELECT summary_markdown FROM summaries ORDER BY created_at DESC LIMIT 1').fetchone()[0])"
```

### Print the Latest Full Structured JSON Summary
```powershell
.\venv\Scripts\python.exe -c "import sqlite3; conn = sqlite3.connect('data/pipeline.db'); print(conn.execute('SELECT summary_json FROM summaries ORDER BY created_at DESC LIMIT 1').fetchone()[0])"
```

---

## 3. Run Phase 3 Offline Unit Tests (Uses Zero LLM API Quota)

```powershell
.\venv\Scripts\python.exe -m pytest tests/test_summarizer.py -v
```

---

# Part 2: Phase 4 Commands (FastAPI Server, REST APIs, `/ws/feed` & Background Daemon)

## 1. Quick Standalone Phase 4 Smoke Test (No Background Port Needed)

Runs `scripts/test_server.py` using FastAPI `TestClient` against your local `data/pipeline.db` to verify all REST routes and `/ws/feed` WebSocket frames in ~2 seconds:

```powershell
.\venv\Scripts\python.exe scripts/test_server.py
```
- **Expected output:**
  - `GET /api/health` -> `HTTP 200`
  - `GET /api/companies` -> `8 companies across watchlist`
  - `GET /api/filings` -> lists filings in `pipeline.db`
  - `GET /api/summaries/{id}` -> `HTTP 200` with grounded metrics & model info
  - `WS /ws/feed` -> receives `CONNECTED` handshake frame and `"ping"` -> `HEARTBEAT` response

---

## 2. Start the Live FastAPI Server + Unattended Background Pipeline

### Option A: Uvicorn (Recommended — runs HTTP + `/ws/feed` + background `PipelineCoordinator`)
Starts the live server on `http://127.0.0.1:8000` and launches `PipelineCoordinator` in the background (automatically polling NSE/BSE and processing pending `DISCOVERED` filings through Stage 2 -> Stage 3 -> `/ws/feed` broadcast):

Main code to run on terminal is below
```powershell
.\venv\Scripts\python.exe -m uvicorn src.server.app:app --host 127.0.0.1 --port 8000
```

### Option B: FastAPI CLI (Uses `[tool.fastapi]` entrypoint in `pyproject.toml`)
```powershell
# Development mode with auto-reload
.\venv\Scripts\python.exe -m fastapi dev

# Production mode
.\venv\Scripts\python.exe -m fastapi run --host 127.0.0.1 --port 8000
```

### Option C: API-Only Inspection Mode (Serves existing `pipeline.db` without background polling/LLM calls)
```powershell
.\venv\Scripts\python.exe -c "import uvicorn; from src.server import create_app; uvicorn.run(create_app(start_daemon=False), host='127.0.0.1', port=8000)"
```

- **Stop server anytime:** Press `Ctrl + C` (graceful `asyncio.Event` shutdown exits immediately).
- **Interactive Swagger API Docs:** `http://127.0.0.1:8000/docs`
- **ReDoc API Reference:** `http://127.0.0.1:8000/redoc`
- **Raw OpenAPI 3.1 Schema:** `http://127.0.0.1:8000/openapi.json`

---

## 3. Query Live REST Endpoints (Run in a 2nd PowerShell Terminal While Server Is Up)

### Check Server, Daemon & WebSocket Client Health
```powershell
Invoke-RestMethod http://127.0.0.1:8000/api/health | ConvertTo-Json
```

### List Monitored Watchlist Companies (8 Companies, 5 Sectors)
```powershell
Invoke-RestMethod http://127.0.0.1:8000/api/companies | ConvertTo-Json
```

### List All Filings (Optional Filters: `?status=COMPLETED`, `?symbol=TCS`, `?limit=10`)
```powershell
Invoke-RestMethod "http://127.0.0.1:8000/api/filings?limit=10" | ConvertTo-Json
Invoke-RestMethod "http://127.0.0.1:8000/api/filings?status=COMPLETED" | ConvertTo-Json
```

### Fetch Full Structured JSON + Markdown Summary for a Filing ID
*(Replace `tcs-2026-10-14-a74c1623` with any `COMPLETED` filing `id` from `/api/filings`)*
```powershell
Invoke-RestMethod "http://127.0.0.1:8000/api/summaries/tcs-2026-10-14-a74c1623" | ConvertTo-Json -Depth 6
```
*(Or via `/api/filings/{id}`, which works even before summarization completes:)*
```powershell
Invoke-RestMethod "http://127.0.0.1:8000/api/filings/tcs-2026-10-14-a74c1623" | ConvertTo-Json -Depth 6
```

---

## 4. Subscribe Live to the `/ws/feed` WebSocket Stream (2nd Terminal While Server Is Up)

Watch real-time `CONNECTED`, `FILING_STATUS`, `NEW_SUMMARY`, and `HEARTBEAT` JSON events arrive live in Windows PowerShell (copy-paste safe here-string):

```powershell
@'
import asyncio, websockets

async def listen():
    async with websockets.connect("ws://127.0.0.1:8000/ws/feed") as ws:
        print("Connected:", await ws.recv())
        await ws.send("ping")
        print("Heartbeat:", await ws.recv())
        while True:
            print("Live Event:", await ws.recv())

asyncio.run(listen())
'@ | .\venv\Scripts\python.exe -
```
*(Press `Ctrl + C` to disconnect the listener.)*

---

## 5. Trigger an End-to-End Live Broadcast While Watching `/ws/feed`

To watch `FILING_STATUS` -> `SUMMARIZING` -> `NEW_SUMMARY` stream live in Terminal 2 while the server (Option A) is running in Terminal 1:
1. Start the server (`Option A`) in **Terminal 1** — `PipelineCoordinator` automatically picks up the remaining `DISCOVERED` filings (`HDFCBANK`, `ICICIBANK`, `INFY`, `RELIANCE`) in `data/pipeline.db` and streams each summary over `/ws/feed` as soon as it finishes!
2. Run the WebSocket listener from Section 4 in **Terminal 2** to see every `FILING_STATUS` and `NEW_SUMMARY` frame arrive in real time.

---

## 6. Run Phase 4 Tests, Full Suite Coverage & Linter

### Only Phase 4 Server, Coordinator & WebSocket Tests
```powershell
.\venv\Scripts\python.exe -m pytest tests/test_server.py -v
```

### Full Project Test Suite (Phases 0–4) + Coverage Report + Ruff Check
```powershell
.\venv\Scripts\python.exe -m pytest tests/ -v --cov=src --cov-report=term-missing; .\venv\Scripts\python.exe -m ruff check .; .\venv\Scripts\python.exe -m ruff format --check .
```

---

### `.md/` Reference Shelf Index
- `01-ai-skills-and-plugins.md` — Skills & plugins mapped by phase
- `02-code-verification-and-health-checks.md` — General diagnostic & health check guide
- `03-phase2-extractor-commands.md` — Stage 2 PDF extraction, cleaned-text preview, speaker-turn inspection, and test commands
- `04-phase3-and-phase4-commands.md` — Stage 3 AI summarizer, Stage 4 FastAPI REST endpoints, `/ws/feed` WebSocket listener, and daemon commands
