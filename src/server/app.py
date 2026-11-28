"""FastAPI application exposing REST endpoints, `/ws/feed`, and unattended daemon lifespan."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Annotated

from fastapi import (
    APIRouter,
    Depends,
    FastAPI,
    HTTPException,
    Query,
    Request,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi import Path as PathParam
from fastapi.middleware.cors import CORSMiddleware

from src.config import DEFAULT_WATCHLIST, PROJECT_ROOT, Settings, get_settings
from src.server.coordinator import PipelineCoordinator
from src.server.schemas import (
    CompanyInfoResponse,
    DemoReplayResponse,
    FilingRecordResponse,
    FilingSummaryResponse,
    HealthResponse,
)
from src.server.websocket import WebSocketConnectionManager
from src.storage.db import FilingStatus, get_filing, get_summary, init_db, list_filings
from src.summarizer.schemas import ConcallSummary

if TYPE_CHECKING:
    from src.demo import DemoRunner


def get_app_settings(request: Request) -> Settings:
    """Resolve `Settings` attached to `app.state`."""
    return request.app.state.settings


def get_coordinator(request: Request) -> PipelineCoordinator:
    """Resolve `PipelineCoordinator` attached to `app.state`."""
    return request.app.state.coordinator


def get_demo_runner(request: Request) -> "DemoRunner | None":
    """Resolve optional `DemoRunner` attached to `app.state` when running `--demo`."""
    return getattr(request.app.state, "demo_runner", None)


SettingsDep = Annotated[Settings, Depends(get_app_settings)]
CoordinatorDep = Annotated[PipelineCoordinator, Depends(get_coordinator)]
DemoRunnerDep = Annotated["DemoRunner | None", Depends(get_demo_runner)]

api_router = APIRouter(prefix="/api", tags=["pipeline"])


async def _build_filing_summary_response(
    db_path: Path,
    filing_id: str,
    *,
    require_summary: bool,
) -> FilingSummaryResponse:
    filing_row = await get_filing(db_path, filing_id)
    if filing_row is None:
        raise HTTPException(status_code=404, detail=f"Filing {filing_id!r} not found")

    filing_model = FilingRecordResponse.model_validate(filing_row)
    summary_row = await get_summary(db_path, filing_id)
    if summary_row is None:
        if require_summary:
            raise HTTPException(
                status_code=404,
                detail=f"Summary not yet available for filing {filing_id!r}",
            )
        return FilingSummaryResponse(filing=filing_model)

    parsed_summary = ConcallSummary.model_validate_json(str(summary_row["summary_json"]))
    return FilingSummaryResponse(
        filing=filing_model,
        summary=parsed_summary,
        summary_markdown=str(summary_row["summary_markdown"]),
        model_used=str(summary_row["model_used"]),
        input_tokens=int(summary_row["input_tokens"]),
        output_tokens=int(summary_row["output_tokens"]),
        summary_created_at=str(summary_row["created_at"]),
    )


@api_router.get("/health")
async def get_health(
    settings: SettingsDep,
    coordinator: CoordinatorDep,
    demo_runner: DemoRunnerDep,
) -> HealthResponse:
    """Return server, database, WebSocket, and background daemon health."""
    return HealthResponse(
        daemon_running=coordinator.is_running or bool(demo_runner and demo_runner.is_replaying),
        demo_mode=demo_runner is not None,
        connected_ws_clients=coordinator.ws_manager.active_count,
        db_path=str(settings.db_path),
    )


@api_router.post("/demo/replay")
async def trigger_demo_replay(demo_runner: DemoRunnerDep) -> DemoReplayResponse:
    """Replay the offline sample concalls over `/ws/feed` when `--demo` mode is active."""
    if demo_runner is None:
        raise HTTPException(
            status_code=400,
            detail="Demo mode is not active. Start with `python run.py --demo`.",
        )
    started = demo_runner.start_background_replay(initial_delay=0.1)
    if not started:
        return DemoReplayResponse(
            started=False,
            message="Demo stream replay is already running.",
        )
    return DemoReplayResponse(
        started=True,
        message="Streaming bundled sample concall transcripts live.",
    )


@api_router.get("/companies")
async def get_companies() -> list[CompanyInfoResponse]:
    """List the monitored Indian equities across sectors."""
    return [
        CompanyInfoResponse(
            company_name=item.company_name,
            nse_symbol=item.nse_symbol,
            bse_scrip=item.bse_scrip,
            sector=item.sector,
        )
        for item in DEFAULT_WATCHLIST
    ]


@api_router.get("/filings")
async def get_filings_list(
    settings: SettingsDep,
    status: Annotated[FilingStatus | None, Query(description="Optional lifecycle filter")] = None,
    symbol: Annotated[
        str | None,
        Query(max_length=32, description="Optional NSE symbol or BSE scrip code"),
    ] = None,
    limit: Annotated[int, Query(ge=1, le=200, description="Maximum rows to return")] = 50,
) -> list[FilingRecordResponse]:
    """List discovered and processed concall filings ordered newest-first."""
    rows = await list_filings(
        settings.db_path,
        status=status,
        symbol=symbol,
        limit=limit,
    )
    return [FilingRecordResponse.model_validate(row) for row in rows]


@api_router.get("/filings/{filing_id}")
async def get_filing_detail(
    settings: SettingsDep,
    filing_id: Annotated[str, PathParam(min_length=1, description="Canonical filing ID")],
) -> FilingSummaryResponse:
    """Return filing metadata and its structured summary (if already completed)."""
    return await _build_filing_summary_response(
        settings.db_path,
        filing_id,
        require_summary=False,
    )


@api_router.get("/summaries/{filing_id}")
async def get_summary_detail(
    settings: SettingsDep,
    filing_id: Annotated[str, PathParam(min_length=1, description="Canonical filing ID")],
) -> FilingSummaryResponse:
    """Return the completed JSON + Markdown summary for `filing_id` (404 if not summarized)."""
    return await _build_filing_summary_response(
        settings.db_path,
        filing_id,
        require_summary=True,
    )


def create_app(
    settings: Settings | None = None,
    *,
    coordinator: PipelineCoordinator | None = None,
    ws_manager: WebSocketConnectionManager | None = None,
    demo_runner: "DemoRunner | None" = None,
    start_daemon: bool = True,
    static_dir: Path | None = None,
) -> FastAPI:
    """Construct the FastAPI server with background pipeline lifespan and `/ws/feed`."""
    active_settings = settings or get_settings()
    if demo_runner is not None:
        active_ws = demo_runner.ws_manager
        active_coordinator = demo_runner.coordinator
    else:
        active_ws = ws_manager or (
            coordinator.ws_manager if coordinator else WebSocketConnectionManager()
        )
        active_coordinator = coordinator or PipelineCoordinator(
            active_settings,
            ws_manager=active_ws,
        )

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        active_settings.ensure_directories()
        await init_db(active_settings.db_path)
        if demo_runner is not None:
            if start_daemon:
                demo_runner.start_background_replay(initial_delay=0.8)
        elif start_daemon:
            active_coordinator.start()
        try:
            yield
        finally:
            if demo_runner is not None:
                await demo_runner.stop()
            else:
                await active_coordinator.stop()

    application = FastAPI(
        title="Finosauras Concall Pipeline API",
        version="1.0.0",
        description="Real-time NSE/BSE concall ingestion, grounded AI summary & WebSocket feed.",
        lifespan=lifespan,
    )
    application.state.settings = active_settings
    application.state.coordinator = active_coordinator
    application.state.demo_runner = demo_runner

    application.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    application.include_router(api_router)

    @application.websocket("/ws/feed")
    async def websocket_feed(websocket: WebSocket) -> None:
        await active_ws.connect(websocket)
        try:
            while True:
                msg = await websocket.receive_text()
                if msg.strip().lower() == "ping":
                    await active_ws.send_heartbeat(websocket)
        except WebSocketDisconnect:
            pass
        finally:
            active_ws.disconnect(websocket)

    resolved_static = static_dir or (PROJECT_ROOT / "src" / "static")
    if (resolved_static / "index.html").is_file():
        application.frontend("/", directory=str(resolved_static))

    return application


app = create_app()
