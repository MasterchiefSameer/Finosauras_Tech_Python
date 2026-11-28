"""Stage 3: Grounded LLM summarization, Pydantic schemas, chunking, and Markdown rendering."""

from src.summarizer.chunker import chunk_transcript_by_turns
from src.summarizer.llm_client import (
    ConcallSummarizer,
    GeminiInteractionsBackend,
    LLMGenerationResponse,
    LLMJsonBackend,
    OpenAICompatibleBackend,
    build_default_backend,
    summarize_and_save_filing,
)
from src.summarizer.markdown_formatter import render_markdown_summary
from src.summarizer.prompts import (
    SYSTEM_INSTRUCTION,
    filter_grounded_metrics,
    is_metric_grounded,
)
from src.summarizer.schemas import (
    AnalystQAItem,
    ChunkExtraction,
    ConcallSummary,
    FinancialMetric,
    GuidanceItem,
    SegmentHighlight,
    SummarizationResult,
    SummarizerError,
    inline_json_schema,
)

__all__ = [
    "AnalystQAItem",
    "ChunkExtraction",
    "ConcallSummarizer",
    "ConcallSummary",
    "FinancialMetric",
    "GeminiInteractionsBackend",
    "GuidanceItem",
    "LLMGenerationResponse",
    "LLMJsonBackend",
    "OpenAICompatibleBackend",
    "SYSTEM_INSTRUCTION",
    "SegmentHighlight",
    "SummarizationResult",
    "SummarizerError",
    "build_default_backend",
    "chunk_transcript_by_turns",
    "filter_grounded_metrics",
    "inline_json_schema",
    "is_metric_grounded",
    "render_markdown_summary",
    "summarize_and_save_filing",
]
