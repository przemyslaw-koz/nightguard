"""Windows alarm audio playback via winsound (real alarm + preview)."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Protocol

from nightguard.sounds import emergency_path


class PlaybackPurpose(str, Enum):
    REAL_ALARM = "real_alarm"
    PREVIEW = "preview"


class PlaySoundFn(Protocol):
    def __call__(self, sound: str | None, flags: int) -> bool | None: ...


@dataclass(frozen=True)
class PlaybackResult:
    ok: bool
    purpose: PlaybackPurpose | None
    token: int | None = None
    path: Path | None = None
    using_fallback: bool = False
    warning: str | None = None
    error: str | None = None
    ignored: bool = False  # e.g. preview ignored because real alarm owns audio


@dataclass
class _Session:
    purpose: PlaybackPurpose
    token: int
    path: Path
    using_fallback: bool = False
    warning: str | None = None


class AlarmAudio:
    """Async looping WAV playback with explicit REAL_ALARM vs PREVIEW ownership."""

    def __init__(
        self,
        sound_path: Path | None = None,
        *,
        fallback_path: Path | None = None,
        play_sound: PlaySoundFn | None = None,
        snd_filename: int | None = None,
        snd_async: int | None = None,
        snd_loop: int | None = None,
        snd_purge: int | None = None,
        snd_nodefault: int | None = None,
    ) -> None:
        self._default_path = Path(sound_path) if sound_path is not None else emergency_path()
        self._fallback_path = Path(fallback_path) if fallback_path is not None else emergency_path()
        self._play_sound = play_sound
        self._snd_filename = snd_filename
        self._snd_async = snd_async
        self._snd_loop = snd_loop
        self._snd_purge = snd_purge
        self._snd_nodefault = snd_nodefault

        self._session: _Session | None = None
        self._next_token = 1
        self._error: str | None = None
        self._warning: str | None = None

    @property
    def requested(self) -> bool:
        return self._session is not None and self._session.purpose == PlaybackPurpose.REAL_ALARM

    @property
    def playing(self) -> bool:
        return self._session is not None

    @property
    def active_purpose(self) -> PlaybackPurpose | None:
        return None if self._session is None else self._session.purpose

    @property
    def active_token(self) -> int | None:
        return None if self._session is None else self._session.token

    @property
    def error(self) -> str | None:
        return self._error

    @property
    def warning(self) -> str | None:
        return self._warning

    @property
    def using_fallback(self) -> bool:
        return bool(self._session and self._session.using_fallback)

    @property
    def sound_path(self) -> Path:
        if self._session is not None:
            return self._session.path
        return self._default_path

    def start(self) -> bool:
        """Legacy helper: start a real alarm using the constructor default path."""
        result = self.start_real(self._default_path)
        return result.ok

    def stop(self) -> None:
        """Legacy helper: stop real alarm playback (does not stop a preview)."""
        self.stop_real()

    def start_real(
        self,
        path: Path,
        *,
        fallback_path: Path | None = None,
        config_warning: str | None = None,
    ) -> PlaybackResult:
        """Start continuous real-alarm playback. Interrupts an active preview."""
        if (
            self._session is not None
            and self._session.purpose == PlaybackPurpose.REAL_ALARM
            and self._error is None
        ):
            # Idempotent while a real alarm already owns the audio device.
            return PlaybackResult(
                ok=True,
                purpose=PlaybackPurpose.REAL_ALARM,
                token=self._session.token,
                path=self._session.path,
                using_fallback=self._session.using_fallback,
                warning=self._session.warning or self._warning,
            )

        # Real alarm always preempts preview.
        if self._session is not None and self._session.purpose == PlaybackPurpose.PREVIEW:
            self._purge()
            self._session = None

        fallback = fallback_path or self._fallback_path
        return self._start_with_fallback(
            purpose=PlaybackPurpose.REAL_ALARM,
            preferred=Path(path),
            fallback=Path(fallback),
            config_warning=config_warning,
        )

    def start_preview(
        self,
        path: Path,
        *,
        fallback_path: Path | None = None,
        config_warning: str | None = None,
    ) -> PlaybackResult:
        """Start preview playback unless a real alarm already owns audio."""
        if self._session is not None and self._session.purpose == PlaybackPurpose.REAL_ALARM:
            return PlaybackResult(
                ok=False,
                purpose=PlaybackPurpose.REAL_ALARM,
                token=self._session.token,
                path=self._session.path,
                ignored=True,
                warning="Sound test unavailable while a real glucose alarm is active.",
            )

        if self._session is not None and self._session.purpose == PlaybackPurpose.PREVIEW:
            self._purge()
            self._session = None

        fallback = fallback_path or self._fallback_path
        return self._start_with_fallback(
            purpose=PlaybackPurpose.PREVIEW,
            preferred=Path(path),
            fallback=Path(fallback),
            config_warning=config_warning,
        )

    def stop_preview(self, token: int | None = None) -> None:
        """Stop preview only. Never stops a real alarm.

        If ``token`` is provided, stop only when it matches the active preview session.
        """
        if self._session is None:
            return
        if self._session.purpose != PlaybackPurpose.PREVIEW:
            return
        if token is not None and token != self._session.token:
            return
        self._purge()
        self._session = None
        # Keep configuration warnings; clear hard errors that belonged to preview.
        if self._error and "AUDIO PLAYBACK ERROR" in self._error:
            self._error = None

    def stop_real(self) -> None:
        """Stop real-alarm playback. Does nothing if only a preview is active."""
        if self._session is None:
            return
        if self._session.purpose != PlaybackPurpose.REAL_ALARM:
            return
        self._purge()
        self._session = None

    def shutdown(self) -> None:
        """Stop any playback for application exit."""
        self._purge()
        self._session = None
        self._error = None
        self._warning = None

    def clear_error(self) -> None:
        self._error = None

    def _start_with_fallback(
        self,
        *,
        purpose: PlaybackPurpose,
        preferred: Path,
        fallback: Path,
        config_warning: str | None,
    ) -> PlaybackResult:
        self._error = None
        warning = config_warning
        using_fallback = False
        chosen = preferred

        played = self._try_play(chosen)
        if not played:
            if preferred.resolve() != fallback.resolve():
                using_fallback = True
                chosen = fallback
                warning = (
                    (warning + " ") if warning else ""
                ) + "Selected sound failed — using Emergency Siren fallback."
                played = self._try_play(chosen)
            if not played:
                self._session = None
                self._error = "AUDIO PLAYBACK ERROR: unable to start alarm sound."
                self._warning = warning
                return PlaybackResult(
                    ok=False,
                    purpose=None,
                    using_fallback=using_fallback,
                    warning=warning,
                    error=self._error,
                )

        token = self._next_token
        self._next_token += 1
        self._session = _Session(
            purpose=purpose,
            token=token,
            path=chosen,
            using_fallback=using_fallback,
            warning=warning,
        )
        self._warning = warning
        self._error = None
        return PlaybackResult(
            ok=True,
            purpose=purpose,
            token=token,
            path=chosen,
            using_fallback=using_fallback,
            warning=warning,
        )

    def _try_play(self, path: Path) -> bool:
        if not path.is_file():
            return False
        try:
            play = self._resolve_play_sound()
            flags = (
                self._resolve_flag("SND_FILENAME", self._snd_filename)
                | self._resolve_flag("SND_ASYNC", self._snd_async)
                | self._resolve_flag("SND_LOOP", self._snd_loop)
                | self._resolve_nodefault()
            )
            play(str(path), flags)
            return True
        except Exception:  # noqa: BLE001
            return False

    def _purge(self) -> None:
        try:
            play = self._resolve_play_sound()
            purge = self._resolve_flag("SND_PURGE", self._snd_purge)
            play(None, purge)
        except Exception:  # noqa: BLE001
            pass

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

    def _resolve_nodefault(self) -> int:
        if self._snd_nodefault is not None:
            return self._snd_nodefault
        try:
            import winsound

            return int(getattr(winsound, "SND_NODEFAULT", 0))
        except Exception:  # noqa: BLE001
            return 0
