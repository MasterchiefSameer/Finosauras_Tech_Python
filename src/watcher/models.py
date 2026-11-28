"""Data models, concall keyword filters, quarter parsers, and date normalizers."""

import re
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict

_DIRECT_QUARTER_RE = re.compile(
    r"\bQ([1-4])\s*['’\-]?\s*(?:FY\s*)?(\d{2,4})\b",
    re.IGNORECASE,
)

_PERIOD_ENDED_RE = re.compile(
    r"ended\s+(june|jun|september|sept|sep|december|dec|march|mar)[a-z]*\s+\d{1,2},?\s+(20\d{2})",
    re.IGNORECASE,
)

_NON_CONCALL_RE = re.compile(
    r"\b(annual\s+general\s+meeting|extraordinary\s+general\s+meeting|agm|egm|"
    r"postal\s+ballot|newspaper\s+publication|court\s+convened|nclt)\b",
    re.IGNORECASE,
)

_SCHEDULE_ONLY_RE = re.compile(r"\b(schedule\s+of|prior\s+intimation)\b", re.IGNORECASE)
_EXPLICIT_TRANSCRIPT_PHRASE_RE = re.compile(
    r"\b(transcript\s+of|earnings\s+call\s+transcript|concall\s+transcript|"
    r"submission\s+of\s+transcript|informed\s+the\s+exchange\s+about\s+transcript)\b",
    re.IGNORECASE,
)


class DiscoveredFiling(BaseModel):
    """Normalized concall transcript announcement discovered on NSE or BSE."""

    model_config = ConfigDict(frozen=True)

    company_name: str
    nse_symbol: str
    bse_scrip: str
    quarter: str = ""
    call_date: str
    source: Literal["NSE", "BSE"]
    source_url: str
    fallback_url: str | None = None
    headline: str = ""
    exchange_ref_id: str = ""


def is_concall_transcript(category: str, headline: str) -> bool:
    """Return True strictly for earnings/analyst concall transcript filings."""
    combined = f"{category} {headline}".strip()
    lower = combined.lower()

    has_transcript = "transcript" in lower or ("verbatim" in lower and "call" in lower)
    if not has_transcript:
        return False

    if _NON_CONCALL_RE.search(combined):
        return False

    if _SCHEDULE_ONLY_RE.search(combined) and not _EXPLICIT_TRANSCRIPT_PHRASE_RE.search(combined):
        return False

    return True


def extract_quarter_label(text: str) -> str:
    """Extract Indian fiscal quarter label (e.g. `Q2 FY27`) from announcement text."""
    direct = _DIRECT_QUARTER_RE.search(text)
    if direct:
        q_num = direct.group(1)
        raw_year = direct.group(2)
        fy_short = int(raw_year) % 100
        return f"Q{q_num} FY{fy_short:02d}"

    ended = _PERIOD_ENDED_RE.search(text)
    if ended:
        month_prefix = ended.group(1).lower()[:3]
        cal_year = int(ended.group(2))
        if month_prefix == "jun":
            return f"Q1 FY{(cal_year + 1) % 100:02d}"
        if month_prefix == "sep":
            return f"Q2 FY{(cal_year + 1) % 100:02d}"
        if month_prefix == "dec":
            return f"Q3 FY{(cal_year + 1) % 100:02d}"
        return f"Q4 FY{cal_year % 100:02d}"

    return ""


def parse_nse_date(raw: str) -> str:
    """Normalize NSE timestamp (e.g. `14-Oct-2026 16:00:08`) to `YYYY-MM-DD`."""
    cleaned = raw.strip()
    for fmt in ("%d-%b-%Y %H:%M:%S", "%d-%b-%Y %H:%M", "%d-%b-%Y", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(cleaned, fmt).date().isoformat()
        except ValueError:
            continue
    raise ValueError(f"Unrecognized NSE date format: {raw!r}")


def parse_bse_date(raw: str) -> str:
    """Normalize BSE timestamp (e.g. `2026-10-14T15:55:38.44`) to `YYYY-MM-DD`."""
    cleaned = raw.strip()
    if "T" in cleaned:
        cleaned = cleaned.split("T", 1)[0]
    elif " " in cleaned:
        cleaned = cleaned.split(" ", 1)[0]

    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(cleaned, fmt).date().isoformat()
        except ValueError:
            continue
    raise ValueError(f"Unrecognized BSE date format: {raw!r}")
