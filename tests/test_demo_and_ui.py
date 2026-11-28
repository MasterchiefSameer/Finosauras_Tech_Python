"""End-to-end tests for Phase 5: UI hosting, `--demo` replay, `run.py`, and sample outputs."""

from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

import run as run_cli
from src.config import PROJECT_ROOT, Settings
from src.demo import DemoRunner, load_demo_manifest
from src.server import WebSocketConnectionManager, create_app
from src.summarizer import ConcallSummary


def test_all_bundled_sample_outputs_validate_against_finosauras_schema() -> None:
    """Every `.json` and `.md` file in `data/sample_outputs/` strictly matches `ConcallSummary`."""
    outputs_dir = PROJECT_ROOT / "data" / "sample_outputs"
    json_files = sorted(outputs_dir.glob("*.json"))
    assert len(json_files) >= 3

    sectors_covered = set()
    for json_file in json_files:
        parsed = ConcallSummary.model_validate_json(json_file.read_text(encoding="utf-8"))
        assert parsed.company_name
        assert parsed.tldr
        assert len(parsed.key_metrics) >= 1
        sectors_covered.add(parsed.nse_symbol)

        md_pair = json_file.with_suffix(".md")
        assert md_pair.is_file()
        assert parsed.company_name in md_pair.read_text(encoding="utf-8")

    assert len(sectors_covered) >= 3


def test_demo_mode_replays_samples_and_serves_static_dashboard(tmp_path: Path) -> None:
    """`DemoRunner` streams bundled PDFs over `/ws/feed`, serves UI, and supports `/demo/replay`."""
    samples_dir = PROJECT_ROOT / "data" / "samples"
    manifest = load_demo_manifest(samples_dir)
    assert len(manifest) == 3

    demo_settings = Settings(
        data_dir=tmp_path,
        raw_transcripts_dir=tmp_path / "raw",
        samples_dir=samples_dir,
        db_path=tmp_path / "demo_pipeline.db",
    )
    ws_manager = WebSocketConnectionManager()
    demo_runner = DemoRunner(
        demo_settings,
        ws_manager=ws_manager,
        live_llm=False,
        step_delay=0.0,
    )

    app = create_app(
        demo_settings,
        ws_manager=ws_manager,
        demo_runner=demo_runner,
        start_daemon=False,
    )

    with TestClient(app) as client:
        # Static UI assets served at `/`
        index_res = client.get("/")
        assert index_res.status_code == 200
        assert "Finosauras Concall Desk" in index_res.text
        assert client.get("/styles.css").status_code == 200
        assert client.get("/app.js").status_code == 200

        health = client.get("/api/health").json()
        assert health["demo_mode"] is True

        with client.websocket_connect("/ws/feed") as ws:
            welcome = ws.receive_json()
            assert welcome["event"] == "CONNECTED"

            assert client.portal is not None
            completed = client.portal.call(demo_runner.replay)
            assert completed == 3

            new_summaries: list[dict[str, Any]] = []
            while len(new_summaries) < 3:
                frame = ws.receive_json()
                if frame["event"] == "NEW_SUMMARY":
                    new_summaries.append(frame["data"])

            streamed_symbols = {item["filing"]["nse_symbol"] for item in new_summaries}
            assert streamed_symbols == {"TCS", "HDFCBANK", "SUNPHARMA"}

        filings = client.get("/api/filings?status=COMPLETED").json()
        assert len(filings) == 3

        replay_res = client.post("/api/demo/replay")
        assert replay_res.status_code == 200


def test_run_py_cli_parser_and_non_demo_replay_400(tmp_path: Path) -> None:
    """`run.py` builds both `--demo` and live apps cleanly; `/api/demo/replay` 400s outside demo."""
    parser = run_cli.build_arg_parser()
    demo_args = parser.parse_args(["--demo", "--host", "127.0.0.1", "--port", "8011"])
    app_obj, host, port = run_cli.build_application_for_cli(demo_args)
    assert app_obj is not None
    assert host == "127.0.0.1"
    assert port == 8011

    live_settings = Settings(db_path=tmp_path / "live.db")
    live_app = create_app(live_settings, start_daemon=False)
    with TestClient(live_app) as client:
        assert client.post("/api/demo/replay").status_code == 400
