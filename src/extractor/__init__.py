"""Stage 2: PDF text extraction, layout cleaning, speaker tagging, and OCR fallback."""

from src.extractor.cleaner import clean_pages_blocks, is_exchange_cover_page, normalize_unicode
from src.extractor.models import (
    CorruptedOrEncryptedPdfError,
    ExtractedTranscript,
    ExtractionError,
    InsufficientTranscriptError,
    OcrUnavailableError,
    SpeakerRole,
    SpeakerSegment,
)
from src.extractor.pdf_parser import (
    TranscriptExtractor,
    extract_and_update_filing,
    extract_transcript,
    resolve_tesseract_cmd,
)
from src.extractor.speaker_tagger import (
    extract_management_roster,
    format_tagged_transcript,
    segment_speakers,
)

__all__ = [
    "CorruptedOrEncryptedPdfError",
    "ExtractedTranscript",
    "ExtractionError",
    "InsufficientTranscriptError",
    "OcrUnavailableError",
    "SpeakerRole",
    "SpeakerSegment",
    "TranscriptExtractor",
    "clean_pages_blocks",
    "extract_and_update_filing",
    "extract_management_roster",
    "extract_transcript",
    "format_tagged_transcript",
    "is_exchange_cover_page",
    "normalize_unicode",
    "resolve_tesseract_cmd",
    "segment_speakers",
]
