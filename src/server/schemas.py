"""Typed Pydantic v2 REST and WebSocket schemas for Stage 4 serving & streaming."""

from typing import Any, Literal

from pydantic import BaseModel

from src.storage.db import FilingStatus
from src.summarizer.schemas import ConcallSummary

WebSocketEventType = Literal[
    "CONNECTED",
    "DEMO_RESET",
    "FILING_STATUS",
    "NEW_SUMMARY",
    "HEARTBEAT",
]


class HealthResponse(BaseModel):
    """Health and daemon status snapshot for `/api/health`."""

    status: Literal["ok"] = "ok"
    daemon_running: bool
    demo_mode: bool = False
    connected_ws_clients: int
    db_path: str


class DemoReplayResponse(BaseModel):
    """Response returned when triggering `/api/demo/replay`."""

    started: bool
    message: str


class CompanyInfoResponse(BaseModel):
    """Monitored listed company metadata returned by `/api/companies`."""

    company_name: str
    nse_symbol: str
    bse_scrip: str
    sector: str


class FilingRecordResponse(BaseModel):
    """Metadata and lifecycle state of a concall filing from SQLite."""

    id: str
    company_name: str
    nse_symbol: str
    bse_scrip: str
    quarter: str
    call_date: str
    source: str
    source_url: str
    pdf_path: str
    status: FilingStatus
    error_message: str | None = None
    discovered_at: str
    processed_at: str | None = None


class FilingSummaryResponse(BaseModel):
    """Combined filing lifecycle metadata plus structured JSON and Markdown summaries."""

    filing: FilingRecordResponse
    summary: ConcallSummary | None = None
    summary_markdown: str | None = None
    model_used: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    summary_created_at: str | None = None


class WebSocketEvent(BaseModel):
    """Envelope pushed over `/ws/feed` to subscribed real-time clients."""

    event: WebSocketEventType
    timestamp: str
    data: dict[str, Any]
