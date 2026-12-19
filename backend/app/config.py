"""Application configuration and curated conflict-free equity universe."""

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Dict, List

from pydantic_settings import BaseSettings, SettingsConfigDict


PROJECT_ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class UniverseMember:
    ticker: str
    name: str
    etf: str
    sector: str
    cik: str  # 10-digit zero-padded SEC CIK


# Strict allowlist: Top 5 by weighting across XLP, XLI, and XLB
# Excludes Energy (XLE), Utilities (XLU), and Financials (XLF) to avoid conflicts of interest.
CURATED_UNIVERSE: Dict[str, UniverseMember] = {
    # XLP — Consumer Staples
    "WMT": UniverseMember("WMT", "Walmart Inc.", "XLP", "Consumer Staples", "0000104169"),
    "COST": UniverseMember("COST", "Costco Wholesale Corp.", "XLP", "Consumer Staples", "0000909832"),
    "PG": UniverseMember("PG", "Procter & Gamble Co.", "XLP", "Consumer Staples", "0000080424"),
    "KO": UniverseMember("KO", "The Coca-Cola Company", "XLP", "Consumer Staples", "0000021344"),
    "PM": UniverseMember("PM", "Philip Morris International", "XLP", "Consumer Staples", "0001413329"),
    # XLI — Industrials
    "GE": UniverseMember("GE", "GE Aerospace", "XLI", "Industrials", "0000040545"),
    "RTX": UniverseMember("RTX", "RTX Corporation", "XLI", "Industrials", "0000101829"),
    "CAT": UniverseMember("CAT", "Caterpillar Inc.", "XLI", "Industrials", "0000018230"),
    "DE": UniverseMember("DE", "Deere & Company", "XLI", "Industrials", "0000315189"),
    "UNP": UniverseMember("UNP", "Union Pacific Corp.", "XLI", "Industrials", "0000100885"),
    # XLB — Materials
    "LIN": UniverseMember("LIN", "Linde plc", "XLB", "Materials", "0001707925"),
    "NEM": UniverseMember("NEM", "Newmont Corporation", "XLB", "Materials", "0001164727"),
    "VMC": UniverseMember("VMC", "Vulcan Materials Co.", "XLB", "Materials", "0001396009"),
    "ECL": UniverseMember("ECL", "Ecolab Inc.", "XLB", "Materials", "0000031462"),
    "MLM": UniverseMember("MLM", "Martin Marietta Materials", "XLB", "Materials", "0000916076"),
}

ALLOWED_TICKERS: List[str] = list(CURATED_UNIVERSE.keys())


class Settings(BaseSettings):
    sec_user_agent: str = "Fernando Nuno fernando3.nuno@outlook.com"
    fred_api_key: str = ""
    massive_api_key: str = ""
    openai_api_key: str = ""
    brief_access_code: str = "MERTON2026"
    brief_max_per_user: int = 2
    brief_daily_global_cap: int = 20
    database_url: str = f"sqlite:///{PROJECT_ROOT / 'data' / 'merton_kmv.db'}"
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"

    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def cors_origin_list(self) -> List[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
