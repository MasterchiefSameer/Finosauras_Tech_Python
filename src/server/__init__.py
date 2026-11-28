"""Stage 4: FastAPI REST endpoints, WebSocket broadcaster, and background coordinator."""

from src.server.app import app, create_app
from src.server.coordinator import PipelineCoordinator
from src.server.schemas import (
    CompanyInfoResponse,
    FilingRecordResponse,
    FilingSummaryResponse,
    HealthResponse,
    WebSocketEvent,
)
from src.server.websocket import WebSocketConnectionManager

__all__ = [
    "CompanyInfoResponse",
    "FilingRecordResponse",
    "FilingSummaryResponse",
    "HealthResponse",
    "PipelineCoordinator",
    "WebSocketConnectionManager",
    "WebSocketEvent",
    "app",
    "create_app",
]
