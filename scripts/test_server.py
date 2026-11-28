"""Standalone smoke test for Phase 4 FastAPI REST endpoints and `/ws/feed` WebSocket."""

import sys
from pathlib import Path

from fastapi.testclient import TestClient

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.config import get_settings  # noqa: E402
from src.server.app import create_app  # noqa: E402


def main() -> None:
    settings = get_settings()
    app = create_app(settings, start_daemon=False)

    with TestClient(app) as client:
        health = client.get("/api/health")
        assert health.status_code == 200
        print("GET /api/health ->", health.json())

        companies = client.get("/api/companies")
        assert companies.status_code == 200
        print(f"GET /api/companies -> {len(companies.json())} companies across watchlist")

        filings = client.get("/api/filings").json()
        print(f"GET /api/filings -> {len(filings)} filings in {settings.db_path.name}")

        completed = [f for f in filings if f["status"] == "COMPLETED"]
        if completed:
            fid = completed[0]["id"]
            summary_resp = client.get(f"/api/summaries/{fid}")
            assert summary_resp.status_code == 200
            body = summary_resp.json()
            print(
                f"GET /api/summaries/{fid} -> HTTP 200 | "
                f"Company={body['summary']['company_name']} | "
                f"Metrics={len(body['summary']['key_metrics'])} | "
                f"Model={body['model_used']}"
            )

        with client.websocket_connect("/ws/feed") as ws:
            welcome = ws.receive_json()
            print("WS /ws/feed initial frame ->", welcome)
            ws.send_text("ping")
            pong = ws.receive_json()
            print("WS /ws/feed ping/heartbeat ->", pong)


if __name__ == "__main__":
    main()
