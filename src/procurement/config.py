"""Project paths, reporting period and database settings."""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RAW_DIR = ROOT / "data" / "raw"
TRUTH_DIR = ROOT / "data" / "truth"
SQL_DIR = ROOT / "sql"
REPORTS_DIR = ROOT / "reports"

DEFAULT_SEED = 20260331
START_DATE = date(2024, 4, 1)
AS_OF_DATE = date(2026, 3, 31)


def read_env_file(path: Path) -> dict[str, str]:
    """Read KEY=value lines. Missing file means no settings."""
    if not path.exists():
        return {}
    pairs = (
        line.split("=", 1)
        for line in path.read_text(encoding="utf-8").splitlines()
        if "=" in line and not line.lstrip().startswith("#")
    )
    return {key.strip(): value.strip() for key, value in pairs}


@dataclass(frozen=True)
class DatabaseSettings:
    host: str
    port: int
    name: str
    user: str
    password: str

    @classmethod
    def load(cls) -> DatabaseSettings:
        """Environment variables win over the .env file."""
        values = {**read_env_file(ROOT / ".env"), **os.environ}
        password = values.get("PROCUREMENT_DB_PASSWORD")
        if not password:
            raise SystemExit(
                "PROCUREMENT_DB_PASSWORD is not set. Run scripts/setup.ps1, "
                "or copy .env.example to .env and fill it in."
            )
        return cls(
            host=values.get("PROCUREMENT_DB_HOST", "localhost"),
            port=int(values.get("PROCUREMENT_DB_PORT", "5433")),
            name=values.get("PROCUREMENT_DB_NAME", "procurement"),
            user=values.get("PROCUREMENT_DB_USER", "procurement_etl"),
            password=password,
        )

    def connect_args(self) -> dict[str, object]:
        return {
            "host": self.host,
            "port": self.port,
            "dbname": self.name,
            "user": self.user,
            "password": self.password,
        }
