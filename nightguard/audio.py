"""Windows alarm audio playback via winsound."""

from __future__ import annotations

from pathlib import Path
from typing import Callable, Protocol


class PlaySoundFn(Protocol):
    def __call__(self, sound: str | None, flags: int) -> bool | None: ...


def default_sound_path() -> Path:
    """Resolve the default alarm WAV relative to the package, not CWD."""
    return Path(__file__).resolve().parent.parent / "assets" / "sounds" / "emergency_alarm.wav"


class AlarmAudio:
    """Idempotent async looping WAV playback for the low glucose alarm."""

    def __init__(
        self,
        sound_path: Path | None = None,
        *,
        play_sound: PlaySoundFn | None = None,
        snd_filename: int | None = None,
        snd_async: int | None = None,
        snd_loop: int | None = None,
        snd_purge: int | None = None,
    ) -> None:
        self._sound_path = Path(sound_path) if sound_path is not None else default_sound_path()
        self._play_sound = play_sound
        self._snd_filename = snd_filename
        self._snd_async = snd_async
        self._snd_loop = snd_loop
        self._snd_purge = snd_purge

        self._requested = False
        self._playing = False
        self._error: str | None = None

    @property
    def requested(self) -> bool:
        return self._requested

    @property
    def playing(self) -> bool:
        return self._playing

    @property
    def error(self) -> str | None:
        return self._error

    @property
    def sound_path(self) -> Path:
        return self._sound_path

    def start(self) -> bool:
        """Start looping playback. Idempotent. Returns True when playback is active."""
        if self._requested and self._playing and self._error is None:
            return True

        self._requested = True
        self._error = None

        if not self._sound_path.is_file():
            self._playing = False
            self._error = "AUDIO PLAYBACK ERROR: alarm sound file is missing."
            return False

        try:
            play = self._resolve_play_sound()
            flags = (
                self._resolve_flag("SND_FILENAME", self._snd_filename)
                | self._resolve_flag("SND_ASYNC", self._snd_async)
                | self._resolve_flag("SND_LOOP", self._snd_loop)
            )
            play(str(self._sound_path), flags)
        except Exception:  # noqa: BLE001 — never expose raw audio/OS details
            self._playing = False
            self._error = "AUDIO PLAYBACK ERROR: unable to start alarm sound."
            return False

        self._playing = True
        self._error = None
        return True

    def stop(self) -> None:
        """Stop playback. Idempotent."""
        self._requested = False
        if not self._playing and self._error is None:
            # Still attempt purge once if a previous start may have left audio running.
            pass
        try:
            play = self._resolve_play_sound()
            purge = self._resolve_flag("SND_PURGE", self._snd_purge)
            play(None, purge)
        except Exception:  # noqa: BLE001
            # Stopping should not raise into the GUI; clear local state anyway.
            pass
        self._playing = False
        # Keep last error visible if start failed; clear only after successful stop request
        # when we had been playing. Spec: do not falsely indicate success after failure.
        if self._error and "missing" not in self._error.lower():
            # Retain missing-file errors until a later successful start.
            pass

    def shutdown(self) -> None:
        """Stop playback for application exit."""
        self.stop()
        self._error = None

    def clear_error(self) -> None:
        self._error = None

    def _resolve_play_sound(self) -> PlaySoundFn:
        if self._play_sound is not None:
            return self._play_sound
        import winsound

        return winsound.PlaySound

    def _resolve_flag(self, name: str, override: int | None) -> int:
        if override is not None:
            return override
        import winsound

        return int(getattr(winsound, name))
