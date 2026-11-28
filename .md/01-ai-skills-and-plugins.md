# 01 — AI Skills & Plugins Reference

This document tracks every **AI Agent Skill (`skills.sh`)** and **Antigravity Marketplace Plugin** recommended for the Finosauras Concall Pipeline, how to install them, and **exactly which phase/situation triggers each one**.

---

## Quick Phase-to-Skill Mapping

| Pipeline Phase | Stage | Skill / Plugin to Activate | Why / When to Use |
|---|---|---|---|
| **Phase 0** | Setup & Storage | `pytest-coverage` | Setting up test harness and async SQLite (`aiosqlite`) checks |
| **Phase 1** | Watch & Ingest (NSE/BSE) | **Chrome DevTools Plugin** + `pytest-coverage` | Inspecting NSE/BSE session cookies/headers & mocking 403/429 rate-limit tests |
| **Phase 2** | PDF Extract & Clean | `anthropics/skills@pdf` | Multi-column concall PDF parsing (`PyMuPDF`), stripping headers/footers, OCR fallback |
| **Phase 3** | AI Summary & Schema | **Gemini API Plugin** | `google-genai` SDK, strict Pydantic `response_schema`, 15–40+ page long-context calls |
| **Phase 4** | Real-Time Server & WS | `fastapi/fastapi@fastapi` | Async `lifespan` watcher daemon, `/ws/feed` WebSocket broadcaster, REST routes |
| **Phase 5** | Dashboard UI & Demo | `anthropics/skills@frontend-design` + **Chrome DevTools Plugin** | Clean FinTech dashboard UI, metric tables, and live WebSocket frame verification |

---

## 1. Open Agent Skills (`skills.sh`)

### One-Command Install (All 4 Skills)
```powershell
npx -y skills add anthropics/skills@pdf -g -y && npx -y skills add fastapi/fastapi@fastapi -g -y && npx -y skills add anthropics/skills@frontend-design -g -y && npx -y skills add github/awesome-copilot@pytest-coverage -g -y
```

---

### A. PDF Processing (`anthropics/skills@pdf`)
- **Source:** Official Anthropic Skills (`238.9K+` installs)
- **URL:** https://skills.sh/anthropics/skills/pdf
- **Install:** `npx -y skills add anthropics/skills@pdf -g -y`
- **When to use:**
  - **Phase 2 (`src/extractor/`):** Before writing `pdf_parser.py` and `cleaner.py`.
  - Handling 2-column corporate concall layouts without scrambling reading order.
  - Bounding-box coordinate filtering to strip repeating top/bottom company banners, disclaimers, and `"Page X of Y"` footers.
  - Detecting scanned/image-only PDFs (low character density per page) and triggering `pytesseract` OCR fallback cleanly.

### B. Official FastAPI (`fastapi/fastapi@fastapi`)
- **Source:** Official FastAPI Organization (`16.7K+` installs)
- **URL:** https://skills.sh/fastapi/fastapi/fastapi
- **Install:** `npx -y skills add fastapi/fastapi@fastapi -g -y`
- **When to use:**
  - **Phase 4 (`src/server/`):** Before writing `app.py` and `websocket.py`.
  - Structuring FastAPI `lifespan` context managers so the unattended Stage 1 NSE/BSE background poller starts and shuts down cleanly without orphaned tasks or event-loop blocking.
  - Implementing the `/ws/feed` WebSocket `ConnectionManager` (handling client connects, disconnects, and dead sockets gracefully).
  - Defining typed REST endpoints (`/api/filings`, `/api/filings/{id}`) with Pydantic v2 models.

### C. Frontend Design (`anthropics/skills@frontend-design`)
- **Source:** Official Anthropic Skills (`1.2M+` installs)
- **URL:** https://skills.sh/anthropics/skills/frontend-design
- **Install:** `npx -y skills add anthropics/skills@frontend-design -g -y`
- **When to use:**
  - **Phase 5 (`src/static/`):** Before building the minimal real-time web UI.
  - Designing a high-signal, institutional FinTech interface (split-pane company feed + structured earnings summary reader) instead of generic boilerplate.
  - Formatting dense financial data cleanly: key metrics tables, live status badges (`DISCOVERED` -> `EXTRACTING` -> `SUMMARIZING` -> `COMPLETED`), Q&A cards, and Markdown/JSON view toggles.

### D. Pytest & Coverage (`github/awesome-copilot@pytest-coverage`)
- **Source:** Official GitHub Awesome Copilot (`13.1K+` installs)
- **URL:** https://skills.sh/github/awesome-copilot/pytest-coverage
- **Install:** `npx -y skills add github/awesome-copilot@pytest-coverage -g -y`
- **When to use:**
  - **End of Every Phase (`tests/`):** Writing unit and integration verification suites.
  - Creating deterministic mocks for NSE/BSE HTTP responses (`200 OK`, `403 Forbidden` cookie expiry, `429 Too Many Requests` backoff, duplicate NSE+BSE filings).
  - Validating Stage 3 Pydantic schemas and anti-hallucination rules offline without burning live LLM API quota on every test run.

---

## 2. Antigravity Marketplace Plugins

Install these from the **Agent Marketplace** panel in Antigravity IDE:

### A. Gemini API Plugin
- **Catalog ID:** `antigravity-plugins-official/plugin/gemini-api`
- **When to use:**
  - **Phase 3 (`src/summarizer/`):** Building `llm_client.py` and `schemas.py`.
  - Ensures we use the current `google-genai` SDK (`from google import genai`) rather than deprecated legacy packages (`google-generativeai`).
  - Configuring native structured outputs (`response_mime_type="application/json"`, `response_schema=ConcallSummary`) with `temperature=0.0` for strict zero-hallucination grounding.
  - Handling 15–40+ page transcripts (~20k–40k tokens) cleanly inside Gemini Flash's long context window, plus fallback map-reduce chunking for smaller-window providers.

### B. Chrome DevTools Plugin
- **Catalog ID:** `antigravity-plugins-official/plugin/chrome-devtools-plugin`
- **When to use:**
  - **Phase 1 (`src/watcher/`):** Debugging tricky NSE (`nseindia.com`) / BSE (`bseindia.com`) cookie-warming sequences or header rejections if an endpoint changes structure.
  - **Phase 4 & Phase 5 (`src/server/` & `src/static/`):** Inspecting live `/ws/feed` WebSocket frames, verifying zero console errors in the browser, and confirming real-time UI updates when a new concall summary lands.

---

## 3. Built-in Antigravity Tools & Slash Commands (Already Available)

No installation needed — use these natively during development:

- **`browser` Subagent:** Delegate live end-to-end verification in Phase 5 once `python run.py --demo` is running on `http://localhost:8000` to visually confirm summaries stream into the UI in real time.
- **`/compact` Slash Command:** Use between phases (e.g., after Phase 2 or Phase 3) if the chat context grows long so later phases stay fast and sharp.
- **`/plan` Slash Command:** Use before modifying core architecture or adding bonus features (like audio-only filing detection, XBRL metadata parsing, or historical company backfill).
