"""Local non-secret application settings."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any


DEFAULT_DATABASE_NAME = "nightscout"
DEFAULT_POLL_INTERVAL_SECONDS = 30


@dataclass(frozen=True)
class AppSettings:
    """Non-secret settings persisted under LOCALAPPDATA."""

    database_name: str = DEFAULT_DATABASE_NAME
    poll_interval_seconds: int = DEFAULT_POLL_INTERVAL_SECONDS


class SettingsError(RuntimeError):
    """Raised when settings cannot be loaded or saved."""


def settings_dir() -> Path:
    """Return the NightGuard settings directory under LOCALAPPDATA."""
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        return Path(local_app_data) / "NightGuard"
    # Fallback for unusual environments; still outside the repository.
    return Path.home() / "AppData" / "Local" / "NightGuard"


def settings_path() -> Path:
    return settings_dir() / "settings.json"


def load_settings(path: Path | None = None) -> AppSettings:
    """Load settings from disk, or return defaults when the file is missing."""
    target = path or settings_path()
    if not target.exists():
        return AppSettings()

    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise SettingsError("Unable to read application settings.") from exc

    if not isinstance(raw, dict):
        raise SettingsError("Unable to read application settings.")

    return _from_mapping(raw)


def save_settings(settings: AppSettings, path: Path | None = None) -> None:
    """Persist non-secret settings. Never writes credentials."""
    target = path or settings_path()
    payload = {
        "database_name": settings.database_name,
        "poll_interval_seconds": settings.poll_interval_seconds,
    }
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    except OSError as exc:
        raise SettingsError("Unable to save application settings.") from exc


def _from_mapping(raw: dict[str, Any]) -> AppSettings:
    database_name = raw.get("database_name", DEFAULT_DATABASE_NAME)
    poll_interval = raw.get("poll_interval_seconds", DEFAULT_POLL_INTERVAL_SECONDS)

    if not isinstance(database_name, str) or not database_name.strip():
        database_name = DEFAULT_DATABASE_NAME
    else:
        database_name = database_name.strip()

    try:
        poll_value = int(poll_interval)
    except (TypeError, ValueError):
        poll_value = DEFAULT_POLL_INTERVAL_SECONDS
    if poll_value < 5:
        poll_value = DEFAULT_POLL_INTERVAL_SECONDS

    return AppSettings(database_name=database_name, poll_interval_seconds=poll_value)


def settings_as_dict(settings: AppSettings) -> dict[str, Any]:
    """Helper for tests — never includes credentials."""
    return asdict(settings)
