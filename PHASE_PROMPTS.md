# Phase Transition Prompts & Implementation Guide

This guide gives you the exact blueprint and the **prompts to copy-paste after completing each phase** to keep your development workflow completely systematic and on track.

---

## The 6 Execution Phases

| Phase | Title | Core Objective |
|---|---|---|
| **Phase 0** | **Project Setup & Environment** | Folder structure, virtualenv, dependencies (`requirements.txt`), `.env.example`, database setup. |
| **Phase 1** | **Stage 1: Watch & Ingest** | NSE & BSE scrapers, session warm-up, rate limit handling, PDF download, and deduplication logic. |
| **Phase 2** | **Stage 2: Text Extraction & Normalization** | PyMuPDF extractor, header/footer pruning, speaker regex tagger, and OCR fallback for scanned PDFs. |
| **Phase 3** | **Stage 3: AI Summarizer & Output Schemas** | Pydantic schema validation, LLM prompt engineering, anti-hallucination constraints, dual JSON + Markdown output. |
| **Phase 4** | **Stage 4: Real-time Serving & WebSockets** | FastAPI backend, WebSocket broadcaster, SQLite storage integration, background polling loop. |
| **Phase 5** | **UI, Demo Mode & Evaluation Readiness** | Clean dashboard (vanilla JS/Tailwind), `--demo` playback mode, sample outputs for 3+ companies, and comprehensive `README.md`. |

---

## Copy-Paste Prompts for Every Phase Transition

### Phase 0: Initialization & Setup
> **Prompt to start Phase 0:**  
> *"Let's begin Phase 0: Project Setup & Environment. Please create the complete directory structure for the project following the design.doc, write the comprehensive `requirements.txt` with all necessary packages (FastAPI, uvicorn, pymupdf, pdfplumber, pytesseract, httpx, pydantic, aiosqlite, google-genai / openai), set up `.env.example`, and implement the SQLite database initialization script in `src/storage/db.py` with the filings and summaries schemas."*

---

### Moving to Phase 1: Watch & Ingest
> **Prompt to start Phase 1:**  
> *"Phase 0 is complete. Now proceed to Phase 1: Stage 1 (Watch & Ingest). Implement `src/watcher/bse_client.py` and `src/watcher/nse_client.py` with realistic browser headers, cookie warming, rate-limit retry logic, and concall keyword filtering for our target list of 5-10 Indian companies. Include `src/watcher/deduplicator.py` to ensure documents filed on both exchanges are downloaded only once. Test the fetcher with a quick standalone script."*

---

### Moving to Phase 2: PDF Extraction & Normalization
> **Prompt to start Phase 2:**  
> *"Phase 1 is complete and we can fetch filings. Let's move to Phase 2: Stage 2 (Extraction & Normalization). Implement `src/extractor/pdf_parser.py` using PyMuPDF to extract clean text while stripping repeated headers, footers, and page numbers. Add OCR detection and fallback with `pytesseract` for scanned documents, and structure speaker segmentation ('Management:', 'Analyst:'). Verify extraction on a sample concall PDF."*

---

### Moving to Phase 3: AI Summarizer & Schemas
> **Prompt to start Phase 3:**  
> *"Phase 2 extraction is working smoothly. Now proceed to Phase 3: Stage 3 (AI Summary). Implement `src/summarizer/schemas.py` using Pydantic strictly matching Finosauras' output schema (TL;DR, guidance, metrics, Q&A, risks). Implement `src/summarizer/llm_client.py` and prompt templates with strict anti-hallucination rules and chunking/context management for long transcripts (15-40 pages). Generate both structured JSON and a clean Markdown summary."*

---

### Moving to Phase 4: Real-Time Serving & WebSockets
> **Prompt to start Phase 4:**  
> *"Phase 3 summarization is working with verified output schemas. Now move to Phase 4: Stage 4 (Real-time Serving & WebSockets). Implement the FastAPI server in `src/server/app.py` with REST endpoints (`/api/filings`, `/api/summaries/{id}`) and a WebSocket endpoint (`/ws/feed`). Implement the background task coordinator that glues Stage 1 -> Stage 2 -> Stage 3 -> WebSocket broadcast into an automated, unattended loop."*

---

### Moving to Phase 5: Dashboard UI, Demo Mode & Final Polish
> **Prompt to start Phase 5:**  
> *"Phase 4 backend and real-time streaming are complete. Let's finalize Phase 5: Build the minimal, modern real-time UI in `src/static/` (Tailwind CSS + Vanilla JS WebSocket client) showing live processed companies and formatted Markdown/JSON views. Create `run.py` to launch the whole app in one command, add the `--demo` flag with pre-packaged sample transcripts for offline grading, and write the top-tier `README.md` covering setup, design trade-offs, and limitations."*

---

## 3 Sample Companies Suggested for Target Scope
Pick 5–10 companies across diverse sectors as required by the assignment:
1. **IT / Tech**: Tata Consultancy Services (`TCS` / `532540`) or Infosys (`INFY` / `500209`)
2. **Banking / FinTech**: HDFC Bank (`HDFCBANK` / `500180`) or ICICI Bank (`ICICIBANK` / `532174`)
3. **Automotive**: Tata Motors (`TATAMOTORS` / `500570`) or Maruti Suzuki (`MARUTI` / `532500`)
4. **Pharma**: Sun Pharma (`SUNPHARMA` / `524715`)
5. **Conglomerate / Energy**: Reliance Industries (`RELIANCE` / `500325`)
