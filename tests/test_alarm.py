"""Tests for the low glucose alarm state machine."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from nightguard.alarm import AlarmState, LowGlucoseAlarm, validate_threshold
from nightguard.models import GlucoseReading, build_snapshot
from nightguard.monitor import ConnectionStatus, MeasurementStatus


NOW = datetime(2026, 12, 5, 18, 0, 0, tzinfo=timezone.utc)
THRESHOLD = 80


def _reading(glucose: int, minutes_ago: float = 1.0) -> GlucoseReading:
    return GlucoseReading(
        glucose_mg_dl=glucose,
        measured_at=NOW - timedelta(minutes=minutes_ago),
        direction="Flat",
    )


def _eval(
    alarm: LowGlucoseAlarm,
    glucose: int | None,
    *,
    status: MeasurementStatus = MeasurementStatus.AVAILABLE,
    connection: ConnectionStatus = ConnectionStatus.CONNECTED,
    minutes_ago: float = 1.0,
):
    if glucose is None:
        return alarm.evaluate(
            snapshot=None,
            measurement_status=status,
            connection_status=connection,
            reading=None,
        )
    reading = _reading(glucose, minutes_ago=minutes_ago)
    snapshot = build_snapshot(reading, None)
    return alarm.evaluate(
        snapshot=snapshot,
        measurement_status=status,
        connection_status=connection,
        reading=reading,
    )


def test_missing_threshold_is_unconfigured() -> None:
    alarm = LowGlucoseAlarm(None)
    result = _eval(alarm, 70)
    assert result.state == AlarmState.UNCONFIGURED
    assert result.started_playback is False


def test_valid_threshold_is_armed() -> None:
    alarm = LowGlucoseAlarm(THRESHOLD)
    assert alarm.state == AlarmState.ARMED
    result = _eval(alarm, 100)
    assert result.state == AlarmState.ARMED
    assert result.started_playback is False


def test_above_threshold_does_not_activate() -> None:
    alarm = LowGlucoseAlarm(THRESHOLD)
    result = _eval(alarm, 81)
    assert result.state == AlarmState.ARMED


def test_exactly_at_threshold_does_not_activate() -> None:
    # Boundary: activates only when glucose < threshold.
    alarm = LowGlucoseAlarm(THRESHOLD)
    result = _eval(alarm, THRESHOLD)
    assert result.state == AlarmState.ARMED
    assert result.started_playback is False


def test_below_threshold_activates() -> None:
    alarm = LowGlucoseAlarm(THRESHOLD)
    result = _eval(alarm, 79)
    assert result.state == AlarmState.ACTIVE
    assert result.started_playback is True


def test_multiple_low_readings_preserve_active_without_restart() -> None:
    alarm = LowGlucoseAlarm(THRESHOLD)
    first = _eval(alarm, 70, minutes_ago=2)
    second = _eval(alarm, 65, minutes_ago=1)
    assert first.started_playback is True
    assert second.state == AlarmState.ACTIVE
    assert second.started_playback is False


def test_fresh_verified_recovery_returns_to_armed() -> None:
    alarm = LowGlucoseAlarm(THRESHOLD)
    _eval(alarm, 70, minutes_ago=2)
    recovery = _eval(alarm, 90, minutes_ago=0.5)
    assert recovery.state == AlarmState.ARMED
    assert recovery.stopped_playback is True


def test_new_low_after_recovery_starts_new_alarm() -> None:
    alarm = LowGlucoseAlarm(THRESHOLD)
    _eval(alarm, 70, minutes_ago=3)
    _eval(alarm, 90, minutes_ago=2)
    again = _eval(alarm, 60, minutes_ago=1)
    assert again.state == AlarmState.ACTIVE
    assert again.started_playback is True


def test_threshold_change_reevaluates_latest_snapshot() -> None:
    alarm = LowGlucoseAlarm(70)
    _eval(alarm, 75)  # above 70 → armed
    alarm.configure(80)
    result = _eval(alarm, 75)  # below new threshold
    assert result.state == AlarmState.ACTIVE
    assert result.started_playback is True


def test_high_glucose_does_not_trigger_high_alarm() -> None:
    alarm = LowGlucoseAlarm(THRESHOLD)
    result = _eval(alarm, 320)
    assert result.state == AlarmState.ARMED
    assert result.started_playback is False


def test_connection_failure_does_not_clear_active_alarm() -> None:
    alarm = LowGlucoseAlarm(THRESHOLD)
    _eval(alarm, 60, minutes_ago=2)
    result = _eval(
        alarm,
        60,
        status=MeasurementStatus.UNVERIFIED,
        connection=ConnectionStatus.CONNECTION_LOST,
        minutes_ago=2,
    )
    assert result.state == AlarmState.ACTIVE
    assert result.stopped_playback is False


def test_stale_data_does_not_clear_active_alarm() -> None:
    alarm = LowGlucoseAlarm(THRESHOLD)
    _eval(alarm, 60, minutes_ago=2)
    # Stale reading above threshold must not clear.
    result = _eval(
        alarm,
        100,
        status=MeasurementStatus.STALE,
        minutes_ago=15,
    )
    assert result.state == AlarmState.ACTIVE


def test_missing_measurement_does_not_clear_active_alarm() -> None:
    alarm = LowGlucoseAlarm(THRESHOLD)
    _eval(alarm, 60)
    result = _eval(alarm, None, status=MeasurementStatus.NONE)
    assert result.state == AlarmState.ACTIVE


def test_invalid_measurement_does_not_clear_active_alarm() -> None:
    alarm = LowGlucoseAlarm(THRESHOLD)
    _eval(alarm, 60)
    result = _eval(alarm, None, status=MeasurementStatus.INVALID)
    assert result.state == AlarmState.ACTIVE


def test_older_recovery_does_not_clear_newer_alarm() -> None:
    alarm = LowGlucoseAlarm(THRESHOLD)
    _eval(alarm, 60, minutes_ago=1)
    older = _eval(alarm, 100, minutes_ago=10)
    assert older.state == AlarmState.ACTIVE


def test_stale_recovery_does_not_clear_alarm() -> None:
    alarm = LowGlucoseAlarm(THRESHOLD)
    _eval(alarm, 60, minutes_ago=2)
    result = _eval(
        alarm,
        110,
        status=MeasurementStatus.STALE,
        minutes_ago=0.5,
    )
    assert result.state == AlarmState.ACTIVE


def test_unverified_recovery_does_not_clear_alarm() -> None:
    alarm = LowGlucoseAlarm(THRESHOLD)
    _eval(alarm, 60, minutes_ago=2)
    result = _eval(
        alarm,
        110,
        status=MeasurementStatus.UNVERIFIED,
        connection=ConnectionStatus.CONNECTION_LOST,
        minutes_ago=0.5,
    )
    assert result.state == AlarmState.ACTIVE


def test_valid_fresh_recovery_after_reconnection() -> None:
    alarm = LowGlucoseAlarm(THRESHOLD)
    _eval(alarm, 60, minutes_ago=3)
    _eval(
        alarm,
        60,
        status=MeasurementStatus.UNVERIFIED,
        connection=ConnectionStatus.CONNECTION_LOST,
        minutes_ago=3,
    )
    recovery = _eval(alarm, 95, minutes_ago=0.5)
    assert recovery.state == AlarmState.ARMED
    assert recovery.stopped_playback is True


def test_stale_low_reading_activates_alarm() -> None:
    alarm = LowGlucoseAlarm(THRESHOLD)
    result = _eval(
        alarm,
        55,
        status=MeasurementStatus.STALE,
        minutes_ago=15,
    )
    assert result.state == AlarmState.ACTIVE
    assert result.started_playback is True


@pytest.mark.parametrize(
    "raw",
    [None, "", "abc", float("nan"), 0, -1, 1001, 12.5, True],
)
def test_invalid_threshold_rejected(raw: object) -> None:
    with pytest.raises(ValueError):
        validate_threshold(raw)


def test_valid_threshold_accepted() -> None:
    assert validate_threshold("75") == 75
    assert validate_threshold(75) == 75
