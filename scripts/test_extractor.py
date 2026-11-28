"""Standalone CLI verification for Phase 2 PDF extraction across downloaded concall PDFs."""

import sys
from collections import Counter
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.config import get_settings  # noqa: E402
from src.extractor import ExtractionError, TranscriptExtractor  # noqa: E402


def main() -> None:
    settings = get_settings()
    extractor = TranscriptExtractor(tesseract_cmd=settings.tesseract_cmd)
    pdf_files = sorted(settings.raw_transcripts_dir.glob("*.pdf"))

    if not pdf_files:
        print("No PDFs found in data/raw_transcripts/. Run scripts/test_watcher.py first.")
        return

    print(f"Verifying Stage 2 extraction across {len(pdf_files)} concall PDF(s):\n")
    for pdf_path in pdf_files:
        try:
            result = extractor.extract(pdf_path)
        except ExtractionError as exc:
            print(f"[REJECTED CLEANLY] {pdf_path.name}\n  Reason: {exc}\n")
            continue

        role_counts = Counter(seg.role.value for seg in result.segments)
        print(
            f"[EXTRACTED] {pdf_path.name}\n"
            f"  Pages: {result.page_count} | Words: {result.word_count:,} | "
            f"Quarter: {result.detected_quarter or 'N/A'} | OCR: {result.used_ocr}\n"
            f"  Management Roster ({len(result.management_roster)}): "
            f"{', '.join(result.management_roster[:6]) or 'Inferred from prepared remarks'}\n"
            f"  Speaker Turns ({len(result.segments)}): {dict(role_counts)}"
        )
        for sample_seg in result.segments[:3]:
            preview = sample_seg.text.replace("\n", " ")[:120]
            print(f"    -> [{sample_seg.role.value} - {sample_seg.speaker}]: {preview}...")
        print()


if __name__ == "__main__":
    main()
