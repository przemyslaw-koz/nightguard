"""Integration-style tests for alarm + audio transitions (no GUI, mocked audio)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from nightguard.alarm import AlarmState, LowGlucoseAlarm
from nightguard.audio import AlarmAudio
from nightguard.models import GlucoseReading, build_snapshot
from nightguard.monitor import ConnectionStatus, MeasurementStatus


NOW = datetime(2026, 12, 5, 18, 0, 0, tzinfo=timezone.utc)


class FakeWinsound:
    def __init__(self) -> None:
        self.calls: list[tuple[str | None, int]] = []

    def __call__(self, sound: str | None, flags: int) -> None:
        self.calls.append((sound, flags))


def _apply(alarm: LowGlucoseAlarm, audio: AlarmAudio, glucose: int, minutes_ago: float):
    reading = GlucoseReading(
        glucose_mg_dl=glucose,
        measured_at=NOW - timedelta(minutes=minutes_ago),
    )
    snapshot = build_snapshot(reading, None)
    transition = alarm.evaluate(
        snapshot=snapshot,
        measurement_status=MeasurementStatus.AVAILABLE,
        connection_status=ConnectionStatus.CONNECTED,
        reading=reading,
    )
    if transition.started_playback:
        audio.start()
    if transition.stopped_playback:
        audio.stop()
    return transition


def test_entering_active_starts_playback_exactly_once(tmp_path: Path) -> None:
    wav = tmp_path / "a.wav"
    wav.write_bytes(b"RIFF")
    fake = FakeWinsound()
    audio = AlarmAudio(
        wav,
        play_sound=fake,
        snd_filename=1,
        snd_async=2,
        snd_loop=4,
        snd_purge=8,
    )
    alarm = LowGlucoseAlarm(80)
    _apply(alarm, audio, 70, 2)
    _apply(alarm, audio, 65, 1)
    start_calls = [c for c in fake.calls if c[0] is not None]
    assert len(start_calls) == 1
    assert alarm.state == AlarmState.ACTIVE


def test_recovery_stops_playback_exactly_once(tmp_path: Path) -> None:
    wav = tmp_path / "a.wav"
    wav.write_bytes(b"RIFF")
    fake = FakeWinsound()
    audio = AlarmAudio(
        wav,
        play_sound=fake,
        snd_filename=1,
        snd_async=2,
        snd_loop=4,
        snd_purge=8,
    )
    alarm = LowGlucoseAlarm(80)
    _apply(alarm, audio, 70, 2)
    _apply(alarm, audio, 95, 0.5)
    stop_calls = [c for c in fake.calls if c[0] is None]
    assert len(stop_calls) == 1
    assert alarm.state == AlarmState.ARMED


def test_new_alarm_after_recovery_starts_playback_again(tmp_path: Path) -> None:
    wav = tmp_path / "a.wav"
    wav.write_bytes(b"RIFF")
    fake = FakeWinsound()
    audio = AlarmAudio(
        wav,
        play_sound=fake,
        snd_filename=1,
        snd_async=2,
        snd_loop=4,
        snd_purge=8,
    )
    alarm = LowGlucoseAlarm(80)
    _apply(alarm, audio, 70, 3)
    _apply(alarm, audio, 95, 2)
    _apply(alarm, audio, 60, 1)
    start_calls = [c for c in fake.calls if c[0] is not None]
    assert len(start_calls) == 2
