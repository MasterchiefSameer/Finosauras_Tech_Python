"""Unit and integration tests for Phase 4 FastAPI routes, `/ws/feed`, and PipelineCoordinator."""

import json
from pathlib import Path
from typing import Any

import pymupdf
from fastapi.testclient import TestClient

from src.config import Settings
from src.extractor import TranscriptExtractor
from src.server import PipelineCoordinator, WebSocketConnectionManager, create_app
from src.storage.db import init_db, insert_filing
from src.summarizer import ConcallSummarizer, LLMGenerationResponse
from src.watcher.ingester import IngestedFilingResult
from src.watcher.models import DiscoveredFiling


async def _no_sleep(_: float) -> None:
    return None


def _create_valid_concall_pdf(dest: Path) -> Path:
    doc = pymupdf.open()
    for page_idx in range(1, 4):
        page = doc.new_page(width=595, height=842)
        text = (
            "Moderator:\nWelcome to the Q2 FY27 earnings call.\n"
            "Sandeep Batra:\nNet interest income grew 17.7% YoY to INR 25,339 crore "
            "and NIM stood at 4.18% during Q2 FY27. "
            + ("Asset quality and deposit franchise remained resilient across segments. " * 14)
        )
        page.insert_textbox(pymupdf.Rect(72, 90, 520, 760), text, fontsize=10)
        page.insert_text((72, 800), f"Page {page_idx} of 3")
    doc.save(str(dest))
    doc.close()
    return dest


class FakeIngester:
    """Stub Stage 1 ingester seeding a local PDF and `DISCOVERED` row into SQLite."""

    def __init__(self, settings: Settings, pdf_path: Path) -> None:
        self.settings = settings
        self.pdf_path = pdf_path
        self.polled = 0

    async def poll_once(self, **_: Any) -> list[IngestedFilingResult]:
        self.polled += 1
        if self.polled > 1:
            return []
        filing = DiscoveredFiling(
            company_name="ICICI Bank Ltd",
            nse_symbol="ICICIBANK",
            bse_scrip="532174",
            quarter="Q2 FY27",
            call_date="2026-10-23",
            source="NSE",
            source_url="https://example.com/icici.pdf",
        )
        await insert_filing(
            self.settings.db_path,
            filing_id="icicibank-2026-10-23-demo",
            company_name=filing.company_name,
            nse_symbol=filing.nse_symbol,
            bse_scrip=filing.bse_scrip,
            quarter=filing.quarter,
            call_date=filing.call_date,
            source=filing.source,
            source_url=filing.source_url,
            pdf_path=str(self.pdf_path),
        )
        return [
            IngestedFilingResult(
                filing_id="icicibank-2026-10-23-demo",
                filing=filing,
                pdf_path=self.pdf_path,
            )
        ]

    async def aclose(self) -> None:
        return None


class FakeLLMBackend:
    """Deterministic Stage 3 backend returning a grounded `ConcallSummary` payload."""

    async def generate_json(self, **_: Any) -> LLMGenerationResponse:
        payload = {
            "company_name": "ICICI Bank Ltd",
            "nse_symbol": "ICICIBANK",
            "bse_scrip": "532174",
            "quarter": "Q2 FY27",
            "call_date": "2026-10-23",
            "overall_sentiment": "positive",
            "tldr": "NII rose 17.7% YoY to INR 25,339 crore with NIM at 4.18%.",
            "management_commentary": ["NII increased 17.7% YoY to INR 25,339 crore."],
            "key_metrics": [
                {
                    "metric_name": "NII",
                    "reported_value": "INR 25,339 crore",
                    "period": "Q2 FY27",
                    "yoy_change": "17.7% YoY",
                    "qoq_change": None,
                    "evidence_quote": "Net interest income grew 17.7% YoY to INR 25,339 crore",
                }
            ],
            "guidance": [],
            "segment_performance": [],
            "notable_qa": [],
            "risks_and_headwinds": [],
        }
        return LLMGenerationResponse(
            raw_json=json.dumps(payload),
            model_used="gemini-4-hydrogen",
            input_tokens=900,
            output_tokens=240,
        )


async def test_websocket_manager_prunes_dead_clients() -> None:
    """Dead WebSocket sockets are pruned on broadcast without blocking healthy subscribers."""

    class BrokenSocket:
        async def send_text(self, _: str) -> None:
            raise RuntimeError("socket closed abruptly")

    class HealthySocket:
        def __init__(self) -> None:
            self.messages: list[str] = []

        async def send_text(self, payload: str) -> None:
            self.messages.append(payload)

    manager = WebSocketConnectionManager()
    assert await manager.broadcast("HEARTBEAT", {}) == 0

    broken: Any = BrokenSocket()
    healthy: Any = HealthySocket()
    manager._connections.add(broken)
    manager._connections.add(healthy)
    assert manager.active_count == 2

    delivered = await manager.broadcast("FILING_STATUS", {"id": "f1"})
    assert delivered == 1
    assert manager.active_count == 1
    assert len(healthy.messages) == 1


def test_end_to_end_coordinator_rest_and_websocket_broadcast(tmp_path: Path) -> None:
    """Stage 1 -> Stage 2 -> Stage 3 coordinator pushes live WS frames and serves REST APIs."""
    settings = Settings(
        data_dir=tmp_path,
        raw_transcripts_dir=tmp_path / "raw",
        samples_dir=tmp_path / "samples",
        db_path=tmp_path / "pipeline.db",
        poll_interval_seconds=15,
    )
    settings.ensure_directories()
    pdf_path = _create_valid_concall_pdf(settings.raw_transcripts_dir / "icici.pdf")

    ws_manager = WebSocketConnectionManager()
    ingester: Any = FakeIngester(settings, pdf_path)
    summarizer = ConcallSummarizer(settings, backend=FakeLLMBackend(), sleep_func=_no_sleep)
    coordinator = PipelineCoordinator(
        settings,
        ws_manager=ws_manager,
        ingester=ingester,
        extractor=TranscriptExtractor(min_words=50),
        summarizer=summarizer,
    )

    app = create_app(
        settings,
        coordinator=coordinator,
        ws_manager=ws_manager,
        start_daemon=False,
    )

    with TestClient(app) as client:
        assert client.get("/api/health").json()["status"] == "ok"
        assert len(client.get("/api/companies").json()) >= 5
        assert client.get("/api/filings/nonexistent").status_code == 404
        assert client.get("/api/summaries/nonexistent").status_code == 404

        with client.websocket_connect("/ws/feed") as ws:
            welcome = ws.receive_json()
            assert welcome["event"] == "CONNECTED"

            ws.send_text("ping")
            heartbeat = ws.receive_json()
            assert heartbeat["event"] == "HEARTBEAT"

            # Execute one full coordinator cycle inside TestClient's ASGI event loop
            assert client.portal is not None
            completed = client.portal.call(coordinator.run_once)
            assert completed == 1

            received_events: list[dict[str, Any]] = []
            while True:
                frame = ws.receive_json()
                received_events.append(frame)
                if frame["event"] == "NEW_SUMMARY":
                    break

            event_names = [e["event"] for e in received_events]
            assert "FILING_STATUS" in event_names
            assert event_names[-1] == "NEW_SUMMARY"
            new_summary = received_events[-1]["data"]
            assert new_summary["filing_id"] == "icicibank-2026-10-23-demo"
            assert new_summary["summary"]["key_metrics"][0]["reported_value"] == "INR 25,339 crore"

        # Verify REST endpoints return the persisted filing and summary
        filings = client.get("/api/filings?status=COMPLETED&symbol=ICICIBANK").json()
        assert len(filings) == 1
        assert filings[0]["id"] == "icicibank-2026-10-23-demo"

        detail = client.get("/api/filings/icicibank-2026-10-23-demo")
        assert detail.status_code == 200
        assert detail.json()["summary"]["company_name"] == "ICICI Bank Ltd"

        summary_only = client.get("/api/summaries/icicibank-2026-10-23-demo")
        assert summary_only.status_code == 200
        assert "INR 25,339 crore" in summary_only.json()["summary_markdown"]


async def test_daemon_lifespan_start_stop_and_pending_summary_404(tmp_path: Path) -> None:
    """Background daemon starts via lifespan, stops cleanly, and unsummarized filing returns 404."""
    settings = Settings(
        data_dir=tmp_path,
        raw_transcripts_dir=tmp_path / "raw",
        samples_dir=tmp_path / "samples",
        db_path=tmp_path / "daemon.db",
        poll_interval_seconds=15,
    )
    await init_db(settings.db_path)
    await insert_filing(
        settings.db_path,
        filing_id="pending-1",
        company_name="Tata Motors Ltd",
        nse_symbol="TATAMOTORS",
        call_date="2026-11-01",
        source="NSE",
        source_url="https://example.com/tm.pdf",
        pdf_path=str(tmp_path / "missing.pdf"),
    )

    coordinator = PipelineCoordinator(settings, enable_live_polling=False)
    static_dir = tmp_path / "static"
    static_dir.mkdir()
    (static_dir / "index.html").write_text("<html><body>Dashboard</body></html>", encoding="utf-8")

    app = create_app(
        settings,
        coordinator=coordinator,
        start_daemon=True,
        static_dir=static_dir,
    )

    with TestClient(app) as client:
        health = client.get("/api/health").json()
        assert health["daemon_running"] is True
        # Missing PDF transitions `pending-1` to FAILED; `/api/summaries/pending-1` returns 404
        assert client.get("/api/summaries/pending-1").status_code == 404
        assert client.get("/").status_code == 200

    assert coordinator.is_running is False
