"""Strict Pydantic v2 schemas and JSON Schema inliner for Stage 3 concall summaries."""

from copy import deepcopy
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class SummarizerError(RuntimeError):
    """Raised when LLM generation or Pydantic schema validation fails after retries."""


class FinancialMetric(BaseModel):
    """Single reported financial or operational metric grounded in the transcript."""

    metric_name: str = Field(description="Metric name, e.g. Revenue, NII, Operating Margin.")
    reported_value: str = Field(description="Exact verbatim value and unit stated on the call.")
    period: str | None = Field(
        default=None,
        description="Reporting period such as Q2 FY27 if explicitly stated, else null.",
    )
    yoy_change: str | None = Field(
        default=None,
        description="Exact verbatim YoY change if stated on the call, else null.",
    )
    qoq_change: str | None = Field(
        default=None,
        description="Exact verbatim QoQ change if stated on the call, else null.",
    )
    evidence_quote: str = Field(
        description="Short verbatim quote from the transcript proving this metric."
    )


class GuidanceItem(BaseModel):
    """Forward-looking target or qualitative outlook explicitly stated by management."""

    topic: str = Field(description="Guidance topic, e.g. FY27 Revenue Growth or Margin Outlook.")
    statement: str = Field(description="Grounded summary of management's stated outlook.")
    target_range_or_value: str | None = Field(
        default=None,
        description="Exact numeric band or figure if stated, else null.",
    )
    timeframe: str | None = Field(
        default=None,
        description="Target horizon such as FY27 or H2 FY27 if stated, else null.",
    )
    evidence_quote: str = Field(
        description="Short verbatim quote from management supporting this guidance."
    )


class SegmentHighlight(BaseModel):
    """Business segment, vertical, or geographical performance highlight."""

    segment_name: str = Field(description="Segment, vertical, or geography name.")
    performance_summary: str = Field(description="Grounded summary of segment performance.")
    reported_metric: str | None = Field(
        default=None,
        description="Exact segment growth or revenue figure if stated, else null.",
    )


class AnalystQAItem(BaseModel):
    """Key exchange from the analyst Q&A session."""

    analyst_name_or_firm: str = Field(
        description="Analyst name and/or firm if stated in transcript, else 'Analyst'."
    )
    question_topic: str = Field(description="Concise topic of the analyst question.")
    question_summary: str = Field(description="Grounded summary of what the analyst asked.")
    management_answer: str = Field(
        description="Grounded summary of management's response without speculation."
    )


class ChunkExtraction(BaseModel):
    """Intermediate grounded extraction for a single transcript slice in Map-Reduce mode."""

    key_points: list[str] = Field(
        description="Grounded management commentary points from this transcript chunk."
    )
    key_metrics: list[FinancialMetric] = Field(
        description="Reported metrics explicitly stated in this chunk."
    )
    guidance: list[GuidanceItem] = Field(
        description="Forward guidance statements explicitly spoken in this chunk."
    )
    segment_performance: list[SegmentHighlight] = Field(
        description="Segment or vertical commentary from this chunk."
    )
    notable_qa: list[AnalystQAItem] = Field(
        description="Analyst Q&A exchanges captured in this chunk."
    )
    risks_and_headwinds: list[str] = Field(
        description="Macro, regulatory, or operational risks explicitly mentioned in this chunk."
    )


class ConcallSummary(BaseModel):
    """Canonical Finosauras structured concall summary schema."""

    company_name: str = Field(description="Full name of the listed Indian company.")
    nse_symbol: str = Field(description="NSE ticker symbol, or empty string if BSE-only.")
    bse_scrip: str = Field(description="BSE scrip code, or empty string if NSE-only.")
    quarter: str | None = Field(
        default=None,
        description="Fiscal quarter label such as Q2 FY27 if stated, else null.",
    )
    call_date: str = Field(description="Filing or earnings call date in YYYY-MM-DD format.")
    overall_sentiment: Literal["positive", "neutral", "cautious", "negative"] = Field(
        description="Overall management tone grounded strictly in call commentary."
    )
    tldr: str = Field(
        description="Concise 2-4 sentence executive summary of the call's headline takeaways."
    )
    management_commentary: list[str] = Field(
        description="Key prepared-remarks takeaways grounded in management statements."
    )
    key_metrics: list[FinancialMetric] = Field(
        description="Financial and operational metrics explicitly stated on the call."
    )
    guidance: list[GuidanceItem] = Field(
        description="Explicit forward-looking guidance items, or empty list if none given."
    )
    segment_performance: list[SegmentHighlight] = Field(
        description="Breakdown of business segments, verticals, or geographies discussed."
    )
    notable_qa: list[AnalystQAItem] = Field(
        description="Most informative analyst questions and management answers from Q&A."
    )
    risks_and_headwinds: list[str] = Field(
        description="Explicit risks, challenges, or headwinds mentioned during the call."
    )


class SummarizationResult(BaseModel):
    """Complete Stage 3 output pairing validated JSON, Markdown, and token telemetry."""

    model_config = ConfigDict(frozen=True)

    summary: ConcallSummary
    summary_json: str
    summary_markdown: str
    model_used: str
    input_tokens: int
    output_tokens: int
    chunk_count: int = 1
    dropped_ungrounded_metrics: int = 0


def inline_json_schema(model_cls: type[BaseModel]) -> dict[str, Any]:
    """Generate a `$defs`-free JSON Schema compatible with Gemini `response_format.schema`."""
    raw_schema = model_cls.model_json_schema()
    defs: dict[str, Any] = raw_schema.pop("$defs", {})

    def _resolve(node: Any) -> Any:
        if isinstance(node, list):
            return [_resolve(item) for item in node]
        if not isinstance(node, dict):
            return node
        if "$ref" in node:
            ref_name = str(node["$ref"]).rsplit("/", 1)[-1]
            resolved = deepcopy(defs[ref_name])
            return _resolve(resolved)

        cleaned: dict[str, Any] = {}
        for key, value in node.items():
            if key in {"title", "default"}:
                continue
            cleaned[key] = _resolve(value)

        # Ensure every property is listed in `required` when nullable fields had defaults
        if cleaned.get("type") == "object" and "properties" in cleaned:
            cleaned["required"] = list(cleaned["properties"].keys())
        return cleaned

    return _resolve(raw_schema)
