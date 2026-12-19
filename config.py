from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

import sys

# ── Load .env ─────────────────────────────────────────────────────────────────
# From source: the project folder. Packaged with PyInstaller: next to
# EarlyAlert.exe (each computer keeps its own database settings there; the
# .env is never built into the app), or %USERPROFILE%\.earlyalert\.env.
if getattr(sys, "frozen", False):
    _CANDIDATES = [Path(sys.executable).resolve().parent / ".env",
                   Path.home() / ".earlyalert" / ".env"]
else:
    _CANDIDATES = [Path(__file__).resolve().parent / ".env"]
_ENV_PATH = next((p for p in _CANDIDATES if p.is_file()), _CANDIDATES[0])
load_dotenv(dotenv_path=_ENV_PATH, override=False)
ENV_FILE: str = str(_ENV_PATH)
ENV_FOUND: bool = _ENV_PATH.is_file()


def _require(key: str) -> str:
    """Return env var or raise a clear error if missing."""
    value = os.getenv(key)
    if value is None:
        raise EnvironmentError(
            f"Required environment variable '{key}' is not set. "
            f"Add it to your .env file."
        )
    return value


def _optional(key: str, default: str) -> str:
    return os.getenv(key, default)


# ── Database ──────────────────────────────────────────────────────────────────
DB_HOST:     str = _optional("DB_HOST",     "localhost")
DB_PORT:     int = int(_optional("DB_PORT", "5432"))
DB_NAME:     str = _optional("DB_NAME",     "testDB")
DB_USER:     str = _optional("DB_USER",     "postgres")
DB_PASSWORD: str = _optional("DB_PASSWORD", "")

# SQLAlchemy URL — prefer an explicit DATABASE_URL override, otherwise build it
DATABASE_URL: str = _optional(
    "DATABASE_URL",
    f"postgresql+psycopg2://{DB_USER}:{DB_PASSWORD}@{DB_HOST}:{DB_PORT}/{DB_NAME}",
)

# ── Model ─────────────────────────────────────────────────────────────────────
# Models are registered in Model Administration (stored in the database);
# the risk cutoffs live in Settings → System Configuration.

# ── Map ───────────────────────────────────────────────────────────────────────
CAMPUS_LAT: float = float(_optional("CAMPUS_LAT", "10.3157"))
CAMPUS_LNG: float = float(_optional("CAMPUS_LNG", "123.8854"))
