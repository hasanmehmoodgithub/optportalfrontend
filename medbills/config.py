"""Runtime configuration loaded from environment variables and optional `.env`."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

_ENV_FILE = Path(__file__).resolve().parent.parent / ".env"


def load_dotenv(path: Path | None = None) -> None:
    """Load KEY=VALUE pairs from `.env` into os.environ (does not override)."""
    env_path = path or _ENV_FILE
    if not env_path.is_file():
        return
    try:
        text = env_path.read_text(encoding="utf-8")
    except OSError:
        return
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip("'").strip('"')
        if key and key not in os.environ:
            os.environ[key] = value


def upsert_env_file(updates: dict[str, str], path: Path | None = None) -> Path:
    """Create or update keys in `.env`, preserving unrelated lines."""
    env_path = path or _ENV_FILE
    existing: list[str] = []
    if env_path.is_file():
        existing = env_path.read_text(encoding="utf-8").splitlines()

    seen: set[str] = set()
    rewritten: list[str] = []
    for line in existing:
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            key = stripped.split("=", 1)[0].strip()
            if key in updates:
                rewritten.append(f"{key}={updates[key]}")
                seen.add(key)
                continue
        rewritten.append(line)

    for key, value in updates.items():
        if key not in seen:
            rewritten.append(f"{key}={value}")

    env_path.write_text("\n".join(rewritten).rstrip() + "\n", encoding="utf-8")
    return env_path


def _env(name: str, default: str | None = None) -> str | None:
    value = os.environ.get(name)
    if value is None or value == "":
        return default
    return value


def _env_float(name: str, default: float) -> float:
    raw = _env(name)
    return float(raw) if raw is not None else default


def _env_int(name: str, default: int) -> int:
    raw = _env(name)
    return int(raw) if raw is not None else default


def _env_bool(name: str, default: bool) -> bool:
    raw = _env(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    extract_url: str
    match_url: str
    extract_api_key: str | None
    match_api_key: str | None
    db_path: Path
    min_field_matches: int
    name_similarity: float
    date_tolerance_days: int
    date_dayfirst: bool
    max_candidates: int
    top_k: int
    match_threshold: float
    server_token: str | None
    cors_origins: list[str]
    upload_dir: Path
    max_upload_mb: int

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024

    @property
    def extract_key_configured(self) -> bool:
        return bool(self.extract_api_key)

    @property
    def match_key_configured(self) -> bool:
        return bool(self.match_api_key)


def load_settings(*, reload_dotenv: bool = True) -> Settings:
    if reload_dotenv:
        load_dotenv()
    shared_key = _env("MEDBILLS_API_KEY")
    cors_raw = _env(
        "MEDBILLS_CORS_ORIGINS",
        "http://localhost:3000,http://localhost:5173",
    )
    origins = [part.strip() for part in (cors_raw or "").split(",") if part.strip()]
    return Settings(
        extract_url=_env(
            "MEDBILLS_EXTRACT_URL",
            "http://142.86.120.73:8001/extract",
        )
        or "http://142.86.120.73:8001/extract",
        match_url=_env(
            "MEDBILLS_MATCH_URL",
            "https://jazzred-msa-stg.jazz.com.pk/image_matching/v1/match",
        )
        or "https://jazzred-msa-stg.jazz.com.pk/image_matching/v1/match",
        extract_api_key=_env("MEDBILLS_EXTRACT_API_KEY", shared_key),
        match_api_key=_env("MEDBILLS_MATCH_API_KEY", shared_key),
        db_path=Path(_env("MEDBILLS_DB", "medbills.db") or "medbills.db"),
        min_field_matches=_env_int("MEDBILLS_MIN_FIELD_MATCHES", 2),
        name_similarity=_env_float("MEDBILLS_NAME_SIMILARITY", 0.85),
        date_tolerance_days=_env_int("MEDBILLS_DATE_TOLERANCE_DAYS", 1),
        date_dayfirst=_env_bool("MEDBILLS_DATE_DAYFIRST", True),
        max_candidates=_env_int("MEDBILLS_MAX_CANDIDATES", 20),
        top_k=_env_int("MEDBILLS_TOP_K", 5),
        match_threshold=_env_float("MEDBILLS_MATCH_THRESHOLD", 0.5),
        server_token=_env("MEDBILLS_SERVER_TOKEN"),
        cors_origins=origins,
        upload_dir=Path(_env("MEDBILLS_UPLOAD_DIR", "./uploads") or "./uploads"),
        max_upload_mb=_env_int("MEDBILLS_MAX_UPLOAD_MB", 20),
    )
