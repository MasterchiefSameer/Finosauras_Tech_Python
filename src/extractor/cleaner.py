"""Coordinate-aware PDF layout cleaner, margin stripper, and cover-page pruner."""

import re
import unicodedata
from collections import Counter
from collections.abc import Sequence

from src.extractor.models import RawPageBlock, RawPageData

_MARGIN_RATIO = 0.105

_PAGE_NUMBER_RE = re.compile(
    r"^(?:page\s+\d+\s*(?:of|/)\s*\d+|\d{1,3}|external\s+document.*\d*)$",
    re.IGNORECASE,
)

_EXCHANGE_COVER_EXCHANGES_RE = re.compile(
    r"(?:bse\s+limited|national\s+stock\s+exchange|to\s+all\s+stock\s+exchanges|scrip\s+code)",
    re.IGNORECASE,
)
_EXCHANGE_COVER_SALUTATION_RE = re.compile(
    r"(?:dear\s+sir|dear\s+madam|\bsub\s*:|\bsubject\s*:|regulation\s+30)",
    re.IGNORECASE,
)
_TRANSCRIPT_START_CUE_RE = re.compile(
    r"(?:moderator\s*:|ladies\s+and\s+gentlemen|corporate\s+participants)",
    re.IGNORECASE,
)

_SAFE_HARBOR_BOILERPLATE_RE = re.compile(
    r"^certain\s+(?:statements|definitions)\s+in\s+this\s+(?:release|document|call)\b",
    re.IGNORECASE,
)

_INLINE_SPEAKER_LINE_RE = re.compile(r"^[A-Z][A-Za-z .,'()\-]{1,50}:(?:\s+.*)?$")
_ROSTER_TITLE_LINE_RE = re.compile(
    r"\b(?:chief\s+executive|chief\s+financial|chief\s+operating|managing\s+director|"
    r"executive\s+director|ceo|cfo|coo|vice\s+president|company\s+secretary)\b",
    re.IGNORECASE,
)


def _is_colonless_name_line(line: str) -> bool:
    """Return True for standalone Title-Case speaker header lines without punctuation."""
    if any(ch in line for ch in ".,;?!:0123456789"):
        return False
    words = line.split()
    return 2 <= len(words) <= 4 and all(w[0].isupper() for w in words)


def _is_standalone_header_line(line: str) -> bool:
    """Return True if a line inside a multi-line block starts a new speaker/roster entry."""
    return bool(
        _INLINE_SPEAKER_LINE_RE.match(line)
        or _ROSTER_TITLE_LINE_RE.search(line)
        or _is_colonless_name_line(line)
    )


_UNICODE_REPLACEMENTS = str.maketrans(
    {
        "\u201c": '"',
        "\u201d": '"',
        "\u2018": "'",
        "\u2019": "'",
        "\u2013": "-",
        "\u2014": "-",
        "\u00a0": " ",
        "\u200b": "",
        "\ufeff": "",
    }
)


def normalize_unicode(text: str) -> str:
    """Normalize PDF ligatures (`ﬁ` -> `fi`), smart punctuation, and hyphenated line breaks."""
    # Preserve ₹ (\u20b9) while decomposing compatibility ligatures via NFKC
    normalized = unicodedata.normalize("NFKC", text).translate(_UNICODE_REPLACEMENTS)
    # Rejoin words split across lines with a trailing hyphen (e.g. `quarter-\non-quarter`)
    normalized = re.sub(r"([A-Za-z])-\s*\n\s*([A-Za-z])", r"\1-\2", normalized)
    normalized = re.sub(r"[ \t]+", " ", normalized)
    return normalized.strip()


def _canonical_margin_key(line: str) -> str:
    collapsed = re.sub(r"\d+", "#", line.lower().strip())
    return re.sub(r"\s+", " ", collapsed)


def _is_in_vertical_margin(block: RawPageBlock, page_height: float) -> bool:
    if page_height <= 0:
        return False
    top_limit = page_height * _MARGIN_RATIO
    bottom_limit = page_height * (1.0 - _MARGIN_RATIO)
    return block.y1 <= top_limit or block.y0 >= bottom_limit


def is_exchange_cover_page(page: RawPageData, total_pages: int) -> bool:
    """Detect Page 1-2 SEBI stock-exchange cover letters preceding the transcript."""
    if total_pages < 3 or page.page_number > 2:
        return False

    raw_text = "\n".join(b.text for b in page.blocks)
    if _TRANSCRIPT_START_CUE_RE.search(raw_text):
        return False

    return bool(
        _EXCHANGE_COVER_EXCHANGES_RE.search(raw_text)
        and _EXCHANGE_COVER_SALUTATION_RE.search(raw_text)
    )


def detect_repeating_margin_keys(pages: Sequence[RawPageData], *, min_pages: int = 3) -> set[str]:
    """Identify top/bottom margin lines repeating across `>= min_pages` pages."""
    per_page_keys: Counter[str] = Counter()
    threshold = min(min_pages, max(2, len(pages) // 2))

    for page in pages:
        seen_on_page: set[str] = set()
        for block in page.blocks:
            if not _is_in_vertical_margin(block, page.height):
                continue
            for raw_line in normalize_unicode(block.text).splitlines():
                line = raw_line.strip()
                if len(line) >= 3:
                    seen_on_page.add(_canonical_margin_key(line))
        for key in seen_on_page:
            per_page_keys[key] += 1

    return {key for key, count in per_page_keys.items() if count >= threshold}


def sort_page_blocks(page: RawPageData) -> list[RawPageBlock]:
    """Order blocks in natural reading order, supporting 2-column and Chorus Call layouts."""
    non_empty = [b for b in page.blocks if b.text and b.text.strip()]
    if len(non_empty) <= 1 or page.width <= 0 or page.height <= 0:
        return non_empty

    mid_x = page.width * 0.5
    left_col = [b for b in non_empty if b.x1 <= mid_x * 1.04]
    right_col = [b for b in non_empty if b.x0 >= mid_x * 0.96]
    spanning = [b for b in non_empty if b not in left_col and b not in right_col]

    # Genuine two-column page: wide vertical spread in both halves and minimal spanning blocks
    if len(left_col) >= 4 and len(right_col) >= 4 and len(spanning) <= max(2, len(non_empty) // 6):
        left_span = max(b.y1 for b in left_col) - min(b.y0 for b in left_col)
        right_span = max(b.y1 for b in right_col) - min(b.y0 for b in right_col)
        if left_span > page.height * 0.35 and right_span > page.height * 0.35:
            top_spanning = sorted(
                [b for b in spanning if b.y0 < page.height * 0.25],
                key=lambda b: (round(b.y0 / 6.0), b.x0),
            )
            bottom_spanning = sorted(
                [b for b in spanning if b.y0 >= page.height * 0.25],
                key=lambda b: (round(b.y0 / 6.0), b.x0),
            )
            return [
                *top_spanning,
                *sorted(left_col, key=lambda b: (round(b.y0 / 6.0), b.x0)),
                *sorted(right_col, key=lambda b: (round(b.y0 / 6.0), b.x0)),
                *bottom_spanning,
            ]

    return sorted(non_empty, key=lambda b: (round(b.y0 / 6.0), b.x0))


def clean_pages_blocks(pages: Sequence[RawPageData]) -> list[tuple[int, list[str]]]:
    """Strip cover letters, repeating headers/footers, and page numbers from raw PDF pages."""
    total_pages = len(pages)
    content_pages = [p for p in pages if not is_exchange_cover_page(p, total_pages)]
    repeating_keys = detect_repeating_margin_keys(content_pages)

    cleaned_pages: list[tuple[int, list[str]]] = []
    for page in content_pages:
        ordered_blocks = sort_page_blocks(page)
        paragraphs: list[str] = []

        for block in ordered_blocks:
            in_margin = _is_in_vertical_margin(block, page.height)
            kept_lines: list[str] = []

            for raw_line in normalize_unicode(block.text).splitlines():
                line = raw_line.strip()
                if not line:
                    continue
                if _PAGE_NUMBER_RE.match(line):
                    continue
                if in_margin and _canonical_margin_key(line) in repeating_keys:
                    continue
                kept_lines.append(line)

            if not kept_lines:
                continue

            # Split multi-line blocks on speaker boundaries while joining wrapped prose
            sub_chunks: list[list[str]] = []
            for line in kept_lines:
                if not sub_chunks or _is_standalone_header_line(line):
                    sub_chunks.append([line])
                elif len(sub_chunks[-1]) == 1 and (
                    sub_chunks[-1][0].endswith(":")
                    or _ROSTER_TITLE_LINE_RE.search(sub_chunks[-1][0])
                    or _is_colonless_name_line(sub_chunks[-1][0])
                ):
                    sub_chunks.append([line])
                else:
                    sub_chunks[-1].append(line)

            for chunk in sub_chunks:
                merged = " ".join(chunk).strip()
                if (
                    page.page_number <= 3
                    and _SAFE_HARBOR_BOILERPLATE_RE.match(merged)
                    and not any(ch.isdigit() for ch in merged)
                ):
                    continue
                if merged:
                    paragraphs.append(merged)

        if paragraphs:
            cleaned_pages.append((page.page_number, paragraphs))

    return cleaned_pages
