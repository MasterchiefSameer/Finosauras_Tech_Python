# 02 — Code Verification & Health Check Guide

This guide lists every command needed to verify that your environment, installed packages, scrapers, database, LLM summarizer, and live server are running properly on Windows PowerShell.

---

## Important Rule for Your Machine (Virtual Environment)

On this machine, bare `python` points to global `Python 3.15.2` (which does not hold the project's packages).
**Always run commands via `.\venv\Scripts\python.exe`** (Python 3.12.10), or activate the virtual environment once per terminal session:

```powershell
.\venv\Scripts\Activate.ps1
```

> **Note:** Windows PowerShell 5.1 uses `;` (semicolon) instead of `&&` to chain commands on one line.

---

## 1. Environment & Dependency Checks

### Verify Python & Installed Packages
```powershell
.\venv\Scripts\python.exe --version
.\venv\Scripts\python.exe -m pip check
```
- **Healthy output:** `Python 3.12.10` and `No broken requirements found.`

### Optional: Install Tesseract Binary on Windows (For Scanned-PDF OCR Bonus)
Digital concall PDFs work out of the box via `PyMuPDF` without Tesseract. To enable local OCR fallback for scanned/image-only PDFs:
```powershell
winget install UB-Mannheim.TesseractOCR
```
Verify installation:
```powershell
Test-Path "C:\Program Files\Tesseract-OCR\tesseract.exe"
```

---

## 2. Automated Test Suite & Code Coverage (Fastest Overall Check)

Run all unit and integration tests with line-by-line missing coverage report:

```powershell
.\venv\Scripts\python.exe -m pytest tests/ -v --cov=src
```
- **Healthy output:** Every test shows `PASSED`, zero failures, and high coverage across `src/`.

---

## 3. Code Quality, Imports & Formatting (`ruff`)

Verify there are no syntax errors, unused imports, or style mismatches:

```powershell
.\venv\Scripts\python.exe -m ruff check .; .\venv\Scripts\python.exe -m ruff format --check .
```
- **Healthy output:** `All checks passed!` and `X files already formatted`.
- **Auto-fix formatting/lint issues anytime:**
  ```powershell
  .\venv\Scripts\python.exe -m ruff check --fix .; .\venv\Scripts\python.exe -m ruff format .
  ```

---

## 4. Stage-by-Stage Runtime Checks

### Stage 1 — Live NSE + BSE Watcher & Ingestion Smoke Test
```powershell
.\venv\Scripts\python.exe scripts/test_watcher.py --max-downloads 3
```
- **Healthy output:** Warms cookies on NSE/BSE, filters concall transcripts, deduplicates cross-exchange filings, validates `%PDF-` headers, and saves PDFs to `data/raw_transcripts/`.

### Inspect SQLite Database (`data/pipeline.db`)
Check ingested filings and their lifecycle states (`DISCOVERED`, `EXTRACTED`, `SUMMARIZING`, `COMPLETED`, `FAILED`):
```powershell
.\venv\Scripts\python.exe -c "import sqlite3; conn = sqlite3.connect('data/pipeline.db'); print(conn.execute('SELECT id, nse_symbol, source, quarter, status FROM filings').fetchall())"
```

Check generated AI summaries (after Phase 3):
```powershell
.\venv\Scripts\python.exe -c "import sqlite3; conn = sqlite3.connect('data/pipeline.db'); print(conn.execute('SELECT filing_id, model_used, input_tokens, output_tokens FROM summaries').fetchall())"
```

---

## 5. Full End-to-End Server, UI & WebSocket Checks (Phase 4 & Phase 5)

### Offline Demo Replay Mode (No Live Market Needed)
```powershell
.\venv\Scripts\python.exe run.py --demo
```

### Live Unattended Pipeline Mode
```powershell
.\venv\Scripts\python.exe run.py
```

### Endpoints to Open & Verify Once `run.py` Is Running
- **Live Dashboard UI:** `http://localhost:8000` — Watch companies transition to `COMPLETED` and inspect Markdown/JSON summaries in real time.
- **Interactive REST API Docs (Swagger):** `http://localhost:8000/docs` — Test `/api/filings` and `/api/filings/{id}` directly in the browser.
- **WebSocket Stream:** `ws://localhost:8000/ws/feed` — Pushes `NEW_SUMMARY` JSON payloads automatically as each filing finishes.

---

## Quick One-Liner Pre-Commit Health Check

Run this single line after finishing any phase to confirm tests + linter + formatting are 100% clean:

```powershell
.\venv\Scripts\python.exe -m pytest tests/ -v --cov=src; .\venv\Scripts\python.exe -m ruff check .; .\venv\Scripts\python.exe -m ruff format --check .
```

---

## Chat Reply Reference (Recorded Diagnostic Reply from Agent)

> *The section below is the exact diagnostic chat reply generated after verifying your Phase 0 & Phase 1 workspace.*

I just ran a full diagnostic across your workspace — **everything you installed and built so far (Phase 0 & Phase 1) is running cleanly!**

### Current Health Snapshot (Verified Just Now)

* **AI Skills & Plugins:** ✅ Active (`pdf`, `fastapi`, `frontend-design`, `pytest-coverage`, and the **Gemini API** plugin + docs MCP are all loaded).
* **Project Virtualenv (`.\venv`):** ✅ **Python 3.12.10** with all packages from `requirements.txt` installed.
* **Automated Test Suite:** ✅ **10 / 10 tests passed** in `3.68s` with **99% test coverage** across `src/config.py`, `src/storage/db.py`, and `src/watcher/*`.
* **Code Linter & Formatter (`ruff`):** ✅ **All checks passed** across all 24 files.
* **Live Exchange Downloads:** ✅ 3 real concall PDFs (`HDFCBANK`, `ICICIBANK`, `TCS`) are already downloaded in `data/raw_transcripts/` and logged in `data/pipeline.db`.
* **Optional Tesseract OCR Binary:** ⚠️ Not installed on Windows yet (digital PDFs work via `PyMuPDF` without it; if you want the Phase 2 scanned-PDF OCR bonus active locally, run `winget install UB-Mannheim.TesseractOCR`).

---

### Important Rule on Your Machine
Typing bare `python` in PowerShell points to your global `Python 3.15.2` (which has no `pip` or project packages). **Always run through `.\venv\Scripts\python.exe`** (or run `.\venv\Scripts\Activate.ps1` once per terminal session).

---

### 4 Commands to Check Your Code Anytime

Run these inside `f:\Web_D\Projects\Finosauras Tasks`:

#### 1. Run All Automated Tests + Coverage (Fastest Check — ~4s)
```powershell
.\venv\Scripts\python.exe -m pytest tests/ -v --cov=src
```
* **Healthy result:** Green `PASSED` on every test and coverage summary at the bottom.

#### 2. Check Syntax, Imports & Formatting (`ruff`)
```powershell
.\venv\Scripts\python.exe -m ruff check .; .\venv\Scripts\python.exe -m ruff format --check .
```
* **Healthy result:** `All checks passed!` and `already formatted`.

#### 3. Test Live NSE + BSE Scraper & SQLite Ingestion
```powershell
.\venv\Scripts\python.exe scripts/test_watcher.py --max-downloads 3
```
* **Healthy result:** Connects to NSE & BSE, deduplicates filings, validates `%PDF-` signatures, and saves PDFs into `data/raw_transcripts/`.

#### 4. Inspect What's Stored in SQLite (`data/pipeline.db`)
```powershell
.\venv\Scripts\python.exe -c "import sqlite3; conn = sqlite3.connect('data/pipeline.db'); print(conn.execute('SELECT id, nse_symbol, source, quarter, status FROM filings').fetchall())"
```
* **Healthy result:** Prints the ingested company filings and their current status (`DISCOVERED`, and later `EXTRACTED` → `COMPLETED`).

*(Once Phase 4 & Phase 5 are built, you will also be able to run `.\venv\Scripts\python.exe run.py --demo` and open `http://localhost:8000` + `http://localhost:8000/docs` in your browser to watch summaries stream in live.)*
