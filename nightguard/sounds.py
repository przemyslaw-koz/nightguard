"""Built-in alarm sound catalog, WAV validation, and custom sound storage."""

from __future__ import annotations

import shutil
import wave
from dataclasses import dataclass
from pathlib import Path

from nightguard.settings import settings_dir

EMERGENCY_SOUND_ID = "emergency"
CUSTOM_SOUND_FILENAME = "custom_alarm.wav"


@dataclass(frozen=True)
class SoundInfo:
    sound_id: str
    display_name: str
    filename: str

    @property
    def asset_path(self) -> Path:
        return builtin_sounds_dir() / self.filename


BUILTIN_SOUNDS: tuple[SoundInfo, ...] = (
    SoundInfo(EMERGENCY_SOUND_ID, "Emergency Siren", "emergency_alarm.wav"),
    SoundInfo("fire", "Fire Alarm", "fire_alarm.wav"),
    SoundInfo("industrial", "Industrial Alarm", "industrial_alarm.wav"),
    SoundInfo("pulsating", "Pulsating Alarm", "pulsating_alarm.wav"),
)

_BUILTIN_BY_ID = {sound.sound_id: sound for sound in BUILTIN_SOUNDS}


class SoundValidationError(ValueError):
    """Raised when a WAV file cannot be used as an alarm sound."""


def builtin_sounds_dir() -> Path:
    return Path(__file__).resolve().parent.parent / "assets" / "sounds"


def custom_sounds_dir(*, simulation: bool = False) -> Path:
    return settings_dir(simulation=simulation) / "sounds"


def custom_sound_path(*, simulation: bool = False) -> Path:
    return custom_sounds_dir(simulation=simulation) / CUSTOM_SOUND_FILENAME


def get_builtin(sound_id: str) -> SoundInfo | None:
    return _BUILTIN_BY_ID.get(sound_id)


def list_builtin_ids() -> list[str]:
    return [sound.sound_id for sound in BUILTIN_SOUNDS]


def normalize_sound_id(sound_id: str | None) -> str:
    """Return a known built-in id, or emergency for missing/unsupported values."""
    if sound_id and sound_id in _BUILTIN_BY_ID:
        return sound_id
    return EMERGENCY_SOUND_ID


def emergency_path() -> Path:
    return _BUILTIN_BY_ID[EMERGENCY_SOUND_ID].asset_path


def resolve_playback_path(
    *,
    alarm_sound_id: str,
    custom_sound_enabled: bool,
    simulation: bool = False,
) -> tuple[Path, str | None]:
    """Resolve the preferred playback path.

    Returns (path, warning). Warning is set when falling back from a bad preference.
    """
    if custom_sound_enabled:
        custom = custom_sound_path(simulation=simulation)
        try:
            validate_wav_file(custom)
            return custom, None
        except SoundValidationError:
            fallback = emergency_path()
            return fallback, "Sound configuration warning: custom WAV unavailable — using Emergency Siren."

    sound_id = normalize_sound_id(alarm_sound_id)
    info = _BUILTIN_BY_ID[sound_id]
    if not info.asset_path.is_file():
        if sound_id != EMERGENCY_SOUND_ID and emergency_path().is_file():
            return (
                emergency_path(),
                f"Sound configuration warning: '{info.display_name}' missing — using Emergency Siren.",
            )
        return info.asset_path, "Sound configuration warning: built-in alarm asset is missing."

    warning = None
    if alarm_sound_id not in (None, "") and alarm_sound_id not in _BUILTIN_BY_ID:
        warning = "Sound configuration warning: unsupported sound id — using Emergency Siren."
    return info.asset_path, warning


def validate_wav_file(path: Path) -> None:
    """Validate that path is an existing readable PCM WAV suitable for winsound."""
    if not path.exists():
        raise SoundValidationError("Selected sound file does not exist.")
    if not path.is_file():
        raise SoundValidationError("Selected sound path is not a file.")
    if path.suffix.lower() != ".wav":
        raise SoundValidationError("Only WAV files are supported.")

    try:
        with wave.open(str(path), "rb") as handle:
            channels = handle.getnchannels()
            sampwidth = handle.getsampwidth()
            framerate = handle.getframerate()
            nframes = handle.getnframes()
            comptype = handle.getcomptype()
    except (OSError, wave.Error) as exc:
        raise SoundValidationError("Malformed or unreadable WAV file.") from exc

    if comptype not in {"NONE", "not compressed"}:
        raise SoundValidationError("Unsupported WAV format. PCM WAV is required.")
    if channels not in {1, 2}:
        raise SoundValidationError("Unsupported WAV channel count.")
    if sampwidth not in {1, 2}:
        raise SoundValidationError("Unsupported WAV sample width. PCM 8-bit or 16-bit is required.")
    if framerate <= 0:
        raise SoundValidationError("Unsupported WAV sample rate.")
    if nframes <= 0:
        raise SoundValidationError("WAV file contains no audio frames.")


def import_custom_wav(source: Path, *, simulation: bool = False) -> Path:
    """Validate and copy a custom WAV into the application-owned sounds directory."""
    validate_wav_file(source)
    destination_dir = custom_sounds_dir(simulation=simulation)
    destination_dir.mkdir(parents=True, exist_ok=True)
    destination = custom_sound_path(simulation=simulation)
    try:
        shutil.copy2(source, destination)
    except OSError as exc:
        raise SoundValidationError("Unable to copy the custom WAV file.") from exc
    validate_wav_file(destination)
    return destination


class EpisodeSoundPicker:
    """Select a built-in sound once per alarm episode (optionally random)."""

    def __init__(self, *, rng=None) -> None:
        import random

        self._rng = rng if rng is not None else random.Random()
        self._last_episode_sound_id: str | None = None
        self._active_episode_sound_id: str | None = None

    @property
    def last_episode_sound_id(self) -> str | None:
        return self._last_episode_sound_id

    @property
    def active_episode_sound_id(self) -> str | None:
        return self._active_episode_sound_id

    def begin_episode(
        self,
        *,
        random_mode: bool,
        preferred_sound_id: str,
        available_ids: list[str] | None = None,
    ) -> str:
        """Choose the sound for a new alarm episode. Idempotent while an episode is active."""
        if self._active_episode_sound_id is not None:
            return self._active_episode_sound_id

        ids = available_ids or list_builtin_ids()
        if not ids:
            chosen = EMERGENCY_SOUND_ID
        elif not random_mode:
            chosen = preferred_sound_id if preferred_sound_id in ids else ids[0]
        else:
            candidates = [sound_id for sound_id in ids if sound_id != self._last_episode_sound_id]
            if not candidates:
                candidates = list(ids)
            chosen = self._rng.choice(candidates)

        self._active_episode_sound_id = chosen
        return chosen

    def end_episode(self) -> None:
        if self._active_episode_sound_id is not None:
            self._last_episode_sound_id = self._active_episode_sound_id
        self._active_episode_sound_id = None

    def preview_choice(
        self,
        *,
        random_mode: bool,
        preferred_sound_id: str,
        available_ids: list[str] | None = None,
    ) -> str:
        """Choose a preview sound without modifying episode history."""
        ids = available_ids or list_builtin_ids()
        if not ids:
            return EMERGENCY_SOUND_ID
        if not random_mode:
            return preferred_sound_id if preferred_sound_id in ids else ids[0]
        candidates = [sound_id for sound_id in ids if sound_id != self._last_episode_sound_id]
        if not candidates:
            candidates = list(ids)
        return self._rng.choice(candidates)
