"""Speaker roster extraction and multi-format concall dialogue segmentation."""

import re
from collections.abc import Sequence

from src.extractor.models import SpeakerRole, SpeakerSegment

_COLON_SPEAKER_RE = re.compile(r"^([A-Z][A-Za-z0-9 .,'()&/\-]{1,55}?):\s*(.*)$")

_MODERATOR_LABELS = frozenset({"moderator", "operator", "coordinator", "host"})

_NON_SPEAKER_HEADINGS = frozenset(
    {
        "note",
        "notes",
        "disclaimer",
        "safe harbor",
        "subject",
        "sub",
        "ref",
        "date",
        "time",
        "venue",
        "website",
        "email",
        "e-mail",
        "cin",
        "tel",
        "fax",
        "address",
        "regd. office",
        "registered office",
        "corporate participants",
        "company participants",
        "other participants",
        "conference call participants",
        "participants",
        "analysts",
        "guidance",
        "revenue",
        "summary",
    }
)

_QA_OPENING_CUE_RE = re.compile(
    r"(?:begin\s+the\s+(?:q&a|question[- ]and[- ]answer)|open\s+the\s+floor\s+for\s+questions|"
    r"first\s+question\s+(?:is|comes)\s+from|we\s+will\s+now\s+take\s+questions)",
    re.IGNORECASE,
)

_ANALYST_HANDOFF_RE = re.compile(
    r"(?i:question\s+(?:is|comes)\s+from|next\s+question\s+(?:is\s+)?from|"
    r"take\s+(?:our|the)\s+(?:first|next)\s+question\s+from)\s+"
    r"(?i:(?:mr|ms|mrs|dr)\.?\s+)?([A-Z][A-Za-z.']+(?:\s+[A-Z][A-Za-z.']+){0,2})"
)

_EXEC_TITLE_RE = re.compile(
    r"\b(?:chief\s+executive|chief\s+financial|chief\s+operating|managing\s+director|"
    r"executive\s+director|ceo|cfo|coo|president|vice\s+president|investor\s+relations|"
    r"company\s+secretary|group\s+cfo|joint\s+md)\b",
    re.IGNORECASE,
)

_HONORIFIC_PREFIX_RE = re.compile(r"^(?:mr|ms|mrs|dr|shri|smt)\.?\s+", re.IGNORECASE)


def _clean_person_name(name: str) -> str:
    cleaned = _HONORIFIC_PREFIX_RE.sub("", name.strip(" :,-|"))
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned.strip()


def _is_valid_person_header(candidate: str) -> bool:
    stripped = candidate.strip()
    lower = stripped.lower()
    if lower in _MODERATOR_LABELS or lower in {"management", "analyst", "unidentified analyst"}:
        return True
    if lower in _NON_SPEAKER_HEADINGS:
        return False
    if any(ch.isdigit() for ch in stripped):
        return False

    words = stripped.split()
    if not (1 <= len(words) <= 5):
        return False
    if not stripped[0].isupper():
        return False

    # Reject prose sentences disguised with colons (verbs/articles in lowercase)
    disallowed_tokens = {"the", "and", "for", "with", "from", "that", "this", "have", "will", "are"}
    if any(w.lower() in disallowed_tokens for w in words):
        return False

    return bool(re.match(r"^[A-Z][A-Za-z .,'()\-]+$", stripped))


def extract_management_roster(cleaned_pages: Sequence[tuple[int, list[str]]]) -> tuple[str, ...]:
    """Discover management executive names from opening roster blocks and introductions."""
    discovered: list[str] = []
    seen: set[str] = set()

    def _add(raw_name: str) -> None:
        person = _clean_person_name(raw_name)
        words = person.split()
        if 1 <= len(words) <= 4 and person.lower() not in _NON_SPEAKER_HEADINGS:
            key = person.lower()
            if key not in seen and _is_valid_person_header(person):
                seen.add(key)
                discovered.append(person)

    for page_idx, (_, paragraphs) in enumerate(cleaned_pages[:4]):
        in_corp_roster = False
        for idx, para in enumerate(paragraphs):
            upper = para.upper()
            if "CORPORATE PARTICIPANTS" in upper or upper.startswith("MANAGEMENT"):
                in_corp_roster = True
            if any(
                stop in upper
                for stop in ("OTHER PARTICIPANTS", "CONFERENCE CALL PARTICIPANTS", "MODERATOR:")
            ):
                in_corp_roster = False

            # Pattern 1: `Name - Chief Executive Officer` or `Name, CFO`
            for piece in re.split(r"[\n;•]", para):
                if _EXEC_TITLE_RE.search(piece):
                    name_part = re.split(r"[-–,|]", piece, maxsplit=1)[0]
                    _add(name_part)

            # Pattern 2: Adjacent lines (`Salil Parekh` followed by `Chief Executive Officer...`)
            if (
                in_corp_roster
                and idx + 1 < len(paragraphs)
                and _EXEC_TITLE_RE.search(paragraphs[idx + 1])
            ):
                _add(para)

            # Pattern 3: Moderator welcome (`welcome ... Mr. Sandeep Batra, Executive Director`)
            if page_idx <= 2:
                for match in re.finditer(
                    r"(?:mr|ms|mrs|dr|shri)\.?\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+){1,2})\s*,\s*"
                    r"(?:executive|managing|chief|group|head|president|director|cfo|ceo)",
                    para,
                    re.IGNORECASE,
                ):
                    _add(match.group(1))

    return tuple(discovered)


def _matches_name_set(speaker: str, known_names: set[str]) -> bool:
    norm = _clean_person_name(speaker).lower()
    if norm in known_names:
        return True
    parts = norm.split()
    if len(parts) >= 2:
        for known in known_names:
            known_parts = known.split()
            if (
                len(known_parts) >= 2
                and parts[-1] == known_parts[-1]
                and parts[0][0] == known_parts[0][0]
            ):
                return True
    return False


def _is_colonless_speaker_line(
    paragraph: str,
    known_mgmt: set[str],
    recent_analysts: set[str],
) -> bool:
    stripped = paragraph.strip()
    if ":" in stripped or stripped.endswith((".", "?", "!")):
        return False
    if not _is_valid_person_header(stripped):
        return False

    lower = stripped.lower()
    if lower in _MODERATOR_LABELS:
        return True
    return _matches_name_set(stripped, known_mgmt) or _matches_name_set(stripped, recent_analysts)


def segment_speakers(
    cleaned_pages: Sequence[tuple[int, list[str]]],
    management_roster: Sequence[str] = (),
) -> tuple[SpeakerSegment, ...]:
    """Segment cleaned paragraphs into `Moderator`, `Management`, and `Analyst` turns."""
    known_mgmt: set[str] = {_clean_person_name(name).lower() for name in management_roster}
    recent_analysts: set[str] = set()
    qa_started = False

    segments: list[SpeakerSegment] = []
    current_speaker: str | None = None
    current_role: SpeakerRole = SpeakerRole.SPEAKER
    current_page: int = 1
    buffer: list[str] = []

    def _flush() -> None:
        nonlocal buffer
        if not buffer:
            return
        joined = "\n".join(buffer).strip()
        if joined:
            segments.append(
                SpeakerSegment(
                    role=current_role,
                    speaker=current_speaker or "Transcript",
                    text=joined,
                    start_page=current_page,
                )
            )
        buffer = []

    def _resolve_role(speaker_label: str) -> SpeakerRole:
        lower = _clean_person_name(speaker_label).lower()
        if lower in _MODERATOR_LABELS:
            return SpeakerRole.MODERATOR
        if lower == "management":
            return SpeakerRole.MANAGEMENT
        if lower in {"analyst", "unidentified analyst", "question"}:
            return SpeakerRole.ANALYST
        if _matches_name_set(speaker_label, known_mgmt):
            return SpeakerRole.MANAGEMENT
        if _matches_name_set(speaker_label, recent_analysts):
            return SpeakerRole.ANALYST
        if not qa_started:
            known_mgmt.add(lower)
            return SpeakerRole.MANAGEMENT
        return SpeakerRole.ANALYST

    for page_num, paragraphs in cleaned_pages:
        for para in paragraphs:
            colon_match = _COLON_SPEAKER_RE.match(para)
            new_speaker: str | None = None
            remainder = ""

            if colon_match and _is_valid_person_header(colon_match.group(1)):
                new_speaker = (
                    _clean_person_name(colon_match.group(1)) or colon_match.group(1).strip()
                )
                remainder = colon_match.group(2).strip()
            elif _is_colonless_speaker_line(para, known_mgmt, recent_analysts):
                new_speaker = _clean_person_name(para) or para.strip()

            if new_speaker is not None:
                _flush()
                current_speaker = new_speaker
                current_role = _resolve_role(new_speaker)
                current_page = page_num
                if remainder:
                    buffer.append(remainder)
                    if _QA_OPENING_CUE_RE.search(remainder):
                        qa_started = True
                    for handoff in _ANALYST_HANDOFF_RE.finditer(remainder):
                        recent_analysts.add(_clean_person_name(handoff.group(1)).lower())
                continue

            if not buffer and current_speaker is None:
                current_page = page_num

            buffer.append(para)
            if _QA_OPENING_CUE_RE.search(para):
                qa_started = True
            for handoff in _ANALYST_HANDOFF_RE.finditer(para):
                recent_analysts.add(_clean_person_name(handoff.group(1)).lower())

    _flush()
    return tuple(segments)


def format_tagged_transcript(segments: Sequence[SpeakerSegment]) -> str:
    """Format speaker segments into grounded, LLM-ready dialogue text."""
    rendered: list[str] = []
    for seg in segments:
        if seg.speaker == "Transcript":
            rendered.append(seg.text)
        elif seg.speaker.lower() == seg.role.value.lower():
            rendered.append(f"[{seg.role.value}]: {seg.text}")
        else:
            rendered.append(f"[{seg.role.value} - {seg.speaker}]: {seg.text}")
    return "\n\n".join(rendered)
