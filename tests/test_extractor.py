"""Unit and integration tests for Phase 2 PDF Extraction, Cleaning, Speaker Tagging & OCR."""

from pathlib import Path

import pymupdf
import pytest
from PIL import Image

from src.extractor import (
    CorruptedOrEncryptedPdfError,
    InsufficientTranscriptError,
    OcrUnavailableError,
    SpeakerRole,
    TranscriptExtractor,
    extract_and_update_filing,
    extract_transcript,
    normalize_unicode,
    resolve_tesseract_cmd,
)
from src.extractor.cleaner import sort_page_blocks
from src.extractor.models import RawPageBlock, RawPageData
from src.storage.db import get_filing, init_db, insert_filing


def _build_synthetic_concall_pdf(dest: Path) -> Path:
    """Create a realistic 5-page concall PDF with cover letter, headers, footers, and Q&A."""
    doc = pymupdf.open()

    # Page 1: Stock exchange cover letter (should be pruned while harvesting Q2 FY27)
    p1 = doc.new_page(width=595, height=842)
    p1.insert_text(
        (72, 100),
        "BSE Limited\nNational Stock Exchange of India Limited\nDear Sir/Madam,\n"
        "Sub: Transcript of Q2 FY27 earnings call held on October 15, 2026.",
    )

    body_pages = [
        (
            "CORPORATE PARTICIPANTS:\nRohan Mehta - Chief Executive Officer\n"
            "Anita Rao - Chief Financial Officer\n\n"
            "Certain statements in this release concerning future prospects "
            "are forward-looking.\n\n"
            "Moderator:\nLadies and gentlemen, good day and welcome to the Q2 FY27 Earnings Call.\n"
            "Rohan Mehta:\nThank you. Revenue grew 18.4% year-on-year to INR 4,250 crore with "
            "specific strength across enterprise digital deals and reflects disciplined execution. "
            + ("Strong operating momentum continued across verticals. " * 15)
        ),
        (
            "Anita Rao:\nOperating margin expanded by 120 bps quarter-on-quarter to 24.6%, "
            "and free cash flow conversion stood at 92% of net profit. "
            + ("Balance sheet liquidity remained robust during the quarter. " * 18)
        ),
        (
            "Moderator:\nWe will now begin the question-and-answer session. "
            "The first question is from Vikram Desai from Axis Capital.\n"
            "Vikram Desai\nThank you. Could you explain the margin trajectory for H2 and "
            "whether wage hikes will impact Q3 margins?\n"
            "Anita Rao\nWage increments take effect in Q3 with an estimated 70 bps headwind, "
            "partially offset by utilization gains. "
            + ("Deal pipeline visibility remains healthy across North America and Europe. " * 14)
        ),
        (
            "Moderator:\nThe next question is from Priya Nair from Kotak Securities.\n"
            "Priya Nair:\nHow is BFSI client spending trending?\n"
            "Rohan Mehta:\nBFSI grew 14.2% YoY and discretionary projects are recovering steadily. "
            + ("Thank you all for joining the call today. " * 14)
        ),
    ]

    for idx, content in enumerate(body_pages, start=1):
        page = doc.new_page(width=595, height=842)
        # Repeating top header and bottom page number footer
        page.insert_text((72, 42), "Acme Tech Limited | October 15, 2026")
        page.insert_textbox(pymupdf.Rect(72, 100, 523, 760), content, fontsize=10)
        page.insert_text((72, 805), f"Page {idx} of 4")

    doc.save(str(dest))
    doc.close()
    return dest


def test_unicode_ligatures_and_two_column_sorting() -> None:
    """Ligatures (`ﬁ`/`ﬂ`) normalize cleanly and genuine 2-column blocks read column-first."""
    cleaned = normalize_unicode("speciﬁc cash ﬂow in ₹1,200 crore quarter-\non-quarter")
    assert "specific cash flow" in cleaned
    assert "₹1,200 crore" in cleaned
    assert "quarter-on-quarter" in cleaned

    blocks = (
        RawPageBlock(x0=60, y0=100, x1=250, y1=180, text="Left 1"),
        RawPageBlock(x0=320, y0=100, x1=520, y1=180, text="Right 1"),
        RawPageBlock(x0=60, y0=200, x1=250, y1=280, text="Left 2"),
        RawPageBlock(x0=320, y0=200, x1=520, y1=280, text="Right 2"),
        RawPageBlock(x0=60, y0=300, x1=250, y1=380, text="Left 3"),
        RawPageBlock(x0=320, y0=300, x1=520, y1=380, text="Right 3"),
        RawPageBlock(x0=60, y0=420, x1=250, y1=520, text="Left 4"),
        RawPageBlock(x0=320, y0=420, x1=520, y1=520, text="Right 4"),
    )
    page = RawPageData(page_number=1, width=600, height=800, blocks=blocks)
    ordered = [b.text for b in sort_page_blocks(page)]
    assert ordered == [
        "Left 1",
        "Left 2",
        "Left 3",
        "Left 4",
        "Right 1",
        "Right 2",
        "Right 3",
        "Right 4",
    ]


def test_extract_synthetic_concall_strips_headers_and_tags_roles(tmp_path: Path) -> None:
    """Full extraction strips cover/headers/footers, fixes ligatures, and classifies speakers."""
    pdf_path = _build_synthetic_concall_pdf(tmp_path / "acme_q2.pdf")
    result = extract_transcript(pdf_path, min_words=100)

    assert result.page_count == 5
    assert result.used_ocr is False
    assert result.detected_quarter == "Q2 FY27"
    assert "Rohan Mehta" in result.management_roster
    assert "Anita Rao" in result.management_roster

    # Cover letter, repeating header, and `Page X of 4` footers must be stripped
    assert "BSE Limited" not in result.clean_text
    assert "Acme Tech Limited | October 15, 2026" not in result.clean_text
    assert "Page 1 of 4" not in result.clean_text
    assert "specific" in result.clean_text
    assert "cash flow" in result.clean_text
    assert "INR 4,250 crore" in result.clean_text

    roles_by_speaker = {seg.speaker: seg.role for seg in result.segments}
    assert roles_by_speaker["Moderator"] == SpeakerRole.MODERATOR
    assert roles_by_speaker["Rohan Mehta"] == SpeakerRole.MANAGEMENT
    assert roles_by_speaker["Anita Rao"] == SpeakerRole.MANAGEMENT
    assert roles_by_speaker["Vikram Desai"] == SpeakerRole.ANALYST
    assert roles_by_speaker["Priya Nair"] == SpeakerRole.ANALYST


def test_scanned_pdf_triggers_ocr_fallback_and_handles_missing_tesseract(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Image-only PDF triggers OCR fallback cleanly, or raises OcrUnavailableError if absent."""
    scanned_pdf = tmp_path / "scanned.pdf"
    doc = pymupdf.open()
    for _ in range(2):
        doc.new_page(width=595, height=842)
    doc.save(str(scanned_pdf))
    doc.close()

    def fake_ocr(_: Image.Image) -> str:
        return (
            "Moderator: Welcome to the Q3 FY27 earnings conference call.\n\n"
            "Management: Revenue stood at ₹1,980 crore, up 12% YoY with EBITDA margin at 19.5%. "
            + ("Operational efficiency improved across plants. " * 25)
        )

    extractor = TranscriptExtractor(min_words=50, ocr_page_fn=fake_ocr)
    ocr_result = extractor.extract(scanned_pdf)
    assert ocr_result.used_ocr is True
    assert ocr_result.detected_quarter == "Q3 FY27"
    assert "₹1,980 crore" in ocr_result.clean_text

    # When no custom OCR fn is injected and tesseract is absent, raise OcrUnavailableError
    monkeypatch.setattr("src.extractor.pdf_parser.resolve_tesseract_cmd", lambda _="": None)
    no_tess_extractor = TranscriptExtractor(min_words=50)
    with pytest.raises(OcrUnavailableError, match="Tesseract OCR binary"):
        no_tess_extractor.extract(scanned_pdf)

    # Verify resolve_tesseract_cmd handles explicit file paths
    fake_bin = tmp_path / "tesseract.exe"
    fake_bin.write_bytes(b"stub")
    assert resolve_tesseract_cmd(str(fake_bin)) == str(fake_bin)


async def test_error_isolation_encrypted_corrupt_and_link_only_pdfs(tmp_path: Path) -> None:
    """Malformed, password-protected, and 1-page link-only PDFs mark FAILED in SQLite cleanly."""
    db_path = tmp_path / "pipeline.db"
    await init_db(db_path)

    # 1. Missing file
    with pytest.raises(CorruptedOrEncryptedPdfError, match="does not exist"):
        extract_transcript(tmp_path / "missing.pdf")

    # 2. Corrupted bytes
    corrupt_pdf = tmp_path / "corrupt.pdf"
    corrupt_pdf.write_bytes(b"%PDF-1.7 broken bytes")
    with pytest.raises(CorruptedOrEncryptedPdfError):
        extract_transcript(corrupt_pdf)

    # 3. Password-protected PDF
    encrypted_pdf = tmp_path / "secret.pdf"
    enc_doc = pymupdf.open()
    enc_page = enc_doc.new_page()
    enc_page.insert_text((72, 100), "Confidential transcript")
    enc_doc.save(
        str(encrypted_pdf),
        encryption=pymupdf.PDF_ENCRYPT_AES_256,
        owner_pw="owner123",
        user_pw="secret123",
    )
    enc_doc.close()

    await insert_filing(
        db_path,
        filing_id="enc-1",
        company_name="Encrypted Corp",
        call_date="2026-10-20",
        source="NSE",
        source_url="https://example.com/enc.pdf",
    )
    res_enc = await extract_and_update_filing(db_path, "enc-1", encrypted_pdf)
    assert res_enc is None
    row_enc = await get_filing(db_path, "enc-1")
    assert row_enc is not None
    assert row_enc["status"] == "FAILED"
    assert "Password-protected" in row_enc["error_message"]

    # 4. 1-page link-only exchange intimation (like Maruti Suzuki)
    link_pdf = tmp_path / "link_only.pdf"
    link_doc = pymupdf.open()
    lp = link_doc.new_page()
    lp.insert_text(
        (72, 100),
        "Dear Sir, Transcript of investors call is uploaded at https://example.com/ir/transcript",
    )
    link_doc.save(str(link_pdf))
    link_doc.close()

    with pytest.raises(InsufficientTranscriptError, match="https://example.com/ir/transcript"):
        extract_transcript(link_pdf)

    # 5. Valid PDF updates status to EXTRACTED and backfills quarter in SQLite
    valid_pdf = _build_synthetic_concall_pdf(tmp_path / "valid.pdf")
    await insert_filing(
        db_path,
        filing_id="valid-1",
        company_name="Acme Tech Limited",
        call_date="2026-10-15",
        source="NSE",
        source_url="https://example.com/valid.pdf",
    )
    ok_res = await extract_and_update_filing(
        db_path,
        "valid-1",
        valid_pdf,
        extractor=TranscriptExtractor(min_words=100),
    )
    assert ok_res is not None
    row_ok = await get_filing(db_path, "valid-1")
    assert row_ok is not None
    assert row_ok["status"] == "EXTRACTED"
    assert row_ok["quarter"] == "Q2 FY27"
