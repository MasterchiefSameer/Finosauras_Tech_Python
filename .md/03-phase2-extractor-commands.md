# 03 — Phase 2 (PDF Extraction & Normalization) Commands

Run all commands below from your project root (`f:\Web_D\Projects\Finosauras Tasks`) in Windows PowerShell using the virtual environment interpreter (`.\venv\Scripts\python.exe`).

---

## 1. Run Phase 2 PDF Extractor on Real Downloaded Concalls

Runs `scripts/test_extractor.py` across all PDFs currently stored in `data/raw_transcripts/` (such as `HDFCBANK`, `ICICIBANK`, `INFY`, `MARUTI`, `RELIANCE`, `TCS`):

```powershell
.\venv\Scripts\python.exe scripts/test_extractor.py
```

- **Expected output:**
  - Page count, cleaned word count, detected quarter, and whether OCR fallback was used (`OCR: True/False`).
  - Extracted Management Roster and segmented speaker turn counts (`Moderator`, `Management`, `Analyst`) with sample dialogue previews.
  - `[REJECTED CLEANLY]` for short link-only intimation/cover letters (`< 200` words) so Stage 3 never summarizes empty notices.

---

## 2. Preview Cleaned Text of a Single Specific PDF

Print the first 1,500 characters of cleaned, header/footer-stripped transcript text for a specific company (change `tcs-*.pdf` to `infy-*.pdf`, `hdfcbank-*.pdf`, `maruti-*.pdf`, etc.):

```powershell
.\venv\Scripts\python.exe -c "from pathlib import Path; from src.extractor import TranscriptExtractor; r = TranscriptExtractor().extract(next(Path('data/raw_transcripts').glob('tcs-*.pdf'))); print(r.cleaned_text[:1500])"
```

Inspect individual speaker segments of a transcript:

```powershell
.\venv\Scripts\python.exe -c "from pathlib import Path; from src.extractor import TranscriptExtractor; r = TranscriptExtractor().extract(next(Path('data/raw_transcripts').glob('tcs-*.pdf'))); [print(f'[{s.role.value}] {s.speaker}: {s.text[:120]}...\n') for s in r.segments[:5]]"
```

---

## 3. Run Phase 2 Unit Tests & Full Coverage Suite

### Run Only Phase 2 Extractor Tests
```powershell
.\venv\Scripts\python.exe -m pytest tests/test_extractor.py -v
```

### Run All Tests (Phases 0–2) with Line-by-Line Coverage
```powershell
.\venv\Scripts\python.exe -m pytest tests/ -v --cov=src
```

---

## 4. Check Linting & Formatting (`ruff`)

```powershell
.\venv\Scripts\python.exe -m ruff check .; .\venv\Scripts\python.exe -m ruff format --check .
```

---

## 5. End-to-End Stage 1 + Stage 2 Pipeline Smoke Check

Download fresh concall filings from NSE/BSE first and immediately run Stage 2 PDF extraction across all downloaded files:

```powershell
.\venv\Scripts\python.exe scripts/test_watcher.py --max-downloads 5; .\venv\Scripts\python.exe scripts/test_extractor.py
```

---

## Before Starting Phase 3 (AI Summarizer & Schemas)

Ensure your free LLM API key is pasted inside `.env` (line 10):

```ini
GEMINI_API_KEY=your_key_here
```


---


## Chat Reply Reference (Recorded Phase 2 Commands Reply from Agent)

> *The section below is the exact chat reply listing the Phase 2 run & verification commands.*

Run these PowerShell commands from your project root (`f:\Web_D\Projects\Finosauras Tasks`):

### 1. Run Phase 2 PDF Extractor on Real Downloaded Concalls
Runs `scripts/test_extractor.py` across all 6 PDFs currently in `data/raw_transcripts/` (`HDFCBANK`, `ICICIBANK`, `INFY`, `MARUTI`, `RELIANCE`, `TCS`):

```powershell
.\venv\Scripts\python.exe scripts/test_extractor.py
```
* **What you'll see:** Page count, word count, detected quarter, management roster, segmented speaker turns (`Moderator`, `Management`, `Analyst`), sample dialogue previews, and `[REJECTED CLEANLY]` for any short link-only intimation letters.

---

### 2. Inspect Cleaned Text of a Specific PDF (Optional Preview)
To print the first 1,500 characters of cleaned, header/footer-stripped text from a specific transcript (e.g., `tcs`):

```powershell
.\venv\Scripts\python.exe -c "from pathlib import Path; from src.extractor import TranscriptExtractor; r = TranscriptExtractor().extract(next(Path('data/raw_transcripts').glob('tcs-*.pdf'))); print(r.cleaned_text[:1500])"
```

---

### 3. Run Phase 2 Unit Tests (or Full Suite + Coverage)

**Only Phase 2 extractor tests (`tests/test_extractor.py`):**
```powershell
.\venv\Scripts\python.exe -m pytest tests/test_extractor.py -v
```

**All tests across Phases 0–2 with code coverage:**
```powershell
.\venv\Scripts\python.exe -m pytest tests/ -v --cov=src
```

---

### 4. Verify Linting & Formatting (`ruff`)
```powershell
.\venv\Scripts\python.exe -m ruff check .; .\venv\Scripts\python.exe -m ruff format --check .
```

---

### 5. Fetch More Filings Before Extracting (Optional)
If you want Stage 1 (`scripts/test_watcher.py`) to pull additional PDFs from NSE/BSE first and then extract them in one go:

```powershell
.\venv\Scripts\python.exe scripts/test_watcher.py --max-downloads 5; .\venv\Scripts\python.exe scripts/test_extractor.py
```

---

Once everything looks good, remember to make sure `GEMINI_API_KEY=` is filled in inside `.env` before kicking off **Phase 3 (AI Summary & Schemas)**!

### `.md/` Reference Shelf Index
- `01-ai-skills-and-plugins.md` — Skills & plugins mapped by phase
- `02-code-verification-and-health-checks.md` — General diagnostic & health check guide
- `03-phase2-extractor-commands.md` — Stage 2 PDF extraction, cleaned-text preview, speaker-turn inspection, and test commands
