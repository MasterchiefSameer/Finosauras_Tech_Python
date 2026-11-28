"""Async LLM client (Gemini Interactions primary + Groq/OpenAI fallback) & Stage 3 orchestrator."""

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any, Protocol

from google import genai
from openai import AsyncOpenAI
from pydantic import BaseModel, ConfigDict, ValidationError

from src.config import Settings, get_settings
from src.extractor.models import ExtractedTranscript
from src.storage.db import FilingStatus, save_summary, update_filing_status
from src.summarizer.chunker import chunk_transcript_by_turns
from src.summarizer.markdown_formatter import render_markdown_summary
from src.summarizer.prompts import (
    SYSTEM_INSTRUCTION,
    build_chunk_map_prompt,
    build_chunk_reduce_prompt,
    build_single_pass_prompt,
    filter_grounded_metrics,
)
from src.summarizer.schemas import (
    ChunkExtraction,
    ConcallSummary,
    SummarizationResult,
    SummarizerError,
    inline_json_schema,
)

logger = logging.getLogger(__name__)

GEMINI_SINGLE_PASS_CHARS = 140_000
SMALL_WINDOW_SINGLE_PASS_CHARS = 24_000


class LLMGenerationResponse(BaseModel):
    """Normalized raw JSON output and token usage from an LLM provider."""

    model_config = ConfigDict(frozen=True)

    raw_json: str
    model_used: str
    input_tokens: int = 0
    output_tokens: int = 0


class LLMJsonBackend(Protocol):
    """Protocol implemented by structured JSON LLM provider adapters."""

    async def generate_json(
        self,
        *,
        system_instruction: str,
        prompt: str,
        schema: dict[str, Any],
    ) -> LLMGenerationResponse: ...


GEMINI_FALLBACK_CASCADE: tuple[str, ...] = (
    "gemini-4-hydrogen",
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
)


class GeminiInteractionsBackend:
    """Primary structured-output adapter using `google-genai` >= 3.5 Interactions API."""

    def __init__(
        self,
        *,
        api_key: str,
        model: str = "gemini-4-hydrogen",
        per_attempt_timeout: float = 45.0,
        client: Any | None = None,
    ) -> None:
        if not api_key.strip():
            raise SummarizerError("GEMINI_API_KEY is missing. Set it in .env before summarizing.")
        self.model = model
        self.per_attempt_timeout = per_attempt_timeout
        self._active_model = model
        self._client = client or genai.Client(api_key=api_key.strip())

    def _candidate_models(self) -> list[str]:
        ordered: list[str] = [self._active_model]
        for candidate in (self.model, *GEMINI_FALLBACK_CASCADE):
            if candidate not in ordered:
                ordered.append(candidate)
        return ordered

    async def generate_json(
        self,
        *,
        system_instruction: str,
        prompt: str,
        schema: dict[str, Any],
    ) -> LLMGenerationResponse:
        last_exc: Exception | None = None
        for candidate_model in self._candidate_models():
            try:
                interaction = await asyncio.wait_for(
                    self._client.aio.interactions.create(
                        model=candidate_model,
                        system_instruction=system_instruction,
                        input=prompt,
                        store=False,
                        generation_config={"seed": 0},
                        response_format={
                            "type": "text",
                            "mime_type": "application/json",
                            "schema": schema,
                        },
                    ),
                    timeout=self.per_attempt_timeout,
                )
            except Exception as exc:
                last_exc = exc
                logger.warning(
                    "Gemini model %s unavailable/timed out (%s); trying next fallback model",
                    candidate_model,
                    exc,
                )
                continue

            raw_text = (interaction.output_text or "").strip()
            if not raw_text:
                last_exc = SummarizerError(f"Empty output_text from Gemini model {candidate_model}")
                continue

            self._active_model = candidate_model
            usage = getattr(interaction, "usage", None)
            in_tokens = int(getattr(usage, "total_input_tokens", 0) or 0)
            out_tokens = int(getattr(usage, "total_output_tokens", 0) or 0)
            return LLMGenerationResponse(
                raw_json=raw_text,
                model_used=candidate_model,
                input_tokens=in_tokens,
                output_tokens=out_tokens,
            )

        raise SummarizerError(f"All Gemini candidate models failed: {last_exc}") from last_exc


class OpenAICompatibleBackend:
    """Fallback JSON-mode adapter supporting both OpenAI and Groq (`api.groq.com/openai/v1`)."""

    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        base_url: str | None = None,
        provider_label: str = "openai",
    ) -> None:
        if not api_key.strip():
            raise SummarizerError(
                f"{provider_label.upper()}_API_KEY is missing. Set it in .env before summarizing."
            )
        self.model = model
        self._client = AsyncOpenAI(api_key=api_key.strip(), base_url=base_url)

    async def generate_json(
        self,
        *,
        system_instruction: str,
        prompt: str,
        schema: dict[str, Any],
    ) -> LLMGenerationResponse:
        schema_prompt = (
            f"{system_instruction}\n\n"
            f"Respond ONLY with a valid JSON object matching this exact JSON Schema:\n"
            f"{json.dumps(schema)}"
        )
        completion = await self._client.chat.completions.create(
            model=self.model,
            temperature=0.0,
            response_format={"type": "json_object"},
            messages=[
                {"role": "system", "content": schema_prompt},
                {"role": "user", "content": prompt},
            ],
        )
        content = (completion.choices[0].message.content or "").strip()
        if not content:
            raise SummarizerError(f"Empty JSON completion from {self.model}")

        usage = completion.usage
        in_tokens = int(getattr(usage, "prompt_tokens", 0) or 0)
        out_tokens = int(getattr(usage, "completion_tokens", 0) or 0)
        return LLMGenerationResponse(
            raw_json=content,
            model_used=self.model,
            input_tokens=in_tokens,
            output_tokens=out_tokens,
        )


def build_default_backend(settings: Settings) -> LLMJsonBackend:
    """Instantiate the configured primary LLM backend from `Settings`."""
    if settings.llm_provider == "gemini":
        effective_model = settings.resolved_gemini_model
        if effective_model != settings.gemini_model.strip():
            logger.info(
                "Substituted deprecated Gemini model %r -> %r",
                settings.gemini_model,
                effective_model,
            )
        return GeminiInteractionsBackend(
            api_key=settings.gemini_api_key,
            model=effective_model,
        )
    if settings.llm_provider == "groq":
        return OpenAICompatibleBackend(
            api_key=settings.groq_api_key,
            model=settings.groq_model,
            base_url="https://api.groq.com/openai/v1",
            provider_label="groq",
        )
    return OpenAICompatibleBackend(
        api_key=settings.openai_api_key,
        model=settings.openai_model,
        provider_label="openai",
    )


class ConcallSummarizer:
    """Orchestrates grounded single-pass or Map-Reduce summarization with schema validation."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        backend: LLMJsonBackend | None = None,
        max_single_pass_chars: int | None = None,
        chunk_max_chars: int = 24_000,
        max_retries: int = 2,
        sleep_func: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.settings = settings or get_settings()
        self._backend = backend
        self.max_single_pass_chars = max_single_pass_chars or (
            GEMINI_SINGLE_PASS_CHARS
            if self.settings.llm_provider == "gemini"
            else SMALL_WINDOW_SINGLE_PASS_CHARS
        )
        self.chunk_max_chars = chunk_max_chars
        self.max_retries = max_retries
        self._sleep = sleep_func
        self._summary_schema = inline_json_schema(ConcallSummary)
        self._chunk_schema = inline_json_schema(ChunkExtraction)

    @property
    def backend(self) -> LLMJsonBackend:
        if self._backend is None:
            self._backend = build_default_backend(self.settings)
        return self._backend

    async def _generate_validated(
        self,
        prompt: str,
        model_cls: type[BaseModel],
        schema: dict[str, Any],
    ) -> tuple[Any, LLMGenerationResponse]:
        last_exc: Exception | None = None
        for attempt in range(self.max_retries + 1):
            try:
                resp = await self.backend.generate_json(
                    system_instruction=SYSTEM_INSTRUCTION,
                    prompt=prompt,
                    schema=schema,
                )
                parsed = model_cls.model_validate_json(resp.raw_json)
                return parsed, resp
            except (ValidationError, SummarizerError, Exception) as exc:
                last_exc = exc
                if isinstance(exc, SummarizerError) and "API_KEY is missing" in str(exc):
                    raise
                if attempt >= self.max_retries:
                    break
                delay = 1.5 * (2**attempt)
                logger.warning(
                    "LLM generation/validation attempt %d failed (%s); retrying in %.1fs",
                    attempt + 1,
                    exc,
                    delay,
                )
                await self._sleep(delay)

        raise SummarizerError(
            f"Failed to produce valid {model_cls.__name__} after {self.max_retries + 1} attempts: "
            f"{last_exc}"
        ) from last_exc

    async def summarize(
        self,
        transcript: ExtractedTranscript,
        *,
        company_name: str,
        nse_symbol: str = "",
        bse_scrip: str = "",
        call_date: str,
        quarter: str = "",
    ) -> SummarizationResult:
        """Generate grounded JSON + Markdown summaries via single-pass or Map-Reduce."""
        effective_quarter = quarter or transcript.detected_quarter
        total_in = 0
        total_out = 0
        model_used = ""

        if len(transcript.clean_text) <= self.max_single_pass_chars:
            prompt = build_single_pass_prompt(
                company_name=company_name,
                nse_symbol=nse_symbol,
                bse_scrip=bse_scrip,
                quarter=effective_quarter,
                call_date=call_date,
                transcript_text=transcript.clean_text,
            )
            raw_summary, resp = await self._generate_validated(
                prompt,
                ConcallSummary,
                self._summary_schema,
            )
            total_in += resp.input_tokens
            total_out += resp.output_tokens
            model_used = resp.model_used
            chunk_count = 1
        else:
            chunks = chunk_transcript_by_turns(
                transcript.clean_text,
                max_chars=self.chunk_max_chars,
            )
            logger.info(
                "Transcript (%d chars) > %d single-pass limit; running Map-Reduce (%d chunks)",
                len(transcript.clean_text),
                self.max_single_pass_chars,
                len(chunks),
            )
            mapped: list[ChunkExtraction] = []
            for idx, chunk_text in enumerate(chunks, start=1):
                map_prompt = build_chunk_map_prompt(
                    company_name=company_name,
                    chunk_index=idx,
                    total_chunks=len(chunks),
                    chunk_text=chunk_text,
                )
                chunk_ext, map_resp = await self._generate_validated(
                    map_prompt,
                    ChunkExtraction,
                    self._chunk_schema,
                )
                mapped.append(chunk_ext)
                total_in += map_resp.input_tokens
                total_out += map_resp.output_tokens
                model_used = map_resp.model_used

            reduce_prompt = build_chunk_reduce_prompt(
                company_name=company_name,
                nse_symbol=nse_symbol,
                bse_scrip=bse_scrip,
                quarter=effective_quarter,
                call_date=call_date,
                chunk_extractions=mapped,
            )
            raw_summary, red_resp = await self._generate_validated(
                reduce_prompt,
                ConcallSummary,
                self._summary_schema,
            )
            total_in += red_resp.input_tokens
            total_out += red_resp.output_tokens
            model_used = red_resp.model_used
            chunk_count = len(chunks)

        # Enforce canonical exchange identifiers and detected quarter fallback
        canonical_summary = raw_summary.model_copy(
            update={
                "company_name": company_name,
                "nse_symbol": nse_symbol,
                "bse_scrip": bse_scrip,
                "call_date": call_date,
                "quarter": raw_summary.quarter or (effective_quarter or None),
            }
        )
        grounded_summary, dropped_count = filter_grounded_metrics(
            canonical_summary,
            transcript.clean_text,
        )
        if dropped_count > 0:
            logger.warning(
                "Dropped %d ungrounded metric(s) not verifiable in transcript for %s",
                dropped_count,
                company_name,
            )

        summary_json = grounded_summary.model_dump_json(indent=2)
        summary_md = render_markdown_summary(grounded_summary)

        return SummarizationResult(
            summary=grounded_summary,
            summary_json=summary_json,
            summary_markdown=summary_md,
            model_used=model_used,
            input_tokens=total_in,
            output_tokens=total_out,
            chunk_count=chunk_count,
            dropped_ungrounded_metrics=dropped_count,
        )


async def summarize_and_save_filing(
    db_path: Path | str,
    *,
    filing_id: str,
    transcript: ExtractedTranscript,
    company_name: str,
    nse_symbol: str = "",
    bse_scrip: str = "",
    call_date: str,
    quarter: str = "",
    summarizer: ConcallSummarizer | None = None,
) -> SummarizationResult | None:
    """Run Stage 3 summarization and persist JSON + Markdown to SQLite (`COMPLETED` or `FAILED`)."""
    active_summarizer = summarizer or ConcallSummarizer()
    await update_filing_status(db_path, filing_id, FilingStatus.SUMMARIZING)

    try:
        result = await active_summarizer.summarize(
            transcript,
            company_name=company_name,
            nse_symbol=nse_symbol,
            bse_scrip=bse_scrip,
            call_date=call_date,
            quarter=quarter,
        )
    except SummarizerError as exc:
        logger.warning("Summarization failed for %s: %s", filing_id, exc)
        await update_filing_status(
            db_path,
            filing_id,
            FilingStatus.FAILED,
            error_message=str(exc),
        )
        return None

    await save_summary(
        db_path,
        filing_id=filing_id,
        summary_json=result.summary_json,
        summary_markdown=result.summary_markdown,
        model_used=result.model_used,
        input_tokens=result.input_tokens,
        output_tokens=result.output_tokens,
    )
    await update_filing_status(
        db_path,
        filing_id,
        FilingStatus.COMPLETED,
        quarter=result.summary.quarter,
    )
    return result
