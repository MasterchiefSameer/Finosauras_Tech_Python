"""Offline-reliable `--demo` replay engine using bundled sample concall PDFs."""

import asyncio
import json
import logging
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict

from src.config import PROJECT_ROOT, Settings
from src.extractor import TranscriptExtractor
from src.server.coordinator import PipelineCoordinator
from src.server.websocket import WebSocketConnectionManager
from src.storage.db import FilingStatus, connect_db, init_db, insert_filing
from src.summarizer import ConcallSummarizer, LLMGenerationResponse, SummarizerError

logger = logging.getLogger(__name__)


class DemoManifestItem(BaseModel):
    """Entry in `data/samples/manifest.json` describing an offline sample concall."""

    model_config = ConfigDict(frozen=True)

    id: str
    company_name: str
    nse_symbol: str
    bse_scrip: str
    sector: str
    quarter: str
    call_date: str
    pdf_filename: str
    sample_json_path: str


def load_demo_manifest(samples_dir: Path) -> list[DemoManifestItem]:
    """Load bundled demo items from `manifest.json` inside `samples_dir`."""
    manifest_path = samples_dir / "manifest.json"
    if not manifest_path.is_file():
        raise FileNotFoundError(f"Demo manifest not found at {manifest_path}")
    raw_items = json.loads(manifest_path.read_text(encoding="utf-8"))
    return [DemoManifestItem.model_validate(item) for item in raw_items]


class DemoSeededBackend:
    """Offline LLM backend returning pre-verified grounded JSON for bundled sample PDFs."""

    def __init__(
        self,
        manifest: list[DemoManifestItem],
        *,
        project_root: Path = PROJECT_ROOT,
    ) -> None:
        self._payloads_by_symbol: dict[str, str] = {}
        self._payloads_by_name: dict[str, str] = {}
        for item in manifest:
            json_file = project_root / item.sample_json_path
            if json_file.is_file():
                content = json_file.read_text(encoding="utf-8")
                self._payloads_by_symbol[item.nse_symbol.upper()] = content
                self._payloads_by_name[item.company_name.lower()] = content

    async def generate_json(
        self,
        *,
        system_instruction: str,
        prompt: str,
        schema: dict[str, Any],
    ) -> LLMGenerationResponse:
        del system_instruction, schema
        prompt_upper = prompt.upper()
        prompt_lower = prompt.lower()

        for symbol, raw_json in self._payloads_by_symbol.items():
            if f"NSE SYMBOL: {symbol}" in prompt_upper:
                return LLMGenerationResponse(
                    raw_json=raw_json,
                    model_used="gemini-3.5-flash-lite (demo-verified)",
                    input_tokens=max(1000, len(prompt) // 4),
                    output_tokens=max(400, len(raw_json) // 4),
                )

        for name_lower, raw_json in self._payloads_by_name.items():
            if name_lower in prompt_lower:
                return LLMGenerationResponse(
                    raw_json=raw_json,
                    model_used="gemini-3.5-flash-lite (demo-verified)",
                    input_tokens=max(1000, len(prompt) // 4),
                    output_tokens=max(400, len(raw_json) // 4),
                )

        raise SummarizerError("No matching offline demo summary payload found for prompt")


async def reset_demo_db(db_path: Path) -> None:
    """Clear previous demo runs in the isolated `demo_pipeline.db` before replaying."""
    await init_db(db_path)
    async with connect_db(db_path) as conn:
        await conn.execute("DELETE FROM summaries;")
        await conn.execute("DELETE FROM filings;")
        await conn.commit()


class DemoRunner:
    """Streams bundled `data/samples/` PDFs through Stage 2 + Stage 3 + `/ws/feed`."""

    def __init__(
        self,
        settings: Settings,
        *,
        ws_manager: WebSocketConnectionManager,
        live_llm: bool = False,
        step_delay: float = 0.65,
        project_root: Path = PROJECT_ROOT,
        extractor: TranscriptExtractor | None = None,
    ) -> None:
        self.settings = settings
        self.ws_manager = ws_manager
        self.live_llm = live_llm
        self.step_delay = step_delay
        self.project_root = project_root
        self.manifest = load_demo_manifest(settings.samples_dir)

        backend = None if live_llm else DemoSeededBackend(self.manifest, project_root=project_root)
        summarizer = ConcallSummarizer(settings, backend=backend)
        self.coordinator = PipelineCoordinator(
            settings,
            ws_manager=ws_manager,
            enable_live_polling=False,
            extractor=extractor or TranscriptExtractor(tesseract_cmd=settings.tesseract_cmd),
            summarizer=summarizer,
        )
        self._replay_lock = asyncio.Lock()
        self._task: asyncio.Task[int] | None = None

    @property
    def is_replaying(self) -> bool:
        """Return True while a demo stream replay is currently executing."""
        return self._replay_lock.locked()

    async def replay(self, *, initial_delay: float = 0.0) -> int:
        """Reset demo DB, insert sample filings, and stream live extraction + summaries."""
        if initial_delay > 0:
            await asyncio.sleep(initial_delay)

        async with self._replay_lock:
            self.settings.ensure_directories()
            await reset_demo_db(self.settings.db_path)
            await self.ws_manager.broadcast("DEMO_RESET", {"count": len(self.manifest)})

            staged_ids: list[str] = []
            for item in self.manifest:
                pdf_path = self.settings.samples_dir / item.pdf_filename
                if not pdf_path.is_file():
                    logger.warning("Missing sample PDF %s; skipping", pdf_path)
                    continue

                await insert_filing(
                    self.settings.db_path,
                    filing_id=item.id,
                    company_name=item.company_name,
                    nse_symbol=item.nse_symbol,
                    bse_scrip=item.bse_scrip,
                    quarter=item.quarter,
                    call_date=item.call_date,
                    source="DEMO",
                    source_url=f"sample://{item.pdf_filename}",
                    pdf_path=str(pdf_path),
                    status=FilingStatus.DISCOVERED,
                )
                staged_ids.append(item.id)
                await self.coordinator._broadcast_filing_state(item.id)

            completed = 0
            from src.storage.db import get_filing

            for filing_id in staged_ids:
                if self.step_delay > 0:
                    await asyncio.sleep(self.step_delay)
                row = await get_filing(self.settings.db_path, filing_id)
                if row is not None and await self.coordinator.process_filing(row):
                    completed += 1

            logger.info(
                "Demo replay finished: %d/%d summaries streamed", completed, len(staged_ids)
            )
            return completed

    def start_background_replay(self, *, initial_delay: float = 0.0) -> bool:
        """Schedule `replay()` in the background if not already running."""
        if self.is_replaying or (self._task is not None and not self._task.done()):
            return False
        self._task = asyncio.create_task(
            self.replay(initial_delay=initial_delay),
            name="finosauras-demo-replay",
        )
        return True

    async def stop(self) -> None:
        """Cancel any active background demo replay cleanly on shutdown."""
        if self._task is not None and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        self._task = None
        await self.coordinator.stop()
