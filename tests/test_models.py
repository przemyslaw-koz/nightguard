"""Tests for glucose measurement parsing, delta, and direction helpers."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from nightguard.models import (
    CLOCK_SKEW_TOLERANCE,
    DEFAULT_STALE_THRESHOLD,
    DIRECTION_DISPLAY,
    GlucoseReading,
    MeasurementValidationError,
    build_snapshot,
    direction_glyph,
    format_age,
    format_delta,
    format_interval,
    is_stale,
    measurement_age,
    normalize_direction,
    parse_sgv_document,
)


NOW = datetime(2026, 12, 5, 16, 0, 0, tzinfo=timezone.utc)
# Synthetic Unix ms for NOW - 2 minutes.
SYNTHETIC_DATE_MS = int((NOW - timedelta(minutes=2)).timestamp() * 1000)


def test_valid_glucose_measurement() -> None:
    reading = parse_sgv_document(
        {"type": "sgv", "sgv": 124, "date": SYNTHETIC_DATE_MS, "direction": "Flat"},
        now=NOW,
    )
    assert reading.glucose_mg_dl == 124
    assert reading.measured_at == NOW - timedelta(minutes=2)
    assert reading.measured_at.tzinfo == timezone.utc
    assert reading.direction == "Flat"


def test_unix_milliseconds_converted_to_utc() -> None:
    millis = 1_700_000_000_000
    reading = parse_sgv_document(
        {"type": "sgv", "sgv": 100, "date": millis},
        now=datetime.fromtimestamp(millis / 1000 + 60, tz=timezone.utc),
    )
    assert reading.measured_at == datetime(2023, 11, 14, 22, 13, 20, tzinfo=timezone.utc)


def test_missing_sgv_field() -> None:
    with pytest.raises(MeasurementValidationError, match="sgv"):
        parse_sgv_document({"type": "sgv", "date": SYNTHETIC_DATE_MS}, now=NOW)


def test_missing_date_field() -> None:
    with pytest.raises(MeasurementValidationError, match="date"):
        parse_sgv_document({"type": "sgv", "sgv": 120}, now=NOW)


@pytest.mark.parametrize(
    "sgv",
    [None, "abc", float("nan"), float("inf"), 0, -5, 1001, True, "", 12.5],
)
def test_invalid_glucose_value(sgv: object) -> None:
    with pytest.raises(MeasurementValidationError, match="glucose"):
        parse_sgv_document({"type": "sgv", "sgv": sgv, "date": SYNTHETIC_DATE_MS}, now=NOW)


@pytest.mark.parametrize(
    "date_value",
    [None, "abc", float("nan"), -1, True, "", object()],
)
def test_invalid_timestamp(date_value: object) -> None:
    with pytest.raises(MeasurementValidationError, match="timestamp|Timestamp"):
        parse_sgv_document({"type": "sgv", "sgv": 100, "date": date_value}, now=NOW)


def test_future_timestamp_rejected() -> None:
    future = NOW + CLOCK_SKEW_TOLERANCE + timedelta(seconds=1)
    millis = int(future.timestamp() * 1000)
    with pytest.raises(MeasurementValidationError, match="future"):
        parse_sgv_document({"type": "sgv", "sgv": 100, "date": millis}, now=NOW)


def test_timestamp_within_clock_skew_allowed() -> None:
    skew = NOW + CLOCK_SKEW_TOLERANCE - timedelta(seconds=1)
    millis = int(skew.timestamp() * 1000)
    reading = parse_sgv_document({"type": "sgv", "sgv": 100, "date": millis}, now=NOW)
    assert reading.glucose_mg_dl == 100


def test_measurement_age_calculation() -> None:
    reading = GlucoseReading(glucose_mg_dl=110, measured_at=NOW - timedelta(minutes=3))
    assert measurement_age(reading, now=NOW) == timedelta(minutes=3)


def test_stale_measurement_detection() -> None:
    fresh = GlucoseReading(glucose_mg_dl=110, measured_at=NOW - timedelta(minutes=2))
    stale = GlucoseReading(
        glucose_mg_dl=110,
        measured_at=NOW - DEFAULT_STALE_THRESHOLD - timedelta(seconds=1),
    )
    assert is_stale(fresh, now=NOW) is False
    assert is_stale(stale, now=NOW) is True


def test_format_age() -> None:
    assert format_age(timedelta(seconds=2)) == "just now"
    assert format_age(timedelta(minutes=2)) == "2 min ago"
    assert "h" in format_age(timedelta(hours=3, minutes=5))


def test_missing_direction_does_not_invalidate_reading() -> None:
    reading = parse_sgv_document(
        {"type": "sgv", "sgv": 124, "date": SYNTHETIC_DATE_MS},
        now=NOW,
    )
    assert reading.direction is None
    assert reading.glucose_mg_dl == 124


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("DoubleUp", "↑↑"),
        ("SingleUp", "↑"),
        ("FortyFiveUp", "↗"),
        ("Flat", "→"),
        ("FortyFiveDown", "↘"),
        ("SingleDown", "↓"),
        ("DoubleDown", "↓↓"),
        (None, None),
        ("", None),
        ("NONE", None),
        ("NOT COMPUTABLE", None),
        ("RATE OUT OF RANGE", None),
        ("SomethingElse", None),
    ],
)
def test_direction_mapping(raw: object, expected: str | None) -> None:
    normalized = normalize_direction(raw)
    assert direction_glyph(normalized) == expected
    if expected is not None:
        assert normalized in DIRECTION_DISPLAY


def test_positive_delta() -> None:
    current = GlucoseReading(125, NOW)
    previous = GlucoseReading(120, NOW - timedelta(minutes=5))
    snapshot = build_snapshot(current, previous)
    assert snapshot.delta_mg_dl == 5
    assert format_delta(snapshot.delta_mg_dl) == "+5"
    assert snapshot.interval_seconds == 300


def test_negative_delta() -> None:
    current = GlucoseReading(115, NOW)
    previous = GlucoseReading(122, NOW - timedelta(minutes=5))
    snapshot = build_snapshot(current, previous)
    assert snapshot.delta_mg_dl == -7
    assert format_delta(snapshot.delta_mg_dl) == "-7"


def test_zero_delta() -> None:
    current = GlucoseReading(124, NOW)
    previous = GlucoseReading(124, NOW - timedelta(minutes=5))
    snapshot = build_snapshot(current, previous)
    assert snapshot.delta_mg_dl == 0
    assert format_delta(snapshot.delta_mg_dl) == "0"


def test_missing_previous_measurement() -> None:
    current = GlucoseReading(124, NOW, direction="Flat")
    snapshot = build_snapshot(current, None)
    assert snapshot.delta_mg_dl is None
    assert snapshot.interval_seconds is None
    assert format_delta(None) == "—"
    assert format_interval(None) == "Previous reading unavailable"
    assert current.direction == "Flat"


def test_non_positive_interval_rejects_delta() -> None:
    current = GlucoseReading(124, NOW)
    previous = GlucoseReading(120, NOW)  # same timestamp
    snapshot = build_snapshot(current, previous)
    assert snapshot.delta_mg_dl is None
    assert snapshot.interval_seconds is None


def test_irregular_measurement_interval() -> None:
    current = GlucoseReading(130, NOW)
    previous = GlucoseReading(118, NOW - timedelta(minutes=17, seconds=30))
    snapshot = build_snapshot(current, previous)
    assert snapshot.interval_seconds == 17 * 60 + 30
    assert "17 min 30 sec" in format_interval(snapshot.interval_seconds)


def test_zero_delta_does_not_imply_flat_direction() -> None:
    current = GlucoseReading(124, NOW, direction=None)
    previous = GlucoseReading(124, NOW - timedelta(minutes=5))
    snapshot = build_snapshot(current, previous)
    assert snapshot.delta_mg_dl == 0
    assert direction_glyph(snapshot.current_reading.direction) is None
