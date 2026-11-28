"""Unattended background coordinator gluing Stage 1 -> Stage 2 -> Stage 3 -> WebSocket."""

import asyncio
import logging
from pathlib import Path
from typing import Any

from src.config import Settings, get_settings
from src.extractor import TranscriptExtractor, extract_and_update_filing
from src.server.websocket import WebSocketConnectionManager
from src.storage.db import FilingStatus, get_filing, init_db, list_filings
from src.summarizer import ConcallSummarizer, summarize_and_save_filing
from src.watcher.ingester import WatcherIngester

logger = logging.getLogger(__name__)


class PipelineCoordinator:
    """Runs the continuous, unattended Watch -> Extract -> Summarize -> Broadcast loop."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        ws_manager: WebSocketConnectionManager | None = None,
        ingester: WatcherIngester | None = None,
        extractor: TranscriptExtractor | None = None,
        summarizer: ConcallSummarizer | None = None,
        enable_live_polling: bool = True,
        lookback_days: int = 90,
        max_downloads_per_cycle: int = 3,
        max_summaries_per_cycle: int = 3,
    ) -> None:
        self.settings = settings or get_settings()
        self.ws_manager = ws_manager or WebSocketConnectionManager()
        self._owns_ingester = ingester is None and enable_live_polling
        self._ingester = ingester
        self.extractor = extractor or TranscriptExtractor(tesseract_cmd=self.settings.tesseract_cmd)
        self.summarizer = summarizer or ConcallSummarizer(self.settings)
        self.enable_live_polling = enable_live_polling
        self.lookback_days = lookback_days
        self.max_downloads_per_cycle = max_downloads_per_cycle
        self.max_summaries_per_cycle = max_summaries_per_cycle

        self._task: asyncio.Task[None] | None = None
        self._stop_event = asyncio.Event()
        self._cycle_lock = asyncio.Lock()

    @property
    def ingester(self) -> WatcherIngester | None:
        """Lazily initialize `WatcherIngester` inside the active async loop when needed."""
        if self._ingester is None and self.enable_live_polling:
            self._ingester = WatcherIngester(self.settings)
        return self._ingester

    @property
    def is_running(self) -> bool:
        """Return True while the background daemon loop task is active."""
        return self._task is not None and not self._task.done()

    async def _broadcast_filing_state(self, filing_id: str) -> dict[str, Any] | None:
        row = await get_filing(self.settings.db_path, filing_id)
        if row is not None:
            await self.ws_manager.broadcast("FILING_STATUS", {"filing": row})
        return row

    async def process_filing(self, filing_row: dict[str, Any]) -> bool:
        """Drive one `DISCOVERED` filing through Stage 2 + Stage 3 and broadcast updates."""
        filing_id = str(filing_row["id"])
        pdf_path = Path(str(filing_row["pdf_path"]))

        transcript = await extract_and_update_filing(
            self.settings.db_path,
            filing_id,
            pdf_path,
            extractor=self.extractor,
        )
        refreshed = await self._broadcast_filing_state(filing_id)
        if transcript is None or refreshed is None:
            return False

        # Notify subscribers before LLM call begins so UI status badge transitions live
        await self.ws_manager.broadcast(
            "FILING_STATUS",
            {"filing": {**refreshed, "status": str(FilingStatus.SUMMARIZING)}},
        )

        result = await summarize_and_save_filing(
            self.settings.db_path,
            filing_id=filing_id,
            transcript=transcript,
            company_name=str(refreshed["company_name"]),
            nse_symbol=str(refreshed["nse_symbol"]),
            bse_scrip=str(refreshed["bse_scrip"]),
            call_date=str(refreshed["call_date"]),
            quarter=str(refreshed["quarter"]),
            summarizer=self.summarizer,
        )
        final_row = await self._broadcast_filing_state(filing_id)
        if result is None or final_row is None:
            return False

        await self.ws_manager.broadcast(
            "NEW_SUMMARY",
            {
                "filing_id": filing_id,
                "filing": final_row,
                "summary": result.summary.model_dump(mode="json"),
                "summary_markdown": result.summary_markdown,
                "model_used": result.model_used,
                "input_tokens": result.input_tokens,
                "output_tokens": result.output_tokens,
            },
        )
        return True

    async def run_once(self) -> int:
        """Execute a single Watch -> Extract -> Summarize -> Broadcast cycle."""
        async with self._cycle_lock:
            self.settings.ensure_directories()
            await init_db(self.settings.db_path)

            if self.enable_live_polling and self.ingester is not None:
                try:
                    newly_ingested = await self.ingester.poll_once(
                        lookback_days=self.lookback_days,
                        max_downloads=self.max_downloads_per_cycle,
                    )
                    for item in newly_ingested:
                        await self._broadcast_filing_state(item.filing_id)
                except Exception:
                    logger.exception("Stage 1 exchange poll encountered an unexpected error")

            # Process pending DISCOVERED filings oldest-first so earlier filings finish first
            pending = await list_filings(
                self.settings.db_path,
                status=FilingStatus.DISCOVERED,
                limit=self.max_summaries_per_cycle,
            )
            completed_count = 0
            for row in reversed(pending):
                if self._stop_event.is_set():
                    break
                if await self.process_filing(row):
                    completed_count += 1

            return completed_count

    async def _daemon_loop(self) -> None:
        logger.info(
            "PipelineCoordinator daemon started (poll_interval=%ds, live_polling=%s)",
            self.settings.poll_interval_seconds,
            self.enable_live_polling,
        )
        while not self._stop_event.is_set():
            try:
                await self.run_once()
            except Exception:
                logger.exception("Unhandled error in PipelineCoordinator cycle")

            try:
                await asyncio.wait_for(
                    self._stop_event.wait(),
                    timeout=float(self.settings.poll_interval_seconds),
                )
            except TimeoutError:
                continue

        logger.info("PipelineCoordinator daemon stopped cleanly")

    def start(self) -> None:
        """Spawn the non-blocking background daemon loop inside the running event loop."""
        if self.is_running:
            return
        self._stop_event.clear()
        self._task = asyncio.create_task(self._daemon_loop(), name="finosauras-pipeline-daemon")

    async def stop(self) -> None:
        """Signal the background daemon to stop and close owned HTTP resources."""
        self._stop_event.set()
        if self._task is not None:
            try:
                await asyncio.wait_for(self._task, timeout=10.0)
            except TimeoutError:
                self._task.cancel()
                try:
                    await self._task
                except asyncio.CancelledError:
                    pass
            self._task = None

        if self._owns_ingester and self._ingester is not None:
            await self._ingester.aclose()
