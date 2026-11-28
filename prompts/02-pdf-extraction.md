# 02 — Stage 2: PDF Text Extraction, Layout Cleaning, Speaker Segmentation & OCR Fallback

- **Status:** `done`
- **Phase:** Phase 2
- **Skills / Plugins Loaded:** `anthropics/skills@pdf`, `github/awesome-copilot@pytest-coverage`

## Goal
Implement Stage 2 (`src/extractor/`) using `pymupdf` (`PyMuPDF`) to extract clean, normalized text and structured speaker turns (`Moderator`, `Management`, `Analyst`) from 15–50+ page Indian concall PDFs—stripping stock-exchange cover letters, repeating running headers/footers, and `"Page X of Y"` markers, normalizing PDF ligatures (`ﬁ`/`ﬂ`), falling back to `pytesseract` OCR on scanned/low-density PDFs, and cleanly isolating encrypted, corrupted, or 1-page link-only filings (`FAILED` in SQLite) so Stage 3 never hallucinates on empty documents.

## Scope & Defaults
- **In scope:**
  - Typed extraction models and domain exceptions (`src/extractor/models.py`): `SpeakerRole` (`Moderator`, `Management`, `Analyst`, `Speaker`), `SpeakerSegment`, `ExtractedTranscript`, `ExtractionError`, `CorruptedOrEncryptedPdfError`, `InsufficientTranscriptError`, and `OcrUnavailableError`.
  - Coordinate-aware layout cleaner (`src/extractor/cleaner.py`): Unicode `NFKC` normalization (fixing `ﬁ`/`ﬂ` ligatures while preserving `₹`, `%`, financial symbols), reading-order block assembly (handling Chorus Call hanging-indent two-column speaker margins), repeating top/bottom margin frequency pruning + `Page X of Y` / copyright footer stripping, and Page-1 SEBI stock-exchange cover-letter detection (harvesting fiscal `quarter` metadata and external URLs before pruning address boilerplate).
  - Multi-format speaker parser (`src/extractor/speaker_tagger.py`): supports all 3 speaker styles observed across our real NSE/BSE PDFs—(A) inline/hanging `Speaker: text` (`HDFCBANK`), (B) standalone `Speaker:` line (`TCS`, `ICICIBANK`), and (C) standalone colon-less speaker header blocks paired with `CORPORATE PARTICIPANTS` rosters and moderator Q&A handoff cues (`INFY`). Emits both structured `SpeakerSegment` items and tagged `[Role - Name]: ...` `clean_text`.
  - Primary extractor + OCR fallback (`src/extractor/pdf_parser.py`): `TranscriptExtractor` using `import pymupdf` (non-deprecated PyMuPDF 2.2 API), low character-density detection (`< 120` chars/page average) triggering `pytesseract` OCR via `page.get_pixmap(dpi=220)` + `Pillow` (zero `poppler` dependency), minimum word-count validation (`>= 200` words) catching 1-page link-only intimations (such as `MARUTI`), and `extract_and_update_filing()` async helper updating SQLite (`EXTRACTED` + backfilled `quarter`, or `FAILED` with `error_message`).
  - Standalone verification script (`scripts/test_extractor.py`) testing all real downloaded PDFs in `data/raw_transcripts/` (`TCS`, `HDFCBANK`, `ICICIBANK`, `INFY`, `MARUTI`) + deterministic synthetic-PDF unit test suite (`tests/test_extractor.py`).
- **Out of scope (for later phases):**
  - LLM prompt construction, context chunking, and Pydantic summary generation (Phase 3).
  - FastAPI endpoints and WebSocket streaming (Phase 4).
- **Defaults chosen:**
  - **PyMuPDF import:** Use modern `import pymupdf` instead of deprecated `import fitz` (eliminates PyMuPDF 2.2 `FutureWarning`).
  - **OCR density threshold:** Average `< 120` extractable characters per non-cover page triggers `pytesseract` rendering at `220 DPI`; `tesseract.exe` is resolved from `Settings.tesseract_cmd`, `PATH`, or standard Windows Tesseract install directories.
  - **Minimum transcript length:** `< 200` words after cover-letter stripping raises `InsufficientTranscriptError` (recording any discovered IR URL in the error message) so 1-page weblink intimations never enter Stage 3 summarization.

## Files to Create or Change
- `src/extractor/models.py` — `SpeakerRole`, `SpeakerSegment`, `ExtractedTranscript`, and typed `ExtractionError` subclasses.
- `src/extractor/cleaner.py` — `normalize_unicode()`, `is_exchange_cover_page()`, `detect_repeating_margin_lines()`, and `clean_pages_blocks()`.
- `src/extractor/speaker_tagger.py` — `extract_management_roster()`, `segment_speakers()`, and `format_tagged_transcript()`.
- `src/extractor/pdf_parser.py` — `TranscriptExtractor`, `extract_transcript()`, and async `extract_and_update_filing()`.
- `src/extractor/__init__.py` — Public package exports.
- `scripts/test_extractor.py` — Standalone CLI to run extraction across `data/raw_transcripts/*.pdf` and print page/word counts, detected quarter, speaker role breakdown, and sample cleaned turns.
- `tests/test_extractor.py` — Unit & integration tests with programmatically generated PyMuPDF fixtures (headers/footers/ligatures, all 3 speaker formats, scanned image-only OCR fallback, encrypted PDF, corrupted bytes, and 1-page link-only intimation + SQLite status transitions).

## Step-by-Step Implementation
1. **Step 1 (Models & Cleaner):** Implement `src/extractor/models.py` and `src/extractor/cleaner.py` with coordinate-aware margin stripping, cover-page pruning, and Unicode ligature normalization.
2. **Step 2 (Speaker Tagger):** Implement `src/extractor/speaker_tagger.py` supporting colon-delimited, hanging-indent, and roster/Q&A-handoff speaker headers across `Moderator`, `Management`, and `Analyst` roles.
3. **Step 3 (PDF Parser, OCR Fallback & SQLite Bridge):** Implement `src/extractor/pdf_parser.py` and `src/extractor/__init__.py`.
4. **Step 4 (Verification Suite & Real Concall Check):** Implement `tests/test_extractor.py` and `scripts/test_extractor.py`; verify with `pytest --cov=src`, `ruff`, and live execution against all 5 downloaded PDFs in `data/raw_transcripts/`.

## Edge Cases & Guardrails
- **Encrypted / Malformed PDFs:** `doc.is_encrypted` (when `doc.authenticate("") == 0`) or `pymupdf.FileDataError` raises `CorruptedOrEncryptedPdfError`; `extract_and_update_filing()` records `status='FAILED'` and `error_message` in SQLite without halting subsequent filings.
- **1-Page Weblink Intimations (Real `MARUTI` Edge Case):** NSE/BSE filings that only announce an external website link without attaching the transcript raise `InsufficientTranscriptError` (capturing `page.get_links()` URIs), preventing hallucinated summaries.
- **Zero Metric Loss:** Margin pruning only strips top/bottom `10%` bounding boxes that repeat across pages or match explicit page-number/copyright patterns—body paragraphs containing numbers (`₹`, `%`, `crore`, `bps`) are never removed.
- **Missing Host Tesseract Binary:** If a scanned image-only PDF requires OCR and `tesseract` is not installed, `OcrUnavailableError` surfaces a clear installation message rather than an opaque `FileNotFoundError`.

## Verification
Commands and concrete checks that must pass before setting `Status: done`:
1. `.\venv\Scripts\python.exe -m pytest tests/ -v --cov=src --cov-report=term-missing` — All Phase 0–2 unit tests pass with high coverage across `src/`.
2. `.\venv\Scripts\python.exe -m ruff check .; .\venv\Scripts\python.exe -m ruff format --check .` — Zero lint or formatting issues.
3. `.\venv\Scripts\python.exe scripts/test_extractor.py` — Cleanly extracts multi-thousand-word tagged transcripts and `Q2 FY27` metadata from `TCS` (29p), `HDFCBANK` (17p), `ICICIBANK` (42p), and `INFY` (48p), strips `Page X of Y` / copyright footers, and flags `MARUTI` (1p link-only letter) cleanly as `InsufficientTranscriptError`.

## Result
- **Outcome:** Stage 2 (PDF Text Extraction, Layout Cleaning, Speaker Segmentation & OCR Fallback) is complete and verified against synthetic unit fixtures and 6 real NSE/BSE concall PDFs (`HDFCBANK`, `ICICIBANK`, `INFY`, `MARUTI`, `RELIANCE`, `TCS`).
- **Files touched:** `src/extractor/__init__.py`, `src/extractor/models.py`, `src/extractor/cleaner.py`, `src/extractor/speaker_tagger.py`, `src/extractor/pdf_parser.py`, `scripts/test_extractor.py`, `tests/test_extractor.py`, `AGENT.md`.
- **Verification summary:** `pytest` passed (`14/14` tests in `9.79s`, `96%` statement coverage across `src/`); `ruff check .` and `ruff format --check .` passed across all 33 files; `scripts/test_extractor.py` extracted clean speaker-tagged transcripts across `HDFCBANK` (17p, 9,110 words, 78 turns), `ICICIBANK` (42p, 13,838 words, 138 turns), `INFY` (48p, 17,916 words, 124 turns), `RELIANCE` (29p, 16,246 words), and `TCS` (29p, 8,254 words, 104 turns), while cleanly rejecting `MARUTI`'s 1-page weblink notice (`InsufficientTranscriptError` with extracted IR URL).
