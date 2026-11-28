"""Stage 1: NSE and BSE concall filing watcher, deduplicator, and ingester."""

from src.watcher.bse_client import BSEClient, build_bse_pdf_urls
from src.watcher.deduplicator import FilingDeduplicator, compute_filing_id
from src.watcher.http_session import ExchangeHttpSession, ExchangeScraperError, InvalidPdfError
from src.watcher.ingester import IngestedFilingResult, WatcherIngester
from src.watcher.models import DiscoveredFiling, extract_quarter_label, is_concall_transcript
from src.watcher.nse_client import NSEClient

__all__ = [
    "BSEClient",
    "DiscoveredFiling",
    "ExchangeHttpSession",
    "ExchangeScraperError",
    "FilingDeduplicator",
    "IngestedFilingResult",
    "InvalidPdfError",
    "NSEClient",
    "WatcherIngester",
    "build_bse_pdf_urls",
    "compute_filing_id",
    "extract_quarter_label",
    "is_concall_transcript",
]
