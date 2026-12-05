"""Tests for sound catalog, WAV validation, custom import, and random selection."""

from __future__ import annotations

import struct
import wave
from pathlib import Path

import pytest

from nightguard.sounds import (
    BUILTIN_SOUNDS,
    EMERGENCY_SOUND_ID,
    EpisodeSoundPicker,
    SoundValidationError,
    custom_sound_path,
    import_custom_wav,
    list_builtin_ids,
    normalize_sound_id,
    resolve_playback_path,
    validate_wav_file,
)
from scripts.generate_alarm_sound import GENERATORS, write_wav


def _write_pcm_wav(path: Path, *, frames: int = 1000) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "w") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(22050)
        handle.writeframes(b"\x00\x00" * frames)
    return path


def test_builtin_catalog_registered() -> None:
    ids = list_builtin_ids()
    assert ids == ["emergency", "fire", "industrial", "pulsating"]
    assert {sound.sound_id for sound in BUILTIN_SOUNDS} == set(ids)
    for sound in BUILTIN_SOUNDS:
        assert sound.display_name
        assert sound.filename.endswith(".wav")
        assert sound.asset_path.name == sound.filename


def test_normalize_unsupported_falls_back_to_emergency() -> None:
    assert normalize_sound_id(None) == EMERGENCY_SOUND_ID
    assert normalize_sound_id("nope") == EMERGENCY_SOUND_ID
    assert normalize_sound_id("fire") == "fire"


def test_generated_wavs_are_valid_pcm(tmp_path: Path) -> None:
    for filename, generator in GENERATORS.items():
        path = tmp_path / filename
        write_wav(path, generator())
        validate_wav_file(path)
        with wave.open(str(path), "rb") as handle:
            assert handle.getcomptype() in {"NONE", "not compressed"}
            assert handle.getsampwidth() == 2
            assert handle.getnframes() > 0


def test_missing_asset_detected(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    missing = tmp_path / "missing.wav"
    with pytest.raises(SoundValidationError, match="does not exist"):
        validate_wav_file(missing)


def test_valid_custom_wav_copied_and_survives_source_removal(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    source = _write_pcm_wav(tmp_path / "source.wav")
    destination = import_custom_wav(source, simulation=True)
    assert destination == custom_sound_path(simulation=True)
    assert destination.is_file()
    source.unlink()
    validate_wav_file(destination)


def test_reject_non_wav_and_malformed(tmp_path: Path) -> None:
    text = tmp_path / "x.txt"
    text.write_text("nope", encoding="utf-8")
    with pytest.raises(SoundValidationError):
        validate_wav_file(text)

    bad = tmp_path / "bad.wav"
    bad.write_bytes(b"not-a-wav")
    with pytest.raises(SoundValidationError):
        validate_wav_file(bad)


def test_resolve_invalid_custom_falls_back(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    # Ensure emergency asset exists for fallback path resolution in tests by
    # pointing builtin dir via temporary generated emergency file copy is hard;
    # resolve_playback_path returns emergency_path() object even if missing.
    path, warning = resolve_playback_path(
        alarm_sound_id="fire",
        custom_sound_enabled=True,
        simulation=True,
    )
    assert warning is not None
    assert "custom" in warning.lower() or "Emergency" in warning
    assert path.name == "emergency_alarm.wav"


def test_random_avoids_immediate_repeat() -> None:
    picker = EpisodeSoundPicker(rng=_SequenceRng(["fire", "industrial", "pulsating"]))
    first = picker.begin_episode(
        random_mode=True,
        preferred_sound_id="emergency",
        available_ids=["emergency", "fire", "industrial", "pulsating"],
    )
    assert first == "fire"
    # Repeated begin during active episode is stable.
    assert picker.begin_episode(random_mode=True, preferred_sound_id="emergency") == "fire"
    picker.end_episode()
    second = picker.begin_episode(
        random_mode=True,
        preferred_sound_id="emergency",
        available_ids=["emergency", "fire", "industrial", "pulsating"],
    )
    assert second != "fire"
    assert second == "industrial"


def test_preview_does_not_change_history() -> None:
    picker = EpisodeSoundPicker(rng=_SequenceRng(["fire", "industrial"]))
    preview = picker.preview_choice(random_mode=True, preferred_sound_id="emergency")
    assert preview == "fire"
    assert picker.last_episode_sound_id is None
    assert picker.active_episode_sound_id is None


class _SequenceRng:
    def __init__(self, values: list[str]) -> None:
        self._values = list(values)

    def choice(self, seq: list[str]) -> str:
        while self._values:
            value = self._values.pop(0)
            if value in seq:
                return value
        return seq[0]
