# 05 — Phase 5 & Full-Stack Run Commands

Run all commands from the project root (`f:\Web_D\Projects\Finosauras Tasks`) in Windows PowerShell.

---

## 1. Launch in Offline Demo Mode (`--demo`, Zero API Key Needed)

Replays the 3 bundled sample PDFs (`TCS`, `HDFCBANK`, `SUNPHARMA`) from `data/samples/` into an isolated `data/demo_pipeline.db` and streams live status updates + summaries over `/ws/feed`:

```powershell
.\venv\Scripts\python.exe run.py --demo
```
- Open **`http://127.0.0.1:8000`** in your browser.
- Click **"Replay demo stream"** in the top-right header anytime to watch the real-time WebSocket pipeline replay live.
- *(Optional)* Add `--live-llm` to invoke the live Gemini API during `--demo` instead of the verified offline cache:
  ```powershell
  .\venv\Scripts\python.exe run.py --demo --live-llm
  ```

---

## 2. Launch in Full Unattended Live Mode (NSE + BSE Watcher + Gemini + UI)

```powershell
.\venv\Scripts\python.exe run.py
```
- Uses `data/pipeline.db` (immediately serves all 8 tracked companies already ingested, and polls NSE + BSE every `POLL_INTERVAL_SECONDS` in the background).
- Custom port example:
  ```powershell
  .\venv\Scripts\python.exe run.py --port 8080
  ```

---

## 3. Run Full Test Suite (Phases 0–5), Coverage & Linting

```powershell
.\venv\Scripts\python.exe -m pytest tests/ -v --cov=src --cov-report=term-missing
.\venv\Scripts\python.exe -m ruff check .
.\venv\Scripts\python.exe -m ruff format --check .
```

---

### `.md/` Reference Shelf Index
- `01-ai-skills-and-plugins.md` — Skills & plugins mapped by phase
- `02-code-verification-and-health-checks.md` — General diagnostic & health check guide
- `03-phase2-extractor-commands.md` — Stage 2 PDF extraction commands
- `04-phase3-and-phase4-commands.md` — Stage 3 AI summarizer & Stage 4 REST/WS commands
- `05-phase5-and-run-commands.md` — One-command `run.py`, `--demo` playback, UI, and final verification commands
