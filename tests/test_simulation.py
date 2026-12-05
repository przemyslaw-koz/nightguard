"""Tests for simulation mode isolation and alarm integration."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

from nightguard.alarm import AlarmState, LowGlucoseAlarm
from nightguard.database import FetchStatus
from nightguard.models import build_snapshot
from nightguard.monitor import ConnectionStatus, MeasurementStatus, MonitoringWorker
from nightguard.settings import AppSettings, load_settings, save_settings
from nightguard.simulation import SimulationDataSource


NOW = datetime(2026, 12, 5, 18, 0, 0, tzinfo=timezone.utc)


def test_simulation_never_creates_mongo_client() -> None:
    with patch("nightguard.database.MongoClient") as mongo_cls:
        source = SimulationDataSource(clock=lambda: NOW)
        source.inject_reading(70, previous_glucose=80)
        result = source.fetch_latest(now=NOW)
        assert result.status == FetchStatus.OK
        mongo_cls.assert_not_called()


def test_simulation_never_accesses_keyring() -> None:
    with patch("nightguard.credentials.keyring") as keyring_mod:
        source = SimulationDataSource(clock=lambda: NOW)
        source.inject_reading(90)
        source.fetch_latest(now=NOW)
        assert keyring_mod.get_password.call_count == 0
        assert keyring_mod.set_password.call_count == 0


def test_simulation_uses_real_alarm_evaluation() -> None:
    source = SimulationDataSource(clock=lambda: NOW)
    alarm = LowGlucoseAlarm(80)
    snapshot = source.inject_reading(70, previous_glucose=90)
    result = source.fetch_latest(now=NOW)
    transition = alarm.evaluate(
        snapshot=result.snapshot,
        measurement_status=MeasurementStatus.AVAILABLE,
        connection_status=ConnectionStatus.CONNECTED,
        reading=result.reading,
    )
    assert transition.state == AlarmState.ACTIVE
    assert snapshot.current_reading.glucose_mg_dl == 70


def test_simulated_recovery_clears_alarm() -> None:
    source = SimulationDataSource(clock=lambda: NOW)
    alarm = LowGlucoseAlarm(80)
    source.inject_reading(70, minutes_ago=2, previous_glucose=90)
    low = source.fetch_latest(now=NOW)
    alarm.evaluate(
        snapshot=low.snapshot,
        measurement_status=MeasurementStatus.AVAILABLE,
        connection_status=ConnectionStatus.CONNECTED,
        reading=low.reading,
    )
    source.inject_reading(95, minutes_ago=0.5, previous_glucose=70)
    recovery = source.fetch_latest(now=NOW)
    transition = alarm.evaluate(
        snapshot=recovery.snapshot,
        measurement_status=MeasurementStatus.AVAILABLE,
        connection_status=ConnectionStatus.CONNECTED,
        reading=recovery.reading,
    )
    assert transition.state == AlarmState.ARMED
    assert transition.stopped_playback is True


def test_simulated_connectivity_failure_does_not_clear_active_alarm() -> None:
    source = SimulationDataSource(clock=lambda: NOW)
    alarm = LowGlucoseAlarm(80)
    source.inject_reading(65, minutes_ago=1)
    low = source.fetch_latest(now=NOW)
    alarm.evaluate(
        snapshot=low.snapshot,
        measurement_status=MeasurementStatus.AVAILABLE,
        connection_status=ConnectionStatus.CONNECTED,
        reading=low.reading,
    )
    source.inject_connectivity_failure()
    worker = MonitoringWorker(
        source,
        generation=1,
        poll_interval_seconds=60,
        clock=lambda: NOW,
    )
    worker._poll_once()
    updates = worker.drain_updates()
    latest = updates[-1]
    transition = alarm.evaluate(
        snapshot=latest.snapshot,
        measurement_status=latest.measurement_status,
        connection_status=latest.connection_status,
        reading=latest.reading,
    )
    assert latest.connection_status == ConnectionStatus.CONNECTION_LOST
    assert transition.state == AlarmState.ACTIVE


def test_simulation_settings_are_isolated(tmp_path: Path) -> None:
    live = tmp_path / "live" / "settings.json"
    sim = tmp_path / "sim" / "settings.json"
    save_settings(
        AppSettings(database_name="nightscout", low_glucose_threshold_mg_dl=70),
        path=live,
    )
    save_settings(
        AppSettings(database_name="nightscout", low_glucose_threshold_mg_dl=90),
        path=sim,
    )
    assert load_settings(live).low_glucose_threshold_mg_dl == 70
    assert load_settings(sim).low_glucose_threshold_mg_dl == 90
