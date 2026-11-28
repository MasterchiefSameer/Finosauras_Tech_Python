"""Comprehensive unit & integration tests for Phase 1 Watcher, Deduplicator, and Ingester."""

from datetime import date
from pathlib import Path

import httpx
import pytest

from src.config import CompanyTarget, Settings
from src.storage.db import init_db, list_filings
from src.watcher.bse_client import BSEClient, build_bse_pdf_urls
from src.watcher.deduplicator import FilingDeduplicator, compute_filing_id
from src.watcher.http_session import ExchangeHttpSession, ExchangeScraperError, InvalidPdfError
from src.watcher.ingester import WatcherIngester
from src.watcher.models import (
    DiscoveredFiling,
    extract_quarter_label,
    is_concall_transcript,
    parse_bse_date,
    parse_nse_date,
)
from src.watcher.nse_client import NSEClient

TCS_TARGET = CompanyTarget(
    company_name="Tata Consultancy Services Ltd",
    nse_symbol="TCS",
    bse_scrip="532540",
    sector="IT",
)

HDFC_TARGET = CompanyTarget(
    company_name="HDFC Bank Ltd",
    nse_symbol="HDFCBANK",
    bse_scrip="500180",
    sector="Banking",
)


async def _no_sleep(_: float) -> None:
    return None


def test_concall_keyword_filtering_and_quarters() -> None:
    """Filter accepts concall transcripts and rejects schedules, audio links, and AGMs."""
    assert is_concall_transcript(
        "Analysts/Institutional Investor Meet/Con. Call Updates",
        "Tata Consultancy Services Limited has informed the Exchange about Transcript",
    )
    assert is_concall_transcript(
        "Earnings Call Transcript",
        "Verbatim call proceedings for Q2 FY27",
    )
    assert not is_concall_transcript(
        "Analysts/Institutional Investor Meet/Con. Call Updates",
        "Company has informed the Exchange about Schedule of meet",
    )
    assert not is_concall_transcript(
        "Analysts/Institutional Investor Meet/Con. Call Updates",
        "Company has informed the Exchange about Link of Recording",
    )
    assert not is_concall_transcript(
        "Shareholder Meeting",
        "Transcript of 79th Annual General Meeting (AGM)",
    )
    assert not is_concall_transcript(
        "Analysts Meet",
        "Prior intimation and schedule of conference call (transcript will follow)",
    )
    assert is_concall_transcript(
        "Analysts Meet",
        "Prior intimation ref: Transcript of conference call enclosed",
    )

    assert extract_quarter_label("Earnings call for Q3 FY2027") == "Q3 FY27"
    assert extract_quarter_label("quarter ended June 30, 2026") == "Q1 FY27"
    assert extract_quarter_label("six-month period ended September 30, 2026") == "Q2 FY27"
    assert extract_quarter_label("nine months ended December 31, 2026") == "Q3 FY27"
    assert extract_quarter_label("year ended March 31, 2026") == "Q4 FY26"
    assert extract_quarter_label("General corporate update") == ""


def test_date_parsers_and_url_helpers() -> None:
    """NSE and BSE date parsers normalize formats cleanly and reject invalid inputs."""
    assert parse_nse_date("14-Oct-2026 16:00:08") == "2026-10-14"
    assert parse_nse_date("2026-10-14") == "2026-10-14"
    with pytest.raises(ValueError):
        parse_nse_date("not-a-date")

    assert parse_bse_date("2026-10-14T15:55:38.44") == "2026-10-14"
    assert parse_bse_date("14/10/2026 12:00") == "2026-10-14"
    with pytest.raises(ValueError):
        parse_bse_date("bad-date")

    live, hist = build_bse_pdf_urls("sample.pdf")
    assert live.endswith("/AttachLive/sample.pdf")
    assert hist.endswith("/AttachHis/sample.pdf")


async def test_http_session_cookie_rewarm_retries_and_pdf_fallback(tmp_path: Path) -> None:
    """Session warms cookies, re-warms on 403, honors Retry-After on 429, and validates PDFs."""
    warmup_hits = 0
    api_hits = 0
    sleeps: list[float] = []

    async def record_sleep(delay: float) -> None:
        sleeps.append(delay)

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal warmup_hits, api_hits
        path = request.url.path
        if path == "/warmup":
            warmup_hits += 1
            return httpx.Response(200, text="<html>ok</html>")
        if path == "/api/data":
            api_hits += 1
            if api_hits == 1:
                return httpx.Response(403, text="Forbidden")
            if api_hits == 2:
                return httpx.Response(429, headers={"Retry-After": "2"}, text="Slow down")
            return httpx.Response(200, json={"ok": True})
        if path == "/api/bad-json":
            return httpx.Response(200, text="not-json")
        if path == "/api/bad-400":
            return httpx.Response(400, text="Bad request")
        if path == "/pdf/live.pdf":
            return httpx.Response(404, text="Moved to AttachHis")
        if path == "/pdf/hist.pdf":
            return httpx.Response(200, content=b"%PDF-1.7\nvalid transcript bytes")
        if path == "/pdf/html-block.pdf":
            return httpx.Response(200, content=b"<html>Access Denied</html>")
        if path == "/pdf/empty.pdf":
            return httpx.Response(200, content=b"")
        return httpx.Response(500)

    transport = httpx.MockTransport(handler)
    async with ExchangeHttpSession(
        warmup_url="https://example.com/warmup",
        default_referer="https://example.com/",
        transport=transport,
        sleep_func=record_sleep,
        max_retries=3,
    ) as session:
        result = await session.get_json("https://example.com/api/data")
        assert result == {"ok": True}
        # 1 initial warm-up + 1 forced re-warm after 403
        assert warmup_hits == 2
        assert sleeps[1] == 2.0

        with pytest.raises(ExchangeScraperError, match="Non-JSON"):
            await session.get_json("https://example.com/api/bad-json")

        with pytest.raises(ExchangeScraperError, match="HTTP 400"):
            await session.get_json("https://example.com/api/bad-400")

        dest = tmp_path / "transcript.pdf"
        saved = await session.download_pdf(
            "https://example.com/pdf/live.pdf",
            dest,
            fallback_url="https://example.com/pdf/hist.pdf",
        )
        assert saved == dest
        assert dest.read_bytes().startswith(b"%PDF-1.7")

        with pytest.raises(InvalidPdfError):
            await session.download_pdf(
                "https://example.com/pdf/html-block.pdf",
                tmp_path / "bad.pdf",
            )
        assert not (tmp_path / "bad.pdf").exists()

        with pytest.raises(InvalidPdfError):
            await session.download_pdf(
                "https://example.com/pdf/empty.pdf",
                tmp_path / "empty.pdf",
            )


async def test_http_session_transport_error_exhaustion(tmp_path: Path) -> None:
    """Transport errors retry up to `max_retries` and raise `ExchangeScraperError` cleanly."""

    def failing_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/warmup":
            return httpx.Response(403, text="Warmup warning")
        raise httpx.ConnectError("network down", request=request)

    async with ExchangeHttpSession(
        warmup_url="https://example.com/warmup",
        default_referer="https://example.com/",
        transport=httpx.MockTransport(failing_handler),
        sleep_func=_no_sleep,
        max_retries=1,
    ) as session:
        with pytest.raises(ExchangeScraperError, match="after retries"):
            await session.get_json("https://example.com/api")

        with pytest.raises(ExchangeScraperError, match="PDF transport error"):
            await session.download_pdf("https://example.com/doc.pdf", tmp_path / "doc.pdf")


async def test_deduplicator_cross_exchange_and_db(tmp_path: Path) -> None:
    """Same concall filed on BSE at night and NSE next morning is deduplicated to 1 record."""
    db_path = tmp_path / "pipeline.db"
    await init_db(db_path)
    dedup = FilingDeduplicator(db_path, date_window_days=2)

    bse_filing = DiscoveredFiling(
        company_name=TCS_TARGET.company_name,
        nse_symbol="",
        bse_scrip="532540",
        quarter="Q2 FY27",
        call_date="2026-10-14",
        source="BSE",
        source_url="https://www.bseindia.com/xml-data/corpfiling/AttachLive/tcs.pdf",
    )
    nse_next_day = DiscoveredFiling(
        company_name=TCS_TARGET.company_name,
        nse_symbol="TCS",
        bse_scrip="532540",
        quarter="Q2 FY27",
        call_date="2026-10-15",
        source="NSE",
        source_url="https://nsearchives.nseindia.in/corporate/tcs.pdf",
    )

    unique = await dedup.filter_new_filings([bse_filing, nse_next_day])
    assert len(unique) == 1
    assert compute_filing_id("TCS", "532540", "2026-10-14").startswith("tcs-2026-10-14-")


async def test_end_to_end_ingester_deduplicates_nse_and_bse(tmp_path: Path) -> None:
    """WatcherIngester polls NSE + BSE, deduplicates TCS, downloads once, and isolates errors."""
    pdf_downloads: list[str] = []

    def nse_handler(request: httpx.Request) -> httpx.Response:
        if "corporate-filings-announcements" in request.url.path:
            return httpx.Response(200, text="<html>nse</html>")
        if request.url.path == "/api/corporate-announcements":
            sym = request.url.params.get("symbol")
            if sym == "HDFCBANK":
                return httpx.Response(500, text="NSE temporary outage for HDFCBANK")
            return httpx.Response(
                200,
                json=[
                    "ignore-non-dict",
                    {
                        "symbol": "TCS",
                        "desc": "Analysts/Institutional Investor Meet/Con. Call Updates",
                        "attchmntText": "Schedule of meet",
                        "attchmntFile": "https://nsearchives.nseindia.in/corporate/sched.pdf",
                        "an_dt": "10-Oct-2026 12:00:00",
                    },
                    {
                        "symbol": "TCS",
                        "desc": "Analysts/Institutional Investor Meet/Con. Call Updates",
                        "attchmntText": "TCS has informed the Exchange about Transcript Q2 FY27",
                        "attchmntFile": "https://nsearchives.nseindia.in/corporate/tcs_q2.pdf",
                        "an_dt": "14-Oct-2026 16:00:08",
                        "seq_id": "NSE-101",
                    },
                    {
                        "symbol": "TCS",
                        "desc": "Analysts/Institutional Investor Meet/Con. Call Updates",
                        "attchmntText": "Transcript with bad date",
                        "attchmntFile": "https://nsearchives.nseindia.in/corporate/bad.pdf",
                        "an_dt": "invalid-date",
                    },
                    {
                        "symbol": "TCS",
                        "desc": "Transcript",
                        "attchmntText": "No pdf attachment",
                        "attchmntFile": "",
                        "an_dt": "14-Oct-2026 16:00:08",
                    },
                ],
            )
        if request.url.path.endswith("tcs_q2.pdf"):
            pdf_downloads.append(str(request.url))
            return httpx.Response(200, content=b"%PDF-1.7\nTCS concall transcript")
        return httpx.Response(404)

    def bse_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/":
            return httpx.Response(200, text="<html>bse</html>")
        if "AnnSubCategoryGetData" in request.url.path:
            scrip = request.url.params.get("strScrip")
            if scrip == "532540":
                return httpx.Response(
                    200,
                    json={
                        "Table": [
                            {
                                "NEWSID": "BSE-999",
                                "SCRIP_CD": 532540,
                                "NEWSSUB": "Regulation 30-Earnings Call Transcript",
                                "HEADLINE": "Transcript for quarter ended September 30, 2026",
                                "NEWS_DT": "2026-10-14T15:55:38.44",
                                "ATTACHMENTNAME": "bse_tcs_q2.pdf",
                            },
                            {
                                "NEWSID": "BSE-BAD-DT",
                                "NEWSSUB": "Earnings Call Transcript",
                                "HEADLINE": "Transcript",
                                "NEWS_DT": "invalid",
                                "ATTACHMENTNAME": "bad.pdf",
                            },
                            {
                                "NEWSID": "BSE-NO-PDF",
                                "NEWSSUB": "Earnings Call Transcript",
                                "HEADLINE": "Transcript",
                                "NEWS_DT": "2026-10-14T15:55:38.44",
                                "ATTACHMENTNAME": "",
                            },
                        ]
                    },
                )
            # HDFCBANK succeeds on BSE even though NSE failed with 500!
            return httpx.Response(
                200,
                json={
                    "Table": [
                        {
                            "NEWSID": "BSE-HDFC-1",
                            "SCRIP_CD": 500180,
                            "NEWSSUB": "Regulation 30-Earnings Call Transcript",
                            "HEADLINE": "Transcript of Q2 FY27 earnings call",
                            "NEWS_DT": "2026-10-19T18:00:00",
                            "ATTACHMENTNAME": "hdfc_q2.pdf",
                        }
                    ]
                },
            )
        if request.url.path.endswith("hdfc_q2.pdf"):
            pdf_downloads.append(str(request.url))
            return httpx.Response(200, content=b"%PDF-1.7\nHDFC Bank concall transcript")
        return httpx.Response(404)

    nse_session = ExchangeHttpSession(
        warmup_url="https://www.nseindia.com/companies-listing/corporate-filings-announcements",
        default_referer="https://www.nseindia.com/",
        transport=httpx.MockTransport(nse_handler),
        sleep_func=_no_sleep,
        max_retries=0,
    )
    bse_session = ExchangeHttpSession(
        warmup_url="https://www.bseindia.com/",
        default_referer="https://www.bseindia.com/",
        transport=httpx.MockTransport(bse_handler),
        sleep_func=_no_sleep,
        max_retries=0,
    )

    settings = Settings(
        data_dir=tmp_path,
        raw_transcripts_dir=tmp_path / "raw_transcripts",
        samples_dir=tmp_path / "samples",
        db_path=tmp_path / "pipeline.db",
    )

    async with (
        NSEClient(session=nse_session, sleep_func=_no_sleep) as nse_client,
        BSEClient(session=bse_session, sleep_func=_no_sleep) as bse_client,
        WatcherIngester(
            settings,
            watchlist=(TCS_TARGET, HDFC_TARGET),
            nse_client=nse_client,
            bse_client=bse_client,
            inter_request_delay=0.0,
        ) as ingester,
    ):
        first_run = await ingester.poll_once(
            lookback_days=60,
            today=date(2026, 11, 1),
        )
        # TCS (filed on both NSE & BSE) downloaded ONCE from NSE + HDFCBANK downloaded ONCE from BSE
        assert len(first_run) == 2
        assert len(pdf_downloads) == 2
        sources = {res.filing.nse_symbol: res.filing.source for res in first_run}
        assert sources == {"TCS": "NSE", "HDFCBANK": "BSE"}

        # Re-polling immediately must yield 0 new downloads (SQLite deduplication)
        second_run = await ingester.poll_once(
            lookback_days=60,
            today=date(2026, 11, 1),
        )
        assert second_run == []
        assert len(pdf_downloads) == 2

    stored = await list_filings(settings.db_path)
    assert len(stored) == 2


async def test_edge_cases_malformed_exchange_payloads_and_pdf_retry(tmp_path: Path) -> None:
    """Cover malformed NSE/BSE shapes, PDF 403 retry, and download error isolation."""
    pdf_attempts = 0

    def edge_handler(request: httpx.Request) -> httpx.Response:
        nonlocal pdf_attempts
        path = request.url.path
        if path in ("/warmup", "/"):
            return httpx.Response(200, text="ok")
        if path == "/api/corporate-announcements":
            return httpx.Response(200, json={"unexpected": "dict"})
        if "AnnSubCategoryGetData" in path:
            if request.url.params.get("strScrip") == "532540":
                return httpx.Response(200, json=["unexpected-list"])
            return httpx.Response(
                200,
                json={
                    "Table": [
                        "skip-str",
                        {
                            "NEWSID": "BSE-1",
                            "NEWSSUB": "Schedule of Analyst Meet",
                            "HEADLINE": "Schedule only",
                            "NEWS_DT": "2026-10-20T10:00:00",
                            "ATTACHMENTNAME": "sched.pdf",
                        },
                        {
                            "NEWSID": "BSE-2",
                            "NEWSSUB": "Earnings Call Transcript",
                            "HEADLINE": "Transcript Q2 FY27",
                            "NEWS_DT": "2026-10-20T10:00:00",
                            "ATTACHMENTNAME": "missing_everywhere.pdf",
                        },
                    ]
                },
            )
        if path.endswith("flaky.pdf"):
            pdf_attempts += 1
            if pdf_attempts == 1:
                return httpx.Response(403, headers={"Retry-After": "not-a-number"})
            return httpx.Response(200, content=b"%PDF-1.7\nrecovered")
        return httpx.Response(404)

    session = ExchangeHttpSession(
        warmup_url="https://example.com/warmup",
        default_referer="https://example.com/",
        transport=httpx.MockTransport(edge_handler),
        sleep_func=_no_sleep,
        max_retries=2,
    )
    recovered = await session.download_pdf("https://example.com/flaky.pdf", tmp_path / "ok.pdf")
    assert recovered.exists()

    nse = NSEClient(session=session, sleep_func=_no_sleep)
    bse = BSEClient(session=session, sleep_func=_no_sleep)

    # Non-list NSE and non-dict BSE raise caught ExchangeScraperError inside fetch_watchlist
    assert await nse.fetch_watchlist((TCS_TARGET,), inter_request_delay=0.01) == []
    assert await bse.fetch_watchlist((TCS_TARGET,), inter_request_delay=0.01) == []

    # Future `from_date > today` clamps safely and failed PDF download does not crash poll_once
    assert (
        await bse.fetch_company_filings(
            HDFC_TARGET,
            from_date=date(2026, 12, 10),
            to_date=date(2026, 12, 20),
            today=date(2026, 11, 1),
        )
        != []
    )

    settings = Settings(
        data_dir=tmp_path,
        raw_transcripts_dir=tmp_path / "raw",
        samples_dir=tmp_path / "samples",
        db_path=tmp_path / "edge.db",
    )
    ingester = WatcherIngester(
        settings,
        watchlist=(HDFC_TARGET,),
        nse_client=nse,
        bse_client=bse,
        inter_request_delay=0.0,
    )
    assert await ingester.poll_once(max_downloads=1) == []
    await session.aclose()
