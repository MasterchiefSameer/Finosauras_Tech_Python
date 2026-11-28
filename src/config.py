"""Centralized typed configuration and target company watchlist."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class CompanyTarget(BaseModel):
    """Target listed Indian equity monitored across NSE and BSE."""

    model_config = ConfigDict(frozen=True)

    company_name: str
    nse_symbol: str
    bse_scrip: str
    sector: str


DEFAULT_WATCHLIST: tuple[CompanyTarget, ...] = (
    CompanyTarget(
        company_name="Tata Consultancy Services Ltd",
        nse_symbol="TCS",
        bse_scrip="532540",
        sector="IT",
    ),
    CompanyTarget(
        company_name="Infosys Ltd",
        nse_symbol="INFY",
        bse_scrip="500209",
        sector="IT",
    ),
    CompanyTarget(
        company_name="HDFC Bank Ltd",
        nse_symbol="HDFCBANK",
        bse_scrip="500180",
        sector="Banking",
    ),
    CompanyTarget(
        company_name="ICICI Bank Ltd",
        nse_symbol="ICICIBANK",
        bse_scrip="532174",
        sector="Banking",
    ),
    CompanyTarget(
        company_name="Tata Motors Ltd",
        nse_symbol="TATAMOTORS",
        bse_scrip="500570",
        sector="Automotive",
    ),
    CompanyTarget(
        company_name="Maruti Suzuki India Ltd",
        nse_symbol="MARUTI",
        bse_scrip="532500",
        sector="Automotive",
    ),
    CompanyTarget(
        company_name="Sun Pharmaceutical Industries Ltd",
        nse_symbol="SUNPHARMA",
        bse_scrip="524715",
        sector="Pharma",
    ),
    CompanyTarget(
        company_name="Reliance Industries Ltd",
        nse_symbol="RELIANCE",
        bse_scrip="500325",
        sector="Energy",
    ),
)


class Settings(BaseSettings):
    """Runtime settings loaded from environment variables and `.env`."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    llm_provider: Literal["gemini", "groq", "openai"] = "gemini"

    gemini_api_key: str = ""
    gemini_model: str = "gemini-4-hydrogen"

    groq_api_key: str = ""
    groq_model: str = "llama-3.3-70b-versatile"

    openai_api_key: str = ""
    openai_model: str = "gpt-4o-mini"

    @property
    def resolved_gemini_model(self) -> str:
        """Return active Gemini model, upgrading deprecated 1.5/2.0/2.5 names."""
        cleaned = self.gemini_model.strip()
        if cleaned.startswith(("gemini-1.5", "gemini-2.0", "gemini-2.5")):
            return "gemini-4-hydrogen"
        return cleaned or "gemini-4-hydrogen"

    poll_interval_seconds: int = Field(default=30, ge=15)

    host: str = "127.0.0.1"
    port: int = 8000

    data_dir: Path = PROJECT_ROOT / "data"
    raw_transcripts_dir: Path = PROJECT_ROOT / "data" / "raw_transcripts"
    samples_dir: Path = PROJECT_ROOT / "data" / "samples"
    db_path: Path = PROJECT_ROOT / "data" / "pipeline.db"

    tesseract_cmd: str = ""

    def ensure_directories(self) -> None:
        """Create required local runtime directories if they do not exist."""
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.raw_transcripts_dir.mkdir(parents=True, exist_ok=True)
        self.samples_dir.mkdir(parents=True, exist_ok=True)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached singleton application settings."""
    return Settings()
