"""Stage 2 PyMuPDF parser with OCR fallback and async SQLite lifecycle bridge."""

import asyncio
import logging
import re
import shutil
from collections.abc import Callable
from pathlib import Path

import pymupdf
import pytesseract
from PIL import Image

from src.extractor.cleaner import clean_pages_blocks, normalize_unicode
from src.extractor.models import (
    CorruptedOrEncryptedPdfError,
    ExtractedTranscript,
    ExtractionError,
    InsufficientTranscriptError,
    OcrUnavailableError,
    RawPageBlock,
    RawPageData,
)
from src.extractor.speaker_tagger import (
    extract_management_roster,
    format_tagged_transcript,
    segment_speakers,
)
from src.storage.db import FilingStatus, update_filing_status
from src.watcher.models import extract_quarter_label

logger = logging.getLogger(__name__)

_URL_TEXT_RE = re.compile(r"https?://[^\s<>\"')]+", re.IGNORECASE)

_WINDOWS_TESSERACT_CANDIDATES: tuple[Path, ...] = (
    Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe"),
    Path.home() / "AppData" / "Local" / "Programs" / "Tesseract-OCR" / "tesseract.exe",
)


def resolve_tesseract_cmd(configured_cmd: str = "") -> str | None:
    """Locate the `tesseract` binary from `.env`, system `PATH`, or common Windows paths."""
    if configured_cmd.strip():
        candidate = Path(configured_cmd.strip())
        if candidate.is_file():
            return str(candidate)
        found_cfg = shutil.which(configured_cmd.strip())
        if found_cfg:
            return found_cfg

    on_path = shutil.which("tesseract")
    if on_path:
        return on_path

    for win_path in _WINDOWS_TESSERACT_CANDIDATES:
        if win_path.is_file():
            return str(win_path)

    return None


class TranscriptExtractor:
    """Extracts clean, speaker-tagged text from concall PDFs with `pytesseract` OCR fallback."""

    def __init__(
        self,
        *,
        tesseract_cmd: str = "",
        min_chars_per_page: int = 120,
        min_words: int = 200,
        ocr_dpi: int = 220,
        ocr_page_fn: Callable[[Image.Image], str] | None = None,
    ) -> None:
        self.tesseract_cmd = tesseract_cmd
        self.min_chars_per_page = min_chars_per_page
        self.min_words = min_words
        self.ocr_dpi = ocr_dpi
        self._ocr_page_fn = ocr_page_fn

    def _extract_raw_pages(self, doc: pymupdf.Document) -> list[RawPageData]:
        pages: list[RawPageData] = []
        for idx in range(len(doc)):
            page = doc[idx]
            rect = page.rect
            blocks: list[RawPageBlock] = []
            for raw_block in page.get_text("blocks"):
                x0, y0, x1, y1, text, *_ = raw_block
                block_type = raw_block[6] if len(raw_block) > 6 else 0
                if block_type == 0 and isinstance(text, str) and text.strip():
                    blocks.append(
                        RawPageBlock(
                            x0=float(x0),
                            y0=float(y0),
                            x1=float(x1),
                            y1=float(y1),
                            text=text,
                        )
                    )

            links = tuple(
                str(lnk["uri"])
                for lnk in page.get_links()
                if isinstance(lnk, dict) and lnk.get("uri")
            )
            pages.append(
                RawPageData(
                    page_number=idx + 1,
                    width=float(rect.width),
                    height=float(rect.height),
                    blocks=tuple(blocks),
                    links=links,
                )
            )
        return pages

    def _needs_ocr(self, doc: pymupdf.Document, raw_pages: list[RawPageData]) -> bool:
        if not raw_pages:
            return False
        sample_pages = raw_pages[1:] if len(raw_pages) > 1 else raw_pages
        total_chars = sum(
            len("".join(b.text.split())) for page in sample_pages for b in page.blocks
        )
        if total_chars == 0:
            return True
        avg_chars = total_chars / len(sample_pages)
        if avg_chars >= self.min_chars_per_page:
            return False
        return any(len(doc[idx].get_images()) > 0 for idx in range(len(doc)))

    def _run_ocr_on_low_density_pages(
        self,
        doc: pymupdf.Document,
        raw_pages: list[RawPageData],
    ) -> list[RawPageData]:
        ocr_fn = self._ocr_page_fn
        if ocr_fn is None:
            resolved = resolve_tesseract_cmd(self.tesseract_cmd)
            if resolved is None:
                raise OcrUnavailableError(
                    "Scanned/image-only PDF detected, but Tesseract OCR binary is not installed. "
                    "Install Tesseract or set TESSERACT_CMD in .env."
                )
            pytesseract.pytesseract.tesseract_cmd = resolved
            ocr_fn = pytesseract.image_to_string

        upgraded: list[RawPageData] = []
        for idx, raw_page in enumerate(raw_pages):
            char_count = sum(len("".join(b.text.split())) for b in raw_page.blocks)
            if char_count >= self.min_chars_per_page:
                upgraded.append(raw_page)
                continue

            page = doc[idx]
            pix = page.get_pixmap(dpi=self.ocr_dpi, alpha=False)
            img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
            try:
                ocr_text = ocr_fn(img)
            except pytesseract.TesseractError as exc:
                raise OcrUnavailableError(f"Tesseract OCR failed on page {idx + 1}: {exc}") from exc

            ocr_blocks: list[RawPageBlock] = []
            for p_idx, chunk in enumerate(re.split(r"\n\s*\n", ocr_text)):
                stripped = chunk.strip()
                if stripped:
                    y_pos = raw_page.height * 0.15 + (p_idx * 14.0)
                    ocr_blocks.append(
                        RawPageBlock(
                            x0=72.0,
                            y0=min(y_pos, raw_page.height * 0.85),
                            x1=max(raw_page.width - 72.0, 200.0),
                            y1=min(y_pos + 12.0, raw_page.height * 0.88),
                            text=stripped,
                        )
                    )

            upgraded.append(
                RawPageData(
                    page_number=raw_page.page_number,
                    width=raw_page.width,
                    height=raw_page.height,
                    blocks=tuple(ocr_blocks),
                    links=raw_page.links,
                )
            )
        return upgraded

    def extract(self, pdf_path: Path | str) -> ExtractedTranscript:
        """Parse, clean, and speaker-segment a concall PDF synchronously."""
        path = Path(pdf_path)
        if not path.is_file():
            raise CorruptedOrEncryptedPdfError(f"PDF file does not exist: {path}")

        try:
            doc = pymupdf.open(str(path))
        except Exception as exc:
            raise CorruptedOrEncryptedPdfError(
                f"Malformed or unreadable PDF {path.name}: {exc}"
            ) from exc

        try:
            if doc.is_encrypted and not doc.authenticate(""):
                raise CorruptedOrEncryptedPdfError(f"Password-protected PDF: {path.name}")
            page_count = len(doc)
            if page_count == 0:
                raise CorruptedOrEncryptedPdfError(f"Zero-page PDF: {path.name}")

            raw_pages = self._extract_raw_pages(doc)
            used_ocr = False
            if self._needs_ocr(doc, raw_pages):
                logger.info("Low character density in %s; running OCR fallback", path.name)
                raw_pages = self._run_ocr_on_low_density_pages(doc, raw_pages)
                used_ocr = True
        finally:
            doc.close()

        opening_raw_text = normalize_unicode(
            "\n".join(b.text for p in raw_pages[:3] for b in p.blocks)
        )
        detected_quarter = extract_quarter_label(opening_raw_text)

        external_urls: list[str] = [
            uri for p in raw_pages[:2] for uri in p.links if uri.startswith(("http://", "https://"))
        ]
        if not external_urls:
            external_urls = _URL_TEXT_RE.findall(opening_raw_text)

        cleaned_pages = clean_pages_blocks(raw_pages)
        roster = extract_management_roster(cleaned_pages)
        segments = segment_speakers(cleaned_pages, roster)
        clean_text = format_tagged_transcript(segments)
        word_count = len(clean_text.split())

        if word_count < self.min_words:
            url_hint = f" (external link: {external_urls[0]})" if external_urls else ""
            raise InsufficientTranscriptError(
                f"Insufficient concall transcript content in {path.name}: "
                f"only {word_count} words across {page_count} page(s){url_hint}"
            )

        return ExtractedTranscript(
            pdf_path=str(path),
            page_count=page_count,
            used_ocr=used_ocr,
            detected_quarter=detected_quarter,
            management_roster=roster,
            clean_text=clean_text,
            segments=segments,
            word_count=word_count,
            char_count=len(clean_text),
        )


def extract_transcript(
    pdf_path: Path | str,
    *,
    tesseract_cmd: str = "",
    min_words: int = 200,
) -> ExtractedTranscript:
    """Convenience wrapper to extract a single concall PDF."""
    extractor = TranscriptExtractor(tesseract_cmd=tesseract_cmd, min_words=min_words)
    return extractor.extract(pdf_path)


async def extract_and_update_filing(
    db_path: Path | str,
    filing_id: str,
    pdf_path: Path | str,
    *,
    extractor: TranscriptExtractor | None = None,
) -> ExtractedTranscript | None:
    """Run Stage 2 extraction in a worker thread and persist `EXTRACTED` or `FAILED` in SQLite."""
    active_extractor = extractor or TranscriptExtractor()
    try:
        transcript = await asyncio.to_thread(active_extractor.extract, pdf_path)
    except ExtractionError as exc:
        logger.warning("Extraction failed for %s (%s): %s", filing_id, pdf_path, exc)
        await update_filing_status(
            db_path,
            filing_id,
            FilingStatus.FAILED,
            error_message=str(exc),
        )
        return None

    await update_filing_status(
        db_path,
        filing_id,
        FilingStatus.EXTRACTED,
        pdf_path=str(pdf_path),
        quarter=transcript.detected_quarter or None,
    )
    return transcript
