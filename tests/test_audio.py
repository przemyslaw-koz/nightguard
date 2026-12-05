"""Tests for alarm audio playback (winsound mocked)."""

from __future__ import annotations

from pathlib import Path

from nightguard.audio import AlarmAudio


class FakeWinsound:
    def __init__(self) -> None:
        self.calls: list[tuple[str | None, int]] = []
        self.fail = False

    def __call__(self, sound: str | None, flags: int) -> None:
        if self.fail:
            raise RuntimeError("synthetic playback failure")
        self.calls.append((sound, flags))


def test_start_plays_once_and_is_idempotent(tmp_path: Path) -> None:
    wav = tmp_path / "emergency_alarm.wav"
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

    assert audio.start() is True
    assert audio.start() is True
    assert len(fake.calls) == 1
    assert fake.calls[0][0] == str(wav)
    assert fake.calls[0][1] == 1 | 2 | 4
    assert audio.playing is True
    assert audio.error is None


def test_stop_is_idempotent(tmp_path: Path) -> None:
    wav = tmp_path / "emergency_alarm.wav"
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
    audio.start()
    audio.stop()
    audio.stop()
    assert audio.playing is False
    assert audio.requested is False
    assert any(call[0] is None and call[1] == 8 for call in fake.calls)


def test_missing_audio_asset_sets_error(tmp_path: Path) -> None:
    missing = tmp_path / "missing.wav"
    fake = FakeWinsound()
    audio = AlarmAudio(
        missing,
        play_sound=fake,
        snd_filename=1,
        snd_async=2,
        snd_loop=4,
        snd_purge=8,
    )
    assert audio.start() is False
    assert audio.playing is False
    assert audio.error is not None
    assert "AUDIO PLAYBACK ERROR" in audio.error
    assert fake.calls == []


def test_playback_failure_sets_error(tmp_path: Path) -> None:
    wav = tmp_path / "emergency_alarm.wav"
    wav.write_bytes(b"RIFF")
    fake = FakeWinsound()
    fake.fail = True
    audio = AlarmAudio(
        wav,
        play_sound=fake,
        snd_filename=1,
        snd_async=2,
        snd_loop=4,
        snd_purge=8,
    )
    assert audio.start() is False
    assert audio.error is not None
    assert "AUDIO PLAYBACK ERROR" in audio.error


def test_shutdown_stops_playback(tmp_path: Path) -> None:
    wav = tmp_path / "emergency_alarm.wav"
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
    audio.start()
    audio.shutdown()
    assert audio.playing is False
    assert audio.requested is False
