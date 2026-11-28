"""Strict zero-hallucination prompts and deterministic numeric grounding checks."""

import json
import re
from collections.abc import Sequence

from src.summarizer.schemas import ChunkExtraction, ConcallSummary

SYSTEM_INSTRUCTION = """You are an institutional Indian equity research analyst at Finosauras.
Your sole job is to extract a 100% transcript-grounded structured summary of an earnings call.

NON-NEGOTIABLE ZERO-HALLUCINATION RULES:
1. STRICT GROUNDING ONLY: Every metric, growth rate, margin, currency value (INR / ₹ / $ / crore),
   guidance, segment highlight, risk, and Q&A point MUST come directly from the provided text.
2. NEVER EXTRAPOLATE OR CALCULATE: Never compute implied YoY/QoQ deltas, ratios, or totals yourself.
   If `yoy_change`, `qoq_change`, `period`, `target_range_or_value`, `timeframe`, or
   `reported_metric` is not explicitly spoken in the transcript, set it to `null`.
3. RESPECT NON-GUIDANCE: If management states they do not provide formal quantitative revenue or
   earnings guidance, do NOT invent targets; leave `guidance` empty `[]` or include only qualitative
   directional outlook explicitly spoken (with `target_range_or_value` set to `null`).
4. VERBATIM EVIDENCE QUOTES: Every `key_metrics` and `guidance` entry MUST contain a short verbatim
   `evidence_quote` copied directly from the transcript proving the number or statement exists.
5. SPEAKER FIDELITY: Attribute `management_commentary` and `guidance` only to Management speakers,
   and `notable_qa` questions to Analyst/Media questioners paired with Management's actual answers.
"""

_NUMBER_TOKEN_RE = re.compile(r"\d+(?:,\d+)*(?:\.\d+)?")


def build_single_pass_prompt(
    *,
    company_name: str,
    nse_symbol: str,
    bse_scrip: str,
    quarter: str,
    call_date: str,
    transcript_text: str,
) -> str:
    """Build the grounded single-pass extraction prompt for a full concall transcript."""
    quarter_hint = quarter or "null unless explicitly stated in the transcript"
    return (
        "Summarize this Indian equity earnings call transcript strictly from the text.\n\n"
        "FILING METADATA:\n"
        f"- Company Name: {company_name}\n"
        f"- NSE Symbol: {nse_symbol}\n"
        f"- BSE Scrip: {bse_scrip}\n"
        f"- Filing / Call Date: {call_date}\n"
        f"- Detected Quarter Hint: {quarter_hint}\n\n"
        f"TRANSCRIPT START\n"
        f"----------------\n"
        f"{transcript_text}\n"
        f"----------------\n"
        f"TRANSCRIPT END"
    )


def build_chunk_map_prompt(
    *,
    company_name: str,
    chunk_index: int,
    total_chunks: int,
    chunk_text: str,
) -> str:
    """Build the per-chunk extraction prompt for Map-Reduce long-transcript processing."""
    return (
        f"Extract all grounded facts, verbatim metrics, guidance quotes, segment highlights, "
        f"analyst Q&A exchanges, and risks from chunk {chunk_index} of {total_chunks} "
        f"for {company_name}.\n"
        f"Do NOT infer anything outside this chunk.\n\n"
        f"CHUNK {chunk_index}/{total_chunks} START\n"
        f"----------------\n"
        f"{chunk_text}\n"
        f"----------------\n"
        f"CHUNK {chunk_index}/{total_chunks} END"
    )


def build_chunk_reduce_prompt(
    *,
    company_name: str,
    nse_symbol: str,
    bse_scrip: str,
    quarter: str,
    call_date: str,
    chunk_extractions: Sequence[ChunkExtraction],
) -> str:
    """Build the synthesis prompt combining mapped `ChunkExtraction` JSONs into `ConcallSummary`."""
    serialized = json.dumps(
        [item.model_dump(mode="json") for item in chunk_extractions],
        ensure_ascii=False,
        indent=2,
    )
    quarter_hint = quarter or "null unless explicitly present in the extracted chunks"
    return (
        f"Consolidate and deduplicate the following grounded chunk extractions for {company_name} "
        f"into one cohesive ConcallSummary.\n"
        f"STRICT RULE: Use ONLY facts, numbers, and verbatim `evidence_quote` strings present in "
        f"the extracted chunks below. Never invent or alter figures.\n\n"
        f"FILING METADATA:\n"
        f"- Company Name: {company_name}\n"
        f"- NSE Symbol: {nse_symbol}\n"
        f"- BSE Scrip: {bse_scrip}\n"
        f"- Filing / Call Date: {call_date}\n"
        f"- Quarter Hint: {quarter_hint}\n\n"
        f"EXTRACTED CHUNKS JSON:\n"
        f"{serialized}"
    )


def _normalize_digits(text: str) -> str:
    """Strip thousand-separator commas between digits (`25,339` -> `25339`) for exact matching."""
    return re.sub(r"(?<=\d),(?=\d)", "", text)


def is_metric_grounded(reported_value: str, evidence_quote: str, transcript_text: str) -> bool:
    """Verify every numeric token in `reported_value` appears in `transcript_text`."""
    norm_transcript = _normalize_digits(transcript_text.lower())
    raw_numbers = _NUMBER_TOKEN_RE.findall(reported_value)

    if not raw_numbers:
        probe = evidence_quote.strip().lower()[:40]
        return bool(probe) and probe in transcript_text.lower()

    for token in raw_numbers:
        clean_num = token.replace(",", "")
        if clean_num not in norm_transcript:
            return False
    return True


def filter_grounded_metrics(
    summary: ConcallSummary,
    transcript_text: str,
) -> tuple[ConcallSummary, int]:
    """Drop any `FinancialMetric` whose numeric tokens cannot be verified in `transcript_text`."""
    verified = [
        metric
        for metric in summary.key_metrics
        if is_metric_grounded(metric.reported_value, metric.evidence_quote, transcript_text)
    ]
    dropped = len(summary.key_metrics) - len(verified)
    if dropped == 0:
        return summary, 0
    return summary.model_copy(update={"key_metrics": verified}), dropped
