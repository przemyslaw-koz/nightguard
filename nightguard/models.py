"""Glucose measurement model and validation helpers."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from math import isfinite
from typing import Any, Mapping


# Provisional development defaults — visual indication only, not clinical alarms.
DEFAULT_STALE_THRESHOLD = timedelta(minutes=10)
# Allow a small clock skew so slightly-ahead device clocks are not rejected.
CLOCK_SKEW_TOLERANCE = timedelta(minutes=5)

# Practical CGM bounds for rejecting clearly impossible values (not clinical ranges).
_MIN_GLUCOSE_MG_DL = 1
_MAX_GLUCOSE_MG_DL = 1000

# Nightscout direction → display glyph. Independent of delta.
DIRECTION_DISPLAY: dict[str, str] = {
    "DoubleUp": "↑↑",
    "SingleUp": "↑",
    "FortyFiveUp": "↗",
    "Flat": "→",
    "FortyFiveDown": "↘",
    "SingleDown": "↓",
    "DoubleDown": "↓↓",
}

_UNAVAILABLE_DIRECTIONS = {
    "NONE",
    "NOT COMPUTABLE",
    "RATE OUT OF RANGE",
}


class MeasurementValidationError(ValueError):
    """Raised when a Nightscout document cannot be turned into a valid reading."""


@dataclass(frozen=True)
class GlucoseReading:
    """A single glucose measurement. Timestamps are timezone-aware UTC."""

    glucose_mg_dl: int
    measured_at: datetime
    direction: str | None = None

    def __post_init__(self) -> None:
        if self.measured_at.tzinfo is None:
            raise MeasurementValidationError("measured_at must be timezone-aware UTC")
        # Normalize to UTC for consistent comparisons.
        object.__setattr__(self, "measured_at", self.measured_at.astimezone(timezone.utc))


@dataclass(frozen=True)
class GlucoseSnapshot:
    """Coherent current/previous pair from one polling cycle."""

    current_reading: GlucoseReading
    previous_reading: GlucoseReading | None = None
    delta_mg_dl: int | None = None
    interval_seconds: int | None = None


def parse_sgv_document(
    document: Mapping[str, Any] | None,
    *,
    now: datetime | None = None,
) -> GlucoseReading:
    """Parse a Nightscout SGV entry into a GlucoseReading.

    Expected synthetic shape::

        {"type": "sgv", "sgv": 124, "date": 1796468400000, "direction": "Flat"}

    ``date`` is interpreted as Unix time in milliseconds.
    Missing or unsupported ``direction`` does not invalidate the reading.
    """
    if document is None:
        raise MeasurementValidationError("Missing measurement document")

    if "sgv" not in document:
        raise MeasurementValidationError("Missing sgv field")
    if "date" not in document:
        raise MeasurementValidationError("Missing date field")

    glucose = _parse_glucose(document["sgv"])
    measured_at = _parse_measured_at(document["date"], now=now)
    direction = normalize_direction(document.get("direction"))
    return GlucoseReading(
        glucose_mg_dl=glucose,
        measured_at=measured_at,
        direction=direction,
    )


def normalize_direction(raw: Any) -> str | None:
    """Return a known Nightscout direction string, or None if unavailable."""
    if raw is None:
        return None
    if not isinstance(raw, str):
        return None
    cleaned = raw.strip()
    if not cleaned:
        return None
    if cleaned in DIRECTION_DISPLAY:
        return cleaned
    if cleaned.upper() in _UNAVAILABLE_DIRECTIONS:
        return None
    # Unknown values are treated as unavailable, not as a hard validation error.
    return None


def direction_glyph(direction: str | None) -> str | None:
    """Map a Nightscout direction to a display glyph, or None if unavailable."""
    if direction is None:
        return None
    return DIRECTION_DISPLAY.get(direction)


def build_snapshot(
    current: GlucoseReading,
    previous: GlucoseReading | None,
) -> GlucoseSnapshot:
    """Build a snapshot with delta/interval when the previous reading is usable."""
    if previous is None:
        return GlucoseSnapshot(current_reading=current)

    interval = current.measured_at - previous.measured_at
    interval_seconds = int(interval.total_seconds())
    if interval_seconds <= 0:
        # Non-positive intervals must not produce a delta.
        return GlucoseSnapshot(current_reading=current)

    delta = current.glucose_mg_dl - previous.glucose_mg_dl
    return GlucoseSnapshot(
        current_reading=current,
        previous_reading=previous,
        delta_mg_dl=delta,
        interval_seconds=interval_seconds,
    )


def format_delta(delta_mg_dl: int | None) -> str:
    """Format delta for display. None becomes an unavailable dash — never fake zero."""
    if delta_mg_dl is None:
        return "—"
    if delta_mg_dl > 0:
        return f"+{delta_mg_dl}"
    return str(delta_mg_dl)


def format_interval(interval_seconds: int | None) -> str:
    """Format the actual interval between distinct measurements."""
    if interval_seconds is None or interval_seconds <= 0:
        return "Previous reading unavailable"
    minutes, seconds = divmod(interval_seconds, 60)
    if minutes < 60:
        if seconds == 0:
            return f"Since previous reading · {minutes} min"
        return f"Since previous reading · {minutes} min {seconds} sec"
    hours, minutes = divmod(minutes, 60)
    if minutes == 0:
        return f"Since previous reading · {hours} h"
    return f"Since previous reading · {hours} h {minutes} min"


def measurement_age(reading: GlucoseReading, *, now: datetime | None = None) -> timedelta:
    """Return how old the measurement is relative to ``now`` (UTC)."""
    current = _ensure_utc(now or datetime.now(timezone.utc))
    age = current - reading.measured_at
    return age if age >= timedelta(0) else timedelta(0)


def is_stale(
    reading: GlucoseReading,
    *,
    now: datetime | None = None,
    threshold: timedelta = DEFAULT_STALE_THRESHOLD,
) -> bool:
    """Return True when the measurement age exceeds the freshness threshold."""
    return measurement_age(reading, now=now) > threshold


def format_age(age: timedelta) -> str:
    """Format a measurement age for display."""
    total_seconds = int(age.total_seconds())
    if total_seconds < 60:
        return "just now" if total_seconds < 5 else f"{total_seconds} sec ago"
    total_minutes = total_seconds // 60
    if total_minutes < 60:
        return f"{total_minutes} min ago"
    hours = total_minutes // 60
    minutes = total_minutes % 60
    if hours < 48:
        if minutes == 0:
            return f"{hours} h ago"
        return f"{hours} h {minutes} min ago"
    days = hours // 24
    return f"{days} d ago"


def _parse_glucose(raw: Any) -> int:
    if isinstance(raw, bool) or raw is None:
        raise MeasurementValidationError("Invalid glucose value")
    try:
        if isinstance(raw, str):
            raw = raw.strip()
            if not raw:
                raise MeasurementValidationError("Invalid glucose value")
            value = float(raw)
        elif isinstance(raw, (int, float)):
            value = float(raw)
        else:
            raise MeasurementValidationError("Invalid glucose value")
    except (TypeError, ValueError) as exc:
        raise MeasurementValidationError("Invalid glucose value") from exc

    if not isfinite(value):
        raise MeasurementValidationError("Invalid glucose value")
    if not value.is_integer() and abs(value - round(value)) > 1e-9:
        # Nightscout SGV values are whole mg/dL; reject unexpected fractions.
        raise MeasurementValidationError("Invalid glucose value")

    glucose = int(round(value))
    if glucose < _MIN_GLUCOSE_MG_DL or glucose > _MAX_GLUCOSE_MG_DL:
        raise MeasurementValidationError("Invalid glucose value")
    return glucose


def _parse_measured_at(raw: Any, *, now: datetime | None) -> datetime:
    if isinstance(raw, bool) or raw is None:
        raise MeasurementValidationError("Invalid timestamp")
    try:
        if isinstance(raw, str):
            raw = raw.strip()
            if not raw:
                raise MeasurementValidationError("Invalid timestamp")
            millis = float(raw)
        elif isinstance(raw, (int, float)):
            millis = float(raw)
        else:
            raise MeasurementValidationError("Invalid timestamp")
    except (TypeError, ValueError) as exc:
        raise MeasurementValidationError("Invalid timestamp") from exc

    if not isfinite(millis) or millis < 0:
        raise MeasurementValidationError("Invalid timestamp")

    try:
        measured_at = datetime.fromtimestamp(millis / 1000.0, tz=timezone.utc)
    except (OverflowError, OSError, ValueError) as exc:
        raise MeasurementValidationError("Invalid timestamp") from exc

    current = _ensure_utc(now or datetime.now(timezone.utc))
    if measured_at > current + CLOCK_SKEW_TOLERANCE:
        raise MeasurementValidationError("Timestamp is in the future")
    return measured_at


def _ensure_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        raise MeasurementValidationError("now must be timezone-aware UTC")
    return value.astimezone(timezone.utc)
