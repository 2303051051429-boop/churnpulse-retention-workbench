from __future__ import annotations

from datetime import date
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


ROOT_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="CHURNPULSE_", env_file=".env", extra="ignore")

    db_backend: str = "duckdb"  # "duckdb" | "postgres"
    duckdb_path: Path = ROOT_DIR / "data" / "churnpulse.duckdb"
    database_url: str | None = None

    seed: int = 20260417
    n_accounts: int = 2400
    as_of_date: date = date(2026, 6, 30)
    oot_cutoff: date = date(2026, 1, 31)
    artifacts_dir: Path = ROOT_DIR / "artifacts"

    stream_interval_sec: float = 4.0
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173,http://localhost:8080"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def sql_dir(self) -> Path:
        return ROOT_DIR / "sql" / self.db_backend


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
