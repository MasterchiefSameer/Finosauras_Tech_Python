"""Single-command launcher for the Finosauras Concall Pipeline (`python run.py [--demo]`)."""

import argparse
import logging

import uvicorn

from src.config import Settings, get_settings
from src.demo import DemoRunner
from src.server.app import create_app
from src.server.websocket import WebSocketConnectionManager


def build_arg_parser() -> argparse.ArgumentParser:
    """Create CLI parser for live exchange mode and offline `--demo` playback mode."""
    parser = argparse.ArgumentParser(
        description="Finosauras Real-Time Indian Concall Ingestion, AI Summary & Streaming Server"
    )
    parser.add_argument(
        "--demo",
        action="store_true",
        help="Run in offline demo mode replaying bundled sample concall PDFs from data/samples/.",
    )
    parser.add_argument(
        "--live-llm",
        action="store_true",
        help="When combined with --demo, invoke the live configured LLM instead of offline cache.",
    )
    parser.add_argument(
        "--host",
        type=str,
        default=None,
        help="Bind host (defaults to HOST in .env or 127.0.0.1).",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=None,
        help="Bind port (defaults to PORT in .env or 8000).",
    )
    return parser


def build_application_for_cli(args: argparse.Namespace) -> tuple[object, str, int]:
    """Construct the configured FastAPI app, bind host, and port for `run.py`."""
    get_settings.cache_clear()
    base_settings = get_settings()
    host = args.host or base_settings.host
    port = args.port or base_settings.port

    if args.demo:
        demo_settings: Settings = base_settings.model_copy(
            update={"db_path": base_settings.data_dir / "demo_pipeline.db"}
        )
        ws_manager = WebSocketConnectionManager()
        demo_runner = DemoRunner(
            demo_settings,
            ws_manager=ws_manager,
            live_llm=bool(args.live_llm),
        )
        application = create_app(
            demo_settings,
            ws_manager=ws_manager,
            demo_runner=demo_runner,
            start_daemon=True,
        )
        mode_banner = (
            "OFFLINE DEMO REPLAY (live LLM enabled)"
            if args.live_llm
            else "OFFLINE DEMO REPLAY (zero API key required)"
        )
    else:
        application = create_app(base_settings, start_daemon=True)
        mode_banner = (
            f"LIVE NSE + BSE WATCHER DAEMON (poll every {base_settings.poll_interval_seconds}s)"
        )

    print(
        "\n"
        "========================================================================\n"
        "  Finosauras Concall Pipeline\n"
        f"  Mode:       {mode_banner}\n"
        f"  Dashboard:  http://{host}:{port}\n"
        f"  REST Docs:  http://{host}:{port}/docs\n"
        f"  WebSocket:  ws://{host}:{port}/ws/feed\n"
        "========================================================================\n"
    )
    return application, host, port


def main() -> None:
    """Entrypoint for `python run.py`."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
    )
    parser = build_arg_parser()
    args = parser.parse_args()
    application, host, port = build_application_for_cli(args)
    uvicorn.run(application, host=host, port=port, log_level="info")


if __name__ == "__main__":
    main()
