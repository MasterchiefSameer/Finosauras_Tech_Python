"""Deterministic offline unit and integration tests for Phase 3 AI Summarizer."""

import json
from pathlib import Path
from typing import Any

import pytest

from src.config import Settings
from src.extractor.models import ExtractedTranscript, SpeakerRole, SpeakerSegment
from src.storage.db import get_filing, get_summary, init_db, insert_filing
from src.summarizer import (
    ConcallSummarizer,
    ConcallSummary,
    GeminiInteractionsBackend,
    LLMGenerationResponse,
    SummarizerError,
    build_default_backend,
    chunk_transcript_by_turns,
    inline_json_schema,
    is_metric_grounded,
    render_markdown_summary,
    summarize_and_save_filing,
)


async def _no_sleep(_: float) -> None:
    return None


def _sample_transcript(repeat: int = 4) -> ExtractedTranscript:
    seg1 = SpeakerSegment(
        role=SpeakerRole.MANAGEMENT,
        speaker="Sandeep Batra",
        text=(
            "Net interest income grew by 17.7% year-on-year to ₹25,339 crore in Q2 FY27. "
            "Net interest margin stood at 4.18% compared to 4.36% in Q1 FY27. "
            "We expect credit cost discipline to hold through H2 FY27."
        ),
        start_page=2,
    )
    seg2 = SpeakerSegment(
        role=SpeakerRole.ANALYST,
        speaker="Ritu Singh",
        text="What drove the sequential NIM moderation and how sustainable is deposit growth?",
        start_page=5,
    )
    seg3 = SpeakerSegment(
        role=SpeakerRole.MANAGEMENT,
        speaker="Anindya Banerjee",
        text=(
            "Retail deposits grew 27.1% year-on-year while wholesale funding costs stabilized. "
            "Elevated competitive deposit pricing remains a near-term risk."
        ),
        start_page=5,
    )
    segments = (seg1, seg2, seg3) * repeat
    clean_text = "\n\n".join(f"[{s.role.value} - {s.speaker}]: {s.text}" for s in segments)
    return ExtractedTranscript(
        pdf_path="data/raw_transcripts/icici.pdf",
        page_count=20,
        used_ocr=False,
        detected_quarter="Q2 FY27",
        management_roster=("Sandeep Batra", "Anindya Banerjee"),
        clean_text=clean_text,
        segments=segments,
        word_count=len(clean_text.split()),
        char_count=len(clean_text),
    )


def _valid_summary_payload(*, include_hallucinated_metric: bool = False) -> dict[str, Any]:
    metrics = [
        {
            "metric_name": "Net Interest Income (NII)",
            "reported_value": "₹25,339 crore",
            "period": "Q2 FY27",
            "yoy_change": "+17.7% YoY",
            "qoq_change": None,
            "evidence_quote": "Net interest income grew by 17.7% year-on-year to ₹25,339 crore",
        },
        {
            "metric_name": "Net Interest Margin (NIM)",
            "reported_value": "4.18%",
            "period": "Q2 FY27",
            "yoy_change": None,
            "qoq_change": None,
            "evidence_quote": "Net interest margin stood at 4.18%",
        },
    ]
    if include_hallucinated_metric:
        metrics.append(
            {
                "metric_name": "Fabricated ROE",
                "reported_value": "99.84%",
                "period": "Q2 FY27",
                "yoy_change": None,
                "qoq_change": None,
                "evidence_quote": "Fabricated quote 99.84%",
            }
        )

    return {
        "company_name": "ICICI Bank Ltd",
        "nse_symbol": "ICICIBANK",
        "bse_scrip": "532174",
        "quarter": "Q2 FY27",
        "call_date": "2026-10-23",
        "overall_sentiment": "positive",
        "tldr": "NII rose 17.7% YoY to ₹25,339 crore in Q2 FY27 with NIM at 4.18%.",
        "management_commentary": [
            "NII increased 17.7% YoY to ₹25,339 crore in Q2 FY27.",
            "Retail deposits expanded 27.1% YoY.",
        ],
        "key_metrics": metrics,
        "guidance": [
            {
                "topic": "Credit Cost Outlook",
                "statement": "Management expects credit cost discipline to hold through H2 FY27.",
                "target_range_or_value": None,
                "timeframe": "H2 FY27",
                "evidence_quote": "We expect credit cost discipline to hold through H2 FY27.",
            }
        ],
        "segment_performance": [
            {
                "segment_name": "Retail Deposits",
                "performance_summary": "Strong retail deposit mobilization.",
                "reported_metric": "27.1% YoY",
            }
        ],
        "notable_qa": [
            {
                "analyst_name_or_firm": "Ritu Singh",
                "question_topic": "NIM & Deposit Sustainability",
                "question_summary": "Asked about sequential NIM moderation and deposit growth.",
                "management_answer": (
                    "Retail deposits grew 27.1% YoY and wholesale costs stabilized."
                ),
            }
        ],
        "risks_and_headwinds": ["Elevated competitive deposit pricing in the near term."],
    }


class StubLLMBackend:
    """Deterministic fake backend recording prompts and returning scripted JSON responses."""

    def __init__(self, responses: list[dict[str, Any] | str]) -> None:
        self._responses = list(responses)
        self.calls: list[str] = []

    async def generate_json(
        self,
        *,
        system_instruction: str,
        prompt: str,
        schema: dict[str, Any],
    ) -> LLMGenerationResponse:
        assert "NON-NEGOTIABLE ZERO-HALLUCINATION" in system_instruction
        assert "$defs" not in schema
        self.calls.append(prompt)
        nxt = self._responses.pop(0)
        raw = nxt if isinstance(nxt, str) else json.dumps(nxt)
        return LLMGenerationResponse(
            raw_json=raw,
            model_used="gemini-4-hydrogen",
            input_tokens=1200,
            output_tokens=350,
        )


def test_inline_schema_grounding_and_markdown_rendering() -> None:
    """Inlined JSON schema strips `$defs` and Markdown formatter renders tables and empty states."""
    schema = inline_json_schema(ConcallSummary)
    serialized = json.dumps(schema)
    assert "$defs" not in serialized
    assert "$ref" not in serialized

    summary = ConcallSummary.model_validate(_valid_summary_payload())
    md = render_markdown_summary(summary)
    assert "# ICICI Bank Ltd (ICICIBANK / 532174) — Q2 FY27" in md
    assert "| Net Interest Income (NII) | **₹25,339 crore** | +17.7% YoY | — | Q2 FY27 |" in md
    assert "### 1. NIM & Deposit Sustainability — _Ritu Singh_" in md

    empty_summary = summary.model_copy(
        update={
            "key_metrics": [],
            "guidance": [],
            "management_commentary": [],
            "segment_performance": [],
            "notable_qa": [],
            "risks_and_headwinds": [],
        }
    )
    empty_md = render_markdown_summary(empty_summary)
    assert "No formal quantitative guidance stated" in empty_md
    assert "No explicit quantitative metrics stated" in empty_md

    # Grounding check handles comma formatting (`25,339` vs `25339`) and non-numeric quotes
    assert is_metric_grounded("₹25,339 crore", "quote", "NII was 25339 crore") is True
    assert is_metric_grounded("Qualitative", "exact quote match", "has exact quote match here")


def test_chunk_transcript_by_turns_and_oversized_monologue() -> None:
    """Chunker preserves speaker boundaries, handles overlap, and splits giant single turns."""
    assert chunk_transcript_by_turns("   ") == []
    short = "[Management]: Short text."
    assert chunk_transcript_by_turns(short, max_chars=500) == [short]

    long_monologue = "[Management]: " + ("Revenue grew steadily across regions. " * 40)
    pieces = chunk_transcript_by_turns(long_monologue, max_chars=300, overlap_turns=1)
    assert len(pieces) >= 4
    assert all(len(p) <= 300 for p in pieces)

    multi_turn = "\n\n".join(f"[Analyst - A{i}]: Question number {i}?" for i in range(12))
    turn_chunks = chunk_transcript_by_turns(multi_turn, max_chars=120, overlap_turns=1)
    assert len(turn_chunks) >= 3


def test_config_deprecated_gemini_model_upgrade_and_missing_keys() -> None:
    """Deprecated `gemini-2.5-*` names upgrade to `gemini-4-hydrogen`; missing keys fail fast."""
    legacy_settings = Settings(gemini_model="gemini-2.5-flash", gemini_api_key="")
    assert legacy_settings.resolved_gemini_model == "gemini-4-hydrogen"

    with pytest.raises(SummarizerError, match="GEMINI_API_KEY is missing"):
        build_default_backend(legacy_settings)

    groq_settings = Settings(llm_provider="groq", groq_api_key="")
    with pytest.raises(SummarizerError, match="GROQ_API_KEY is missing"):
        build_default_backend(groq_settings)


async def test_gemini_backend_model_failover_on_503() -> None:
    """GeminiInteractionsBackend automatically fails over to `gemini-3.5-flash-lite` on 503."""

    class FakeUsage:
        total_input_tokens = 900
        total_output_tokens = 250

    class FakeInteraction:
        output_text = '{"ok": true}'
        usage = FakeUsage()

    class FakeInteractionsResource:
        def __init__(self) -> None:
            self.models_tried: list[str] = []

        async def create(self, **kwargs: Any) -> FakeInteraction:
            model = kwargs["model"]
            self.models_tried.append(model)
            if model == "gemini-4-hydrogen":
                raise RuntimeError("503 Service Unavailable")
            return FakeInteraction()

    class FakeAio:
        def __init__(self) -> None:
            self.interactions = FakeInteractionsResource()

    class FakeClient:
        def __init__(self) -> None:
            self.aio = FakeAio()

    fake_client = FakeClient()
    backend = GeminiInteractionsBackend(
        api_key="fake-key",
        model="gemini-4-hydrogen",
        client=fake_client,
    )
    resp = await backend.generate_json(
        system_instruction="sys",
        prompt="hello",
        schema={"type": "object"},
    )
    assert resp.model_used == "gemini-3.5-flash-lite"
    assert resp.input_tokens == 900
    assert fake_client.aio.interactions.models_tried == [
        "gemini-4-hydrogen",
        "gemini-3.5-flash-lite",
    ]


async def test_single_pass_strips_hallucinated_metric_and_saves_to_sqlite(tmp_path: Path) -> None:
    """Single-pass summary retries malformed JSON, strips ungrounded metrics, and saves to DB."""
    db_path = tmp_path / "pipeline.db"
    await init_db(db_path)
    await insert_filing(
        db_path,
        filing_id="icici-q2",
        company_name="ICICI Bank Ltd",
        nse_symbol="ICICIBANK",
        bse_scrip="532174",
        call_date="2026-10-23",
        source="NSE",
        source_url="https://example.com/icici.pdf",
    )

    backend = StubLLMBackend(
        [
            "{broken-json",  # 1st attempt fails validation -> triggers retry
            _valid_summary_payload(include_hallucinated_metric=True),
        ]
    )
    summarizer = ConcallSummarizer(
        Settings(),
        backend=backend,
        max_retries=1,
        sleep_func=_no_sleep,
    )

    result = await summarize_and_save_filing(
        db_path,
        filing_id="icici-q2",
        transcript=_sample_transcript(repeat=2),
        company_name="ICICI Bank Ltd",
        nse_symbol="ICICIBANK",
        bse_scrip="532174",
        call_date="2026-10-23",
        summarizer=summarizer,
    )
    assert result is not None
    assert result.dropped_ungrounded_metrics == 1
    assert len(result.summary.key_metrics) == 2
    assert all(m.reported_value != "99.84%" for m in result.summary.key_metrics)

    filing = await get_filing(db_path, "icici-q2")
    assert filing is not None
    assert filing["status"] == "COMPLETED"
    assert filing["quarter"] == "Q2 FY27"

    saved = await get_summary(db_path, "icici-q2")
    assert saved is not None
    assert saved["input_tokens"] == 1200
    assert "₹25,339 crore" in saved["summary_markdown"]


async def test_map_reduce_long_transcript_and_failure_isolation(tmp_path: Path) -> None:
    """Long transcripts trigger Map-Reduce across chunks; persistent LLM errors mark FAILED."""
    transcript = _sample_transcript(repeat=6)
    chunk_payload = {
        "key_points": ["NII rose 17.7% YoY to ₹25,339 crore."],
        "key_metrics": [
            {
                "metric_name": "NII",
                "reported_value": "₹25,339 crore",
                "period": "Q2 FY27",
                "yoy_change": "+17.7% YoY",
                "qoq_change": None,
                "evidence_quote": "₹25,339 crore in Q2 FY27",
            }
        ],
        "guidance": [],
        "segment_performance": [],
        "notable_qa": [],
        "risks_and_headwinds": ["Competitive deposit pricing"],
    }
    # Force Map-Reduce by setting a small single-pass threshold (600 chars)
    expected_chunks = chunk_transcript_by_turns(transcript.clean_text, max_chars=700)
    assert len(expected_chunks) >= 2

    responses: list[dict[str, Any] | str] = [chunk_payload for _ in expected_chunks]
    responses.append(_valid_summary_payload())

    backend = StubLLMBackend(responses)
    summarizer = ConcallSummarizer(
        Settings(),
        backend=backend,
        max_single_pass_chars=600,
        chunk_max_chars=700,
        sleep_func=_no_sleep,
    )
    res = await summarizer.summarize(
        transcript,
        company_name="ICICI Bank Ltd",
        nse_symbol="ICICIBANK",
        bse_scrip="532174",
        call_date="2026-10-23",
    )
    assert res.chunk_count == len(expected_chunks)
    assert res.input_tokens == 1200 * (len(expected_chunks) + 1)

    # Failure isolation check in SQLite
    db_path = tmp_path / "fail.db"
    await init_db(db_path)
    await insert_filing(
        db_path,
        filing_id="fail-1",
        company_name="ICICI Bank Ltd",
        call_date="2026-10-23",
        source="NSE",
        source_url="https://example.com/icici.pdf",
    )
    failing_summarizer = ConcallSummarizer(
        Settings(),
        backend=StubLLMBackend(["bad-json"]),
        max_retries=0,
        sleep_func=_no_sleep,
    )
    failed_res = await summarize_and_save_filing(
        db_path,
        filing_id="fail-1",
        transcript=transcript,
        company_name="ICICI Bank Ltd",
        call_date="2026-10-23",
        summarizer=failing_summarizer,
    )
    assert failed_res is None
    row = await get_filing(db_path, "fail-1")
    assert row is not None
    assert row["status"] == "FAILED"
