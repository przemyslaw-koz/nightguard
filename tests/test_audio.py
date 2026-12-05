"""Tests for alarm audio playback (winsound mocked)."""

from __future__ import annotations

from pathlib import Path

from nightguard.audio import AlarmAudio, PlaybackPurpose


class FakeWinsound:
    def __init__(self) -> None:
        self.calls: list[tuple[str | None, int]] = []
        self.fail_paths: set[str] = set()
        self.fail_all = False

    def __call__(self, sound: str | None, flags: int) -> None:
        if self.fail_all:
            raise RuntimeError("synthetic playback failure")
        if sound is not None and sound in self.fail_paths:
            raise RuntimeError("synthetic selected sound failure")
        self.calls.append((sound, flags))


def _audio(tmp_path: Path, fake: FakeWinsound, preferred: Path | None = None) -> AlarmAudio:
    wav = preferred or (tmp_path / "emergency_alarm.wav")
    if not wav.exists():
        wav.write_bytes(b"RIFF")
    fallback = tmp_path / "emergency_alarm.wav"
    if not fallback.exists():
        fallback.write_bytes(b"RIFF")
    return AlarmAudio(
        wav,
        fallback_path=fallback,
        play_sound=fake,
        snd_filename=1,
        snd_async=2,
        snd_loop=4,
        snd_purge=8,
        snd_nodefault=16,
    )


def test_start_plays_once_and_is_idempotent(tmp_path: Path) -> None:
    fake = FakeWinsound()
    audio = _audio(tmp_path, fake)
    assert audio.start() is True
    assert audio.start() is True
    assert len([c for c in fake.calls if c[0] is not None]) == 1
    assert fake.calls[0][1] == 1 | 2 | 4 | 16
    assert audio.playing is True
    assert audio.error is None


def test_stop_is_idempotent(tmp_path: Path) -> None:
    fake = FakeWinsound()
    audio = _audio(tmp_path, fake)
    audio.start()
    audio.stop()
    audio.stop()
    assert audio.playing is False
    assert audio.requested is False
    assert any(call[0] is None and call[1] == 8 for call in fake.calls)


def test_missing_audio_asset_sets_error(tmp_path: Path) -> None:
    missing = tmp_path / "missing.wav"
    fallback_missing = tmp_path / "also_missing.wav"
    fake = FakeWinsound()
    audio = AlarmAudio(
        missing,
        fallback_path=fallback_missing,
        play_sound=fake,
        snd_filename=1,
        snd_async=2,
        snd_loop=4,
        snd_purge=8,
        snd_nodefault=16,
    )
    assert audio.start() is False
    assert audio.playing is False
    assert audio.error is not None
    assert "AUDIO PLAYBACK ERROR" in audio.error


def test_playback_failure_sets_error(tmp_path: Path) -> None:
    fake = FakeWinsound()
    fake.fail_all = True
    audio = _audio(tmp_path, fake)
    assert audio.start() is False
    assert audio.error is not None
    assert "AUDIO PLAYBACK ERROR" in audio.error


def test_shutdown_stops_playback(tmp_path: Path) -> None:
    fake = FakeWinsound()
    audio = _audio(tmp_path, fake)
    audio.start()
    audio.shutdown()
    assert audio.playing is False
    assert audio.requested is False


def test_preview_cannot_interrupt_real_alarm(tmp_path: Path) -> None:
    fake = FakeWinsound()
    audio = _audio(tmp_path, fake)
    real = tmp_path / "real.wav"
    preview = tmp_path / "preview.wav"
    real.write_bytes(b"RIFF")
    preview.write_bytes(b"RIFF")
    audio.start_real(real)
    result = audio.start_preview(preview)
    assert result.ignored is True
    assert audio.active_purpose == PlaybackPurpose.REAL_ALARM
    assert audio.sound_path == real


def test_real_alarm_interrupts_preview(tmp_path: Path) -> None:
    fake = FakeWinsound()
    audio = _audio(tmp_path, fake)
    real = tmp_path / "real.wav"
    preview = tmp_path / "preview.wav"
    real.write_bytes(b"RIFF")
    preview.write_bytes(b"RIFF")
    preview_result = audio.start_preview(preview)
    assert preview_result.ok
    real_result = audio.start_real(real)
    assert real_result.ok
    assert audio.active_purpose == PlaybackPurpose.REAL_ALARM
    assert audio.sound_path == real


def test_obsolete_preview_timeout_cannot_stop_real(tmp_path: Path) -> None:
    fake = FakeWinsound()
    audio = _audio(tmp_path, fake)
    preview = tmp_path / "preview.wav"
    real = tmp_path / "real.wav"
    preview.write_bytes(b"RIFF")
    real.write_bytes(b"RIFF")
    token = audio.start_preview(preview).token
    audio.start_real(real)
    audio.stop_preview(token)
    assert audio.active_purpose == PlaybackPurpose.REAL_ALARM
    assert audio.playing is True


def test_stop_preview_does_not_stop_real(tmp_path: Path) -> None:
    fake = FakeWinsound()
    audio = _audio(tmp_path, fake)
    real = tmp_path / "real.wav"
    real.write_bytes(b"RIFF")
    audio.start_real(real)
    audio.stop_preview()
    assert audio.active_purpose == PlaybackPurpose.REAL_ALARM


def test_selected_sound_failure_falls_back(tmp_path: Path) -> None:
    preferred = tmp_path / "broken.wav"
    preferred.write_bytes(b"RIFF")
    fallback = tmp_path / "emergency_alarm.wav"
    fallback.write_bytes(b"RIFF")
    fake = FakeWinsound()
    fake.fail_paths.add(str(preferred))
    audio = AlarmAudio(
        preferred,
        fallback_path=fallback,
        play_sound=fake,
        snd_filename=1,
        snd_async=2,
        snd_loop=4,
        snd_purge=8,
        snd_nodefault=16,
    )
    result = audio.start_real(preferred, fallback_path=fallback)
    assert result.ok is True
    assert result.using_fallback is True
    assert result.warning is not None
    assert audio.sound_path == fallback
