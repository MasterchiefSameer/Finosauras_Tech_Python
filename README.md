# Finosauras Concall Pipeline

Real-time, unattended **NSE & BSE earnings call transcript ingestion, coordinate-aware PDF extraction, zero-hallucination AI summarization, and WebSocket streaming pipeline** for Indian equities.

---

## Quickstart (One-Command Boot)

### Prerequisites
- **Python 3.11+** (tested on Python `3.12.10`)
- Zero frontend build step (`npm` is **not** required)

```powershell
# 1. Create & activate virtual environment (Windows PowerShell)
python -m venv venv
.\venv\Scripts\Activate.ps1

# 2. Install dependencies
pip install -r requirements.txt
```

### Option A: Offline Grading / Demo Mode (Zero API Key Required)
Replays bundled real Indian concall PDFs (`TCS`, `HDFCBANK`, `SUNPHARMA`) from `data/samples/` through live Stage 2 PyMuPDF extraction, grounded summary validation, SQLite lifecycle tracking (`data/demo_pipeline.db`), and real-time `/ws/feed` WebSocket streaming:

```powershell
python run.py --demo
```
Open **`http://127.0.0.1:8000`** in your browser. Click **"Replay demo stream"** in the top bar anytime to watch live status transitions (`Discovered` -> `Extracted` -> `Summarizing…` -> `Completed`) and structured summaries stream in over WebSockets.

### Option B: Live Unattended NSE + BSE Daemon Mode
1. Copy `.env.example` to `.env` and set your `GEMINI_API_KEY`:
   ```powershell
   Copy-Item .env.example .env
   ```
2. Launch the entire stack (Watcher daemon + Extractor + Gemini Summarizer + FastAPI + WebSocket + Dashboard UI) in a single command:
   ```powershell
   python run.py
   ```

---

## System Architecture

```text
  NSE Corporate Filings (/api/corporate-announcements)    BSE Corporate Filings (AnnSubCategoryGetData)
                         \                                           /
                          v                                         v
        +-----------------------------------------------------------------------------+
        | STAGE 1: WATCH & INGEST (src/watcher/)                                      |
        | - Realistic Chrome headers, homepage cookie warming + 401/403 re-warming    |
        | - Exponential backoff + Retry-After jitter on 429 / 5xx                     |
        | - Strict concall transcript classifier (rejects schedules, audio, AGMs)     |
        | - Cross-exchange deduplicator (±2 day window across NSE symbol & BSE scrip) |
        | - Atomic %PDF- signature-verified download (+ BSE AttachLive -> AttachHis)  |
        +--------------------------------------+--------------------------------------+
                                               |
                                               v
        +-----------------------------------------------------------------------------+
        | STAGE 2: PDF EXTRACTION & NORMALIZATION (src/extractor/)                    |
        | - PyMuPDF 2.2 coordinate-aware block parser + 2-column / Chorus Call sort   |
        | - Strips SEBI cover letters, repeating margin banners & "Page X of Y"       |
        | - NFKC ligature normalization (ﬁ/ﬂ -> fi/fl) preserving ₹ / % / bps        |
        | - 3-format speaker segmentation: Moderator / Management / Analyst           |
        | - Image-gated 220-DPI pytesseract OCR fallback; rejects <200w link notices  |
        +--------------------------------------+--------------------------------------+
                                               |
                                               v
        +-----------------------------------------------------------------------------+
        | STAGE 3: GROUNDED AI SUMMARIZER (src/summarizer/)                           |
        | - Google GenAI Interactions API (gemini-4-hydrogen -> 3.5-flash-lite 503    |
        |   failover) + optional Groq / OpenAI JSON-mode fallback                     |
        | - Tier 1 single-pass (<=140k chars) + Tier 2 speaker-turn Map-Reduce        |
        | - Strict Pydantic v2 ConcallSummary validation + verbatim evidence_quote    |
        | - Deterministic Python numeric grounding verifier (filter_grounded_metrics) |
        | - Deterministic GFM Markdown generator (100% parity with JSON)              |
        +--------------------------------------+--------------------------------------+
                                               |
                                               v
        +-----------------------------------------------------------------------------+
        | STAGE 4 & UI: REAL-TIME FASTAPI + WEBSOCKET + DESK UI (src/server/, static/)|
        | - WAL-mode async SQLite (data/pipeline.db: filings + summaries)             |
        | - REST: /api/health, /api/companies, /api/filings, /api/summaries/{id}      |
        | - WebSocket: /ws/feed (CONNECTED, FILING_STATUS, NEW_SUMMARY, HEARTBEAT)    |
        | - Institutional split-pane reader: Structured Brief | Markdown | Raw JSON   |
        +-----------------------------------------------------------------------------+
```

---

## Monitored Companies & Bundled Sample Outputs

The default watchlist (`src/config.py`) tracks **8 listed Indian blue-chips across 5 sectors**:

| Company | NSE Symbol | BSE Scrip | Sector | Bundled Verified Sample Output (`data/sample_outputs/`) |
| :--- | :--- | :--- | :--- | :--- |
| **Tata Consultancy Services Ltd** | `TCS` | `532540` | IT | `tcs_q2_fy27.json` / `tcs_q2_fy27.md` *(+ demo PDF)* |
| **Infosys Ltd** | `INFY` | `500209` | IT | Live-verified (`48` pages, `17,916` words) |
| **HDFC Bank Ltd** | `HDFCBANK` | `500180` | Banking | `hdfcbank_q2_fy27.json` / `hdfcbank_q2_fy27.md` *(+ demo PDF)* |
| **ICICI Bank Ltd** | `ICICIBANK` | `532174` | Banking | Live-verified (`42` pages, `13,838` words) |
| **Tata Motors Ltd** | `TATAMOTORS` | `500570` | Automotive | `tatamotors_q2_fy27.json` / `tatamotors_q2_fy27.md` |
| **Maruti Suzuki India Ltd** | `MARUTI` | `532500` | Automotive | Edge-case verified (1-page IR weblink notice cleanly rejected) |
| **Sun Pharmaceutical Industries Ltd** | `SUNPHARMA` | `524715` | Pharma | `sunpharma_q2_fy27.json` / `sunpharma_q2_fy27.md` *(+ demo PDF)* |
| **Reliance Industries Ltd** | `RELIANCE` | `500325` | Energy | `reliance_q2_fy27.json` / `reliance_q2_fy27.md` |

---

## REST API & WebSocket Specification

| Method & Path | Description |
| :--- | :--- |
| `GET /` | Institutional real-time concall research dashboard (`src/static/index.html`) |
| `GET /docs` | Interactive OpenAPI / Swagger UI |
| `GET /api/health` | Daemon status, active WebSocket subscriber count, `demo_mode`, and SQLite path |
| `GET /api/companies` | List of monitored Indian equities (`nse_symbol`, `bse_scrip`, `sector`) |
| `GET /api/filings` | List filings newest-first (`?status=COMPLETED`, `?symbol=TCS`, `?limit=50`) |
| `GET /api/filings/{id}` | Filing lifecycle record + structured JSON & Markdown summary (if completed) |
| `GET /api/summaries/{id}` | Completed `ConcallSummary` JSON + Markdown + token telemetry (`404` if pending) |
| `POST /api/demo/replay` | Re-streams the bundled sample PDFs live over `/ws/feed` (`--demo` mode only) |
| `WS /ws/feed` | Live JSON event stream (`CONNECTED`, `FILING_STATUS`, `NEW_SUMMARY`, `HEARTBEAT`) |

### Example WebSocket Event (`NEW_SUMMARY`)
```json
{
  "event": "NEW_SUMMARY",
  "timestamp": "2026-11-28T10:15:00+00:00",
  "data": {
    "filing_id": "tcs-2026-10-14-a74c1623",
    "filing": { "id": "tcs-2026-10-14-a74c1623", "nse_symbol": "TCS", "status": "COMPLETED" },
    "summary": { "company_name": "Tata Consultancy Services Ltd", "quarter": "Q2 FY27", "..." : "..." },
    "summary_markdown": "# Tata Consultancy Services Ltd (TCS / 532540) — Q2 FY27\n...",
    "model_used": "gemini-3.5-flash-lite",
    "input_tokens": 12216,
    "output_tokens": 2044
  }
}
```

---

## Key Design Decisions & Trade-Offs

1. **Two-Layer Zero-Hallucination Defense (`src/summarizer/prompts.py`):**
   - *Layer 1 (Prompt & Schema):* Every `FinancialMetric` and `GuidanceItem` requires a verbatim `evidence_quote` copied from the transcript; unstated `yoy_change` / `qoq_change` fields default to `null` (never computed by the LLM); explicit non-guidance policies (e.g., TCS stating it does not issue revenue guidance) yield `guidance: []`.
   - *Layer 2 (Deterministic Python Verifier):* Post-generation `filter_grounded_metrics()` normalizes commas/digits and verifies every reported numeric token actually exists in the extracted transcript text—dropping any unverified figure before storage or broadcast.
2. **Deterministic Markdown from Validated Pydantic JSON (`src/summarizer/markdown_formatter.py`):**
   - Instead of making a second free-form LLM call for Markdown (which risks JSON-vs-Markdown drift and doubles latency/cost), Markdown is rendered deterministically in Python from the validated `ConcallSummary` object.
3. **Two-Tier Long-Transcript Context Strategy (`15–50+` Pages):**
   - Transcripts up to `140,000` characters (~35k tokens, covering 48-page calls like `INFY`) run in a single holistic pass on 1M-context Gemini models (`gemini-4-hydrogen` with automatic `503` high-demand failover to `gemini-3.5-flash-lite` / `gemini-3.1-flash-lite`) so Q&A answers retain full prepared-remarks context.
   - Ultra-long transcripts (`> 140k` chars) or smaller-window fallback providers (`Groq` / `OpenAI`, `24k` chars) automatically switch to speaker-turn-boundary Map-Reduce (`chunk_transcript_by_turns` -> `ChunkExtraction` -> `ConcallSummary`), never splitting mid-turn or mid-sentence.
4. **Exchange Politeness & Cross-Exchange Deduplication (`src/watcher/`):**
   - NSE groups schedule intimations, audio links, and written transcripts under the same category (`Analysts/Institutional Investor Meet/Con. Call Updates`). `is_concall_transcript()` filters out schedule letters, audio-only notices, and AGM transcripts before downloading.
   - `FilingDeduplicator` matches canonical `(nse_symbol, bse_scrip)` pairs within a `±2` calendar day window so late-night BSE vs next-morning NSE filings download and summarize **once**.
5. **SQLite WAL Concurrency (`src/storage/db.py`):**
   - Uses `aiosqlite` with `PRAGMA journal_mode=WAL` and `PRAGMA foreign_keys=ON` for zero-setup portability while allowing concurrent FastAPI reads during background Watcher/Summarizer writes.

---

## Known Limitations & Edge Cases

- **Link-Only Exchange Intimations (e.g., Maruti Suzuki):** Certain issuers upload a 1-page Regulation 30 cover letter linking to their investor-relations webpage rather than attaching the transcript PDF directly on NSE/BSE. Stage 2 catches `< 200`-word documents, extracts the embedded IR URL, and marks `status=FAILED` with a clickable link in the UI rather than passing empty text to the LLM.
- **Host Tesseract Binary for Scanned PDFs:** Digital PDFs (99% of NSE/BSE transcripts) parse natively via `pymupdf` without external binaries. Image-only scanned PDFs trigger `pytesseract` at 220 DPI, which requires the system `tesseract` binary installed (`winget install -e --id UB-Mannheim.TesseractOCR` on Windows) or `TESSERACT_CMD` set in `.env`.
- **Exchange Anti-Bot Policy Changes:** NSE (`nseindia.com`) and BSE (`bseindia.com`) periodically rotate Akamai cookie rules. Session warming + forced `401`/`403` cookie refresh handles standard expiry; `--demo` mode guarantees deterministic offline evaluation regardless of exchange availability.

---

## What I'd Do With More Time

1. **Automated Secondary IR Link Fetcher:** When Stage 2 detects a 1-page link-only filing (such as Maruti Suzuki), follow the extracted IR URL in a sandboxed headless browser/fetcher to locate and ingest the hosted transcript PDF automatically.
2. **Pre-Transcript Earnings Audio Pipeline:** Integrate `gemini-3.5-transcribe` on NSE/BSE Regulation 30 audio-recording filings to publish preliminary speaker-diarized summaries within minutes of the call—days before the written PDF transcript is filed.
3. **Quarter-over-Quarter Thesis Drift Detection:** Link consecutive quarters in SQLite (`Q1 FY27` -> `Q2 FY27`) to highlight guidance revisions, margin walk changes, and recurring analyst pushback automatically.
4. **SQLite FTS5 Search & PDF Page Deep-Linking:** Index segmented `SpeakerSegment` turns with `start_page` coordinates so clicking any `evidence_quote` in the UI opens the source PDF scrolled directly to that exact paragraph.

---

## Running Tests & Code Quality Checks

```powershell
# Run full unit & integration suite (Phases 0-5) with line coverage
.\venv\Scripts\python.exe -m pytest tests/ -v --cov=src --cov-report=term-missing

# Run Ruff linter & formatter checks
.\venv\Scripts\python.exe -m ruff check .
.\venv\Scripts\python.exe -m ruff format --check .
```

---

## Justified Dependencies (`requirements.txt`)

- `fastapi`, `uvicorn[standard]`: Async REST API, native `/ws/feed` WebSocket server, and static UI hosting.
- `httpx[http2]`: Persistent HTTP/2 client with cookie jar for NSE/BSE session warming.
- `aiosqlite`: Non-blocking SQLite persistence in WAL mode.
- `PyMuPDF`, `pdfplumber`: High-speed coordinate-aware PDF block extraction and layout handling.
- `pytesseract`, `Pillow`: 220-DPI raster OCR fallback for scanned PDFs without requiring `poppler`.
- `pydantic`, `pydantic-settings`, `python-dotenv`: Strict JSON schema validation and typed `.env` configuration.
- `google-genai`, `openai`: Official Google Gemini Interactions SDK (primary) and OpenAI/Groq JSON-mode fallback.
- `pytest`, `pytest-asyncio`, `pytest-cov`, `ruff`: Deterministic async test harness, coverage tracking, and linting.
