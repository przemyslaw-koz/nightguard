"""Local non-secret application settings."""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

DEFAULT_DATABASE_NAME = "nightscout"
DEFAULT_POLL_INTERVAL_SECONDS = 30
DEFAULT_ALARM_SOUND_ID = "emergency"


@dataclass(frozen=True)
class AppSettings:
    """Non-secret settings persisted under LOCALAPPDATA."""

    database_name: str = DEFAULT_DATABASE_NAME
    poll_interval_seconds: int = DEFAULT_POLL_INTERVAL_SECONDS
    low_glucose_threshold_mg_dl: int | None = None
    alarm_sound_id: str = DEFAULT_ALARM_SOUND_ID
    custom_sound_enabled: bool = False
    random_alarm_sound: bool = False


class SettingsError(RuntimeError):
    """Raised when settings cannot be loaded or saved."""


def settings_dir(*, simulation: bool = False) -> Path:
    """Return the NightGuard settings directory under LOCALAPPDATA."""
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        base = Path(local_app_data) / "NightGuard"
    else:
        base = Path.home() / "AppData" / "Local" / "NightGuard"
    if simulation:
        return base / "simulation"
    return base


def settings_path(*, simulation: bool = False) -> Path:
    return settings_dir(simulation=simulation) / "settings.json"


def simulation_temp_settings_path() -> Path:
    """Isolated temp settings path for simulation sessions (does not overwrite live)."""
    directory = Path(tempfile.gettempdir()) / "NightGuardSimulation"
    directory.mkdir(parents=True, exist_ok=True)
    return directory / "settings.json"


def load_settings(path: Path | None = None, *, simulation: bool = False) -> AppSettings:
    """Load settings from disk, or return defaults when the file is missing."""
    target = path or settings_path(simulation=simulation)
    if not target.exists():
        return AppSettings()

    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise SettingsError("Unable to read application settings.") from exc

    if not isinstance(raw, dict):
        raise SettingsError("Unable to read application settings.")

    return _from_mapping(raw)


def save_settings(
    settings: AppSettings,
    path: Path | None = None,
    *,
    simulation: bool = False,
) -> None:
    """Persist non-secret settings. Never writes credentials."""
    target = path or settings_path(simulation=simulation)
    payload = {
        "database_name": settings.database_name,
        "poll_interval_seconds": settings.poll_interval_seconds,
        "low_glucose_threshold_mg_dl": settings.low_glucose_threshold_mg_dl,
        "alarm_sound_id": settings.alarm_sound_id,
        "custom_sound_enabled": settings.custom_sound_enabled,
        "random_alarm_sound": settings.random_alarm_sound,
    }
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    except OSError as exc:
        raise SettingsError("Unable to save application settings.") from exc


def with_threshold(settings: AppSettings, threshold_mg_dl: int) -> AppSettings:
    """Return settings with a validated threshold, preserving other fields."""
    from nightguard.alarm import validate_threshold

    validated = validate_threshold(threshold_mg_dl)
    return AppSettings(
        database_name=settings.database_name,
        poll_interval_seconds=settings.poll_interval_seconds,
        low_glucose_threshold_mg_dl=validated,
        alarm_sound_id=settings.alarm_sound_id,
        custom_sound_enabled=settings.custom_sound_enabled,
        random_alarm_sound=settings.random_alarm_sound,
    )


def with_sound_preferences(
    settings: AppSettings,
    *,
    alarm_sound_id: str,
    custom_sound_enabled: bool,
    random_alarm_sound: bool,
) -> AppSettings:
    """Return settings with sound preferences, preserving other fields."""
    from nightguard.sounds import normalize_sound_id

    return AppSettings(
        database_name=settings.database_name,
        poll_interval_seconds=settings.poll_interval_seconds,
        low_glucose_threshold_mg_dl=settings.low_glucose_threshold_mg_dl,
        alarm_sound_id=normalize_sound_id(alarm_sound_id),
        custom_sound_enabled=bool(custom_sound_enabled),
        random_alarm_sound=bool(random_alarm_sound),
    )


def _parse_threshold(raw: Any) -> int | None:
    if raw is None or raw == "":
        return None
    try:
        if isinstance(raw, bool):
            return None
        value = float(raw)
    except (TypeError, ValueError):
        return None
    if value != value or value in (float("inf"), float("-inf")):
        return None
    if not float(value).is_integer() and abs(value - round(value)) > 1e-9:
        return None
    threshold = int(round(value))
    if threshold < 1 or threshold > 1000:
        return None
    return threshold


def _from_mapping(raw: dict[str, Any]) -> AppSettings:
    database_name = raw.get("database_name", DEFAULT_DATABASE_NAME)
    poll_interval = raw.get("poll_interval_seconds", DEFAULT_POLL_INTERVAL_SECONDS)
    threshold_raw = raw.get("low_glucose_threshold_mg_dl", None)
    sound_id_raw = raw.get("alarm_sound_id", DEFAULT_ALARM_SOUND_ID)
    custom_enabled = bool(raw.get("custom_sound_enabled", False))
    random_sound = bool(raw.get("random_alarm_sound", False))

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

    from nightguard.sounds import normalize_sound_id

    sound_id = normalize_sound_id(sound_id_raw if isinstance(sound_id_raw, str) else None)

    return AppSettings(
        database_name=database_name,
        poll_interval_seconds=poll_value,
        low_glucose_threshold_mg_dl=_parse_threshold(threshold_raw),
        alarm_sound_id=sound_id,
        custom_sound_enabled=custom_enabled,
        random_alarm_sound=random_sound,
    )


def settings_as_dict(settings: AppSettings) -> dict[str, Any]:
    """Helper for tests — never includes credentials."""
    return asdict(settings)
