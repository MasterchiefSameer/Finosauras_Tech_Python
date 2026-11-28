"""Speaker-boundary transcript chunker for long (40+ page) Map-Reduce summarization."""


def _split_oversized_turn(turn: str, max_chars: int) -> list[str]:
    """Split an unusually long single monologue on sentence boundaries within `max_chars`."""
    if len(turn) <= max_chars:
        return [turn]

    pieces: list[str] = []
    start = 0
    length = len(turn)
    while start < length:
        end = min(start + max_chars, length)
        if end < length:
            split_pos = turn.rfind(". ", start, end)
            if split_pos > start + (max_chars // 2):
                end = split_pos + 1
        pieces.append(turn[start:end].strip())
        start = end
    return [p for p in pieces if p]


def chunk_transcript_by_turns(
    clean_text: str,
    *,
    max_chars: int = 24_000,
    overlap_turns: int = 1,
) -> list[str]:
    """Split a speaker-tagged transcript cleanly along `\n\n` dialogue boundaries."""
    stripped = clean_text.strip()
    if not stripped:
        return []
    if len(stripped) <= max_chars:
        return [stripped]

    raw_turns = [t.strip() for t in stripped.split("\n\n") if t.strip()]
    turns: list[str] = []
    for raw_turn in raw_turns:
        turns.extend(_split_oversized_turn(raw_turn, max_chars))

    chunks: list[str] = []
    current_turns: list[str] = []
    current_len = 0

    for turn in turns:
        separator_len = 2 if current_turns else 0
        if current_turns and current_len + separator_len + len(turn) > max_chars:
            chunks.append("\n\n".join(current_turns))
            carry = current_turns[-overlap_turns:] if overlap_turns > 0 else []
            # Only carry overlap if it leaves at least half the chunk budget free
            carry_len = sum(len(t) for t in carry) + max(0, (len(carry) - 1) * 2)
            if carry and carry_len + 2 + len(turn) <= max_chars and carry_len < max_chars // 2:
                current_turns = list(carry)
                current_len = carry_len
            else:
                current_turns = []
                current_len = 0
            separator_len = 2 if current_turns else 0

        current_turns.append(turn)
        current_len += separator_len + len(turn)

    if current_turns:
        chunks.append("\n\n".join(current_turns))

    return chunks
