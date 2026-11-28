"""Data models and domain exceptions for Stage 2 PDF transcript extraction."""

from enum import StrEnum

from pydantic import BaseModel, ConfigDict


class ExtractionError(RuntimeError):
    """Base error for Stage 2 PDF extraction failures."""


class CorruptedOrEncryptedPdfError(ExtractionError):
    """Raised when a PDF is missing, malformed, zero-page, or password-protected."""


class InsufficientTranscriptError(ExtractionError):
    """Raised when a filing PDF lacks actual concall dialogue (e.g. 1-page weblink notice)."""


class OcrUnavailableError(ExtractionError):
    """Raised when a scanned image-only PDF requires OCR but Tesseract is not installed."""


class SpeakerRole(StrEnum):
    """Normalized speaker categories in an earnings call transcript."""

    MODERATOR = "Moderator"
    MANAGEMENT = "Management"
    ANALYST = "Analyst"
    SPEAKER = "Speaker"


class RawPageBlock(BaseModel):
    """Single text bounding-box block extracted from a PDF page."""

    model_config = ConfigDict(frozen=True)

    x0: float
    y0: float
    x1: float
    y1: float
    text: str


class RawPageData(BaseModel):
    """Raw coordinate blocks and embedded URI links for one PDF page."""

    model_config = ConfigDict(frozen=True)

    page_number: int
    width: float
    height: float
    blocks: tuple[RawPageBlock, ...]
    links: tuple[str, ...] = ()


class SpeakerSegment(BaseModel):
    """Contiguous dialogue turn attributed to a specific speaker and role."""

    model_config = ConfigDict(frozen=True)

    role: SpeakerRole
    speaker: str
    text: str
    start_page: int


class ExtractedTranscript(BaseModel):
    """Cleaned, speaker-segmented concall transcript output from Stage 2."""

    model_config = ConfigDict(frozen=True)

    pdf_path: str
    page_count: int
    used_ocr: bool
    detected_quarter: str
    management_roster: tuple[str, ...]
    clean_text: str
    segments: tuple[SpeakerSegment, ...]
    word_count: int
    char_count: int
