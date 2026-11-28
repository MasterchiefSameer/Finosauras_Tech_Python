# 03 — Stage 3: Grounded AI Summarizer, Pydantic Schemas & Long-Context Handling

- **Status:** `done`
- **Phase:** Phase 3
- **Skills / Plugins Loaded:** `gemini-api-dev` (`google-genai` 3.6 Interactions API), `github/awesome-copilot@pytest-coverage`

## Goal
Implement Stage 3 (`src/summarizer/`) to transform cleaned, speaker-tagged concall transcripts (15–50+ pages) into **strictly grounded**, zero-hallucination dual outputs: (1) a Pydantic v2 validated JSON object (`ConcallSummary` covering TL;DR, management commentary, key metrics, guidance, segment performance, notable Q&A, and risks) and (2) a clean, institutional-grade Markdown summary with metric tables—backed by `google-genai` (`gemini-4-hydrogen` via `client.aio.interactions.create`), speaker-boundary Map-Reduce chunking for ultra-long calls or smaller-window fallback providers, deterministic numeric grounding verification, and SQLite persistence.

## Scope & Defaults
- **In scope:**
  - Strict Pydantic v2 output schemas (`src/summarizer/schemas.py`): `FinancialMetric`, `GuidanceItem`, `SegmentHighlight`, `AnalystQAItem`, `ChunkExtraction` (for Map-Reduce intermediate chunks), `ConcallSummary`, and `SummarizationResult`.
  - Anti-hallucination prompt templates & deterministic grounding guard (`src/summarizer/prompts.py`): strict grounding rules (omit or set `null` when unstated; never extrapolate YoY/QoQ deltas; require verbatim `evidence_quote` on metrics and guidance) plus `verify_numeric_grounding()` checking that reported metric digits appear in the source transcript.
  - Long-transcript context manager (`src/summarizer/chunker.py`): speaker-turn-aware splitter (`chunk_transcript_by_turns`) supporting **Tier 1 single-pass** on 1M-context `gemini-4-hydrogen` (`<= 140,000` chars) and **Tier 2 Map-Reduce** (`ChunkExtraction` -> final `ConcallSummary`) when transcripts exceed `max_single_pass_chars` or run on smaller-window fallback providers (Groq/OpenAI).
  - Deterministic Markdown renderer (`src/summarizer/markdown_formatter.py`): renders `ConcallSummary` directly into structured GFM Markdown (header badges, TL;DR, Metrics table, Guidance, Commentary, Segment breakdown, Q&A, Risks) guaranteeing 100% parity between JSON and Markdown.
  - Async multi-provider LLM client & SQLite bridge (`src/summarizer/llm_client.py`): primary `google-genai` async Interactions API (`client.aio.interactions.create` with `response_format={"type": "text", "mime_type": "application/json", "schema": ...}`, `store=False`, `seed=0`), optional `openai` / `groq` (`AsyncOpenAI`) fallback, retry/backoff on transient `429`/`5xx`, and `summarize_and_save_filing()` updating SQLite (`SUMMARIZING` -> `COMPLETED` + `summaries` row, or `FAILED`).
  - Update `src/config.py` and `.env.example` default `gemini_model` to current `gemini-4-hydrogen` (auto-upgrading deprecated `gemini-2.5-*` / `gemini-2.0-*` / `gemini-1.5-*` strings in `.env` per `gemini-api-dev` rules).
  - Standalone live verification script (`scripts/test_summarizer.py`) + deterministic offline unit test suite (`tests/test_summarizer.py`).
- **Out of scope (for later phases):**
  - FastAPI REST routes, `/ws/feed` WebSocket broadcaster, and background daemon loop (Phase 4).
  - Real-time frontend UI and `--demo` mode (Phase 5).
- **Defaults chosen:**
  - **Primary Gemini model:** `gemini-4-hydrogen` (1M context window; automatically substituted if `.env` specifies deprecated `gemini-2.5-flash`).
  - **Single-pass vs Map-Reduce threshold:** `140,000` characters (~35k tokens) for Gemini (`1M` window); `24,000` characters (~6k tokens) per chunk for Groq/OpenAI fallback or when Map-Reduce is explicitly configured.
  - **Markdown generation:** Rendered deterministically from the validated `ConcallSummary` Pydantic model so Markdown can never diverge from or hallucinate beyond the validated JSON.

## Files to Create or Change
- `src/config.py` & `.env.example` — Update default `gemini_model` to `gemini-4-hydrogen` and add `resolved_gemini_model` auto-substitution for deprecated `gemini-1.5-*`/`2.0-*`/`2.5-*` names.
- `src/summarizer/schemas.py` — `FinancialMetric`, `GuidanceItem`, `SegmentHighlight`, `AnalystQAItem`, `ChunkExtraction`, `ConcallSummary`, `SummarizationResult`, and `SummarizerError`.
- `src/summarizer/prompts.py` — System instructions, single-pass, map-chunk, and reduce-synthesis prompt builders, plus `verify_numeric_grounding()`.
- `src/summarizer/chunker.py` — `chunk_transcript_by_turns()` splitting strictly at `[Role - Speaker]:` boundaries with configurable turn overlap.
- `src/summarizer/markdown_formatter.py` — `render_markdown_summary(summary: ConcallSummary) -> str`.
- `src/summarizer/llm_client.py` — `LLMJsonBackend` protocol, `GeminiInteractionsBackend`, `OpenAICompatibleBackend` (OpenAI + Groq), `ConcallSummarizer`, and `summarize_and_save_filing()`.
- `src/summarizer/__init__.py` — Public Stage 3 exports.
- `scripts/test_summarizer.py` — Standalone CLI running Stage 2 + Stage 3 end-to-end on a downloaded concall PDF (e.g. `TCS` or `ICICIBANK`), persisting to SQLite, and displaying JSON/Markdown/token metrics.
- `tests/test_summarizer.py` — Offline unit & integration tests covering schemas, Markdown formatting, speaker-boundary chunking, Map-Reduce synthesis, numeric grounding checks, deprecated model substitution, retries, and SQLite persistence.

## Step-by-Step Implementation
1. **Step 1 (Config Upgrade & Pydantic Schemas):** Update `src/config.py` / `.env.example` for `gemini-4-hydrogen` and implement `src/summarizer/schemas.py`.
2. **Step 2 (Prompts, Grounding Guard, Chunker & Markdown Renderer):** Implement `src/summarizer/prompts.py`, `src/summarizer/chunker.py`, and `src/summarizer/markdown_formatter.py`.
3. **Step 3 (Async LLM Client & SQLite Bridge):** Implement `src/summarizer/llm_client.py` (`google-genai` Interactions API + OpenAI/Groq fallback + Map-Reduce orchestration + SQLite `summaries` persistence) and `src/summarizer/__init__.py`.
4. **Step 4 (Offline Tests & Live Concall Verification):** Implement `tests/test_summarizer.py` and `scripts/test_summarizer.py`; run `pytest --cov=src`, `ruff`, and execute `scripts/test_summarizer.py` on a real downloaded concall transcript (`TCS` / `ICICIBANK`).

## Edge Cases & Guardrails
- **Strict Zero Hallucination:** System prompt forbids inferring unstated YoY/QoQ figures or fabricating guidance (e.g., when TCS explicitly states it does not issue revenue guidance, `guidance` must reflect that rather than inventing numbers). Post-generation `verify_numeric_grounding()` filters/flags any `FinancialMetric` whose primary numeric value does not appear in the transcript text.
- **JSON Schema Subset Compatibility:** Per `google-genai` `TextResponseFormat` docs, keep Pydantic schema constraints clean (avoid complex nested `maxItems` that could trigger `400 INVALID_ARGUMENT`) and run full `ConcallSummary.model_validate_json()` in Python.
- **Rate Limits & Transient LLM Failures:** `ConcallSummarizer` retries transient `429`/`5xx` API errors with exponential backoff and isolates persistent failures as `status='FAILED'` in SQLite.

## Verification
Commands and concrete checks that must pass before setting `Status: done`:
1. `.\venv\Scripts\python.exe -m pytest tests/ -v --cov=src --cov-report=term-missing` — All Phase 0–3 offline tests pass with `>= 95%` total coverage.
2. `.\venv\Scripts\python.exe -m ruff check .; .\venv\Scripts\python.exe -m ruff format --check .` — Zero lint or formatting issues.
3. `.\venv\Scripts\python.exe scripts/test_summarizer.py --limit 1` — Live Gemini API call summarizes a real concall PDF (`TCS` 29p), validates with `0` Pydantic errors, passes numeric grounding verification, writes JSON + Markdown to SQLite `summaries`, and updates `filings.status` to `COMPLETED`.

## Result
- **Outcome:** Stage 3 (Grounded AI Summarizer, Pydantic Schemas & Long-Context Handling) is complete and verified both offline via deterministic unit tests and live against the 29-page `TCS` Q2 FY27 concall transcript via the `google-genai` Interactions API.
- **Files touched:** `.env.example`, `src/config.py`, `src/summarizer/__init__.py`, `src/summarizer/schemas.py`, `src/summarizer/prompts.py`, `src/summarizer/chunker.py`, `src/summarizer/markdown_formatter.py`, `src/summarizer/llm_client.py`, `scripts/test_summarizer.py`, `tests/test_summarizer.py`, `AGENT.md`.
- **Verification summary:** `pytest` passed (`20/20` tests in `31.36s`, `96%` statement coverage across `src/`, `100%` on `schemas.py`, `prompts.py`, `chunker.py`, and `markdown_formatter.py`); `ruff check .` and `ruff format --check .` passed across all 42 files; live run of `scripts/test_summarizer.py --limit 1 --symbol TCS` automatically upgraded `.env`'s legacy `gemini-2.5-flash` to `gemini-4-hydrogen`, seamlessly failed over on a Google `503` spike to `gemini-3.5-flash-lite`, summarized 12,216 input tokens into 2,044 structured JSON output tokens in 6.6s with `0` Pydantic errors, `0` ungrounded metrics (`₹73,188 crore` revenue, `24%` operating margin, `US$9.6B` TCV, `$3.1B` AI revenue), respected TCS's explicit non-guidance policy (`guidance=[]`), and persisted JSON + Markdown to `data/pipeline.db`.
