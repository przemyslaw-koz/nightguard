"""Dialog for low glucose threshold and alarm sound preferences."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from tkinter import filedialog

import customtkinter as ctk

from nightguard.alarm import validate_threshold
from nightguard.audio import AlarmAudio, PlaybackPurpose
from nightguard.settings import (
    AppSettings,
    SettingsError,
    save_settings,
    with_sound_preferences,
    with_threshold,
)
from nightguard.sounds import (
    BUILTIN_SOUNDS,
    EpisodeSoundPicker,
    SoundValidationError,
    emergency_path,
    import_custom_wav,
    normalize_sound_id,
    resolve_playback_path,
)


PREVIEW_MS = 5000


class AlarmSettingsDialog(ctk.CTkToplevel):
    """Alarm threshold + sound selection with preview controls."""

    def __init__(
        self,
        master: ctk.CTk,
        *,
        settings: AppSettings,
        audio: AlarmAudio,
        sound_picker: EpisodeSoundPicker,
        simulation: bool = False,
        settings_path: Path | None = None,
        real_alarm_active: bool = False,
        on_saved: Callable[[AppSettings], None] | None = None,
    ) -> None:
        super().__init__(master)
        self.title("Alarm settings")
        self.geometry("480x560")
        self.resizable(False, False)
        self.transient(master)
        self.grab_set()

        self._settings = settings
        self._audio = audio
        self._sound_picker = sound_picker
        self._simulation = simulation
        self._settings_path = settings_path
        self._real_alarm_active = real_alarm_active
        self._on_saved = on_saved
        self._preview_token: int | None = None
        self._preview_after_id: str | None = None
        self._pending_custom_source: Path | None = None
        self._draft_sound_id = normalize_sound_id(settings.alarm_sound_id)
        self._draft_custom = bool(settings.custom_sound_enabled)
        self._draft_random = bool(settings.random_alarm_sound)

        self._build()
        self.protocol("WM_DELETE_WINDOW", self._on_cancel)
        self.after(50, lambda: self.threshold_entry.focus_set())
        self._refresh_sound_controls()

    def _build(self) -> None:
        frame = ctk.CTkScrollableFrame(self, fg_color="transparent")
        frame.pack(expand=True, fill="both", padx=16, pady=12)

        ctk.CTkLabel(
            frame,
            text="Low glucose threshold",
            anchor="w",
            font=ctk.CTkFont(size=13),
        ).pack(fill="x")

        row = ctk.CTkFrame(frame, fg_color="transparent")
        row.pack(fill="x", pady=(6, 4))
        self.threshold_entry = ctk.CTkEntry(row, width=120)
        if self._settings.low_glucose_threshold_mg_dl is not None:
            self.threshold_entry.insert(0, str(self._settings.low_glucose_threshold_mg_dl))
        self.threshold_entry.pack(side="left")
        ctk.CTkLabel(
            row,
            text="mg/dL",
            font=ctk.CTkFont(size=13),
            text_color=("gray40", "gray65"),
        ).pack(side="left", padx=(8, 0))

        ctk.CTkLabel(
            frame,
            text="Alarm activates when glucose is strictly below this value.",
            anchor="w",
            font=ctk.CTkFont(size=11),
            text_color=("gray40", "gray65"),
            wraplength=420,
        ).pack(fill="x", pady=(0, 12))

        ctk.CTkLabel(
            frame,
            text="Alarm sound",
            anchor="w",
            font=ctk.CTkFont(size=13),
        ).pack(fill="x")

        self.random_var = ctk.BooleanVar(value=self._draft_random)
        self.random_check = ctk.CTkCheckBox(
            frame,
            text="Random built-in sound for each new alarm episode",
            variable=self.random_var,
            command=self._on_random_toggled,
        )
        self.random_check.pack(anchor="w", pady=(6, 8))

        self.sound_var = ctk.StringVar(value=self._draft_sound_id)
        self._sound_radios: list[ctk.CTkRadioButton] = []
        for sound in BUILTIN_SOUNDS:
            radio = ctk.CTkRadioButton(
                frame,
                text=sound.display_name,
                variable=self.sound_var,
                value=sound.sound_id,
                command=self._on_sound_chosen,
            )
            radio.pack(anchor="w", pady=2)
            self._sound_radios.append(radio)

        custom_row = ctk.CTkFrame(frame, fg_color="transparent")
        custom_row.pack(fill="x", pady=(10, 4))
        self.custom_var = ctk.BooleanVar(value=self._draft_custom)
        self.custom_check = ctk.CTkCheckBox(
            custom_row,
            text="Use custom WAV",
            variable=self.custom_var,
            command=self._on_custom_toggled,
        )
        self.custom_check.pack(side="left")
        self.browse_button = ctk.CTkButton(
            custom_row,
            text="Browse…",
            width=90,
            command=self._on_browse,
        )
        self.browse_button.pack(side="right")

        self.custom_path_label = ctk.CTkLabel(
            frame,
            text=self._custom_status_text(),
            anchor="w",
            font=ctk.CTkFont(size=11),
            text_color=("gray40", "gray65"),
            wraplength=420,
        )
        self.custom_path_label.pack(fill="x", pady=(0, 8))

        preview_row = ctk.CTkFrame(frame, fg_color="transparent")
        preview_row.pack(fill="x", pady=(4, 8))
        self.test_button = ctk.CTkButton(
            preview_row,
            text="Test sound",
            width=110,
            command=self._on_test_sound,
        )
        self.test_button.pack(side="left")
        self.stop_test_button = ctk.CTkButton(
            preview_row,
            text="Stop test",
            width=110,
            fg_color=("gray75", "gray35"),
            command=self._on_stop_test,
        )
        self.stop_test_button.pack(side="left", padx=(8, 0))

        self.preview_label = ctk.CTkLabel(
            frame,
            text="Sound test: idle",
            anchor="w",
            font=ctk.CTkFont(size=12),
            text_color=("gray40", "gray65"),
        )
        self.preview_label.pack(fill="x", pady=(0, 8))

        buttons = ctk.CTkFrame(frame, fg_color="transparent")
        buttons.pack(fill="x", pady=(8, 0))
        ctk.CTkButton(buttons, text="Save", width=100, command=self._on_save).pack(
            side="left"
        )
        ctk.CTkButton(
            buttons,
            text="Cancel",
            width=100,
            fg_color=("gray75", "gray35"),
            command=self._on_cancel,
        ).pack(side="right")

        self.status_label = ctk.CTkLabel(
            frame,
            text="",
            anchor="w",
            font=ctk.CTkFont(size=12),
            text_color=("gray30", "gray70"),
            wraplength=420,
        )
        self.status_label.pack(fill="x", pady=(12, 0))

        if self._real_alarm_active:
            self.status_label.configure(
                text="Real glucose alarm is active — sound test is disabled.",
                text_color=("#b45309", "#fbbf24"),
            )

    def _custom_status_text(self) -> str:
        if self._pending_custom_source is not None:
            return f"Pending custom file: {self._pending_custom_source.name}"
        if self._draft_custom:
            return "Custom WAV enabled (application copy)."
        return "No custom WAV selected."

    def _on_random_toggled(self) -> None:
        self._draft_random = bool(self.random_var.get())
        self._refresh_sound_controls()

    def _on_custom_toggled(self) -> None:
        self._draft_custom = bool(self.custom_var.get())
        self._refresh_sound_controls()

    def _on_sound_chosen(self) -> None:
        self._draft_sound_id = normalize_sound_id(self.sound_var.get())
        self._draft_custom = False
        self.custom_var.set(False)
        self._refresh_sound_controls()

    def _refresh_sound_controls(self) -> None:
        random_on = bool(self.random_var.get())
        custom_on = bool(self.custom_var.get())
        state = "disabled" if random_on or custom_on else "normal"
        for radio in self._sound_radios:
            radio.configure(state=state)
        self.browse_button.configure(state="normal" if custom_on and not random_on else "disabled")
        self.custom_check.configure(state="disabled" if random_on else "normal")
        preview_state = "disabled" if self._real_alarm_active else "normal"
        self.test_button.configure(state=preview_state)
        self.stop_test_button.configure(state=preview_state)
        self.custom_path_label.configure(text=self._custom_status_text())

    def _on_browse(self) -> None:
        path = filedialog.askopenfilename(
            parent=self,
            title="Select custom alarm WAV",
            filetypes=[("WAV files", "*.wav")],
        )
        if not path:
            return
        self._pending_custom_source = Path(path)
        self._draft_custom = True
        self.custom_var.set(True)
        self.custom_path_label.configure(text=self._custom_status_text())
        self.status_label.configure(
            text="Custom WAV selected — click Save to import and keep it.",
            text_color=("gray30", "gray70"),
        )

    def _draft_resolve_path(self) -> tuple[Path, str | None]:
        # Pending custom is only available after Save; for preview of pending file use source.
        if self.custom_var.get() and self._pending_custom_source is not None:
            return self._pending_custom_source, None
        if self.random_var.get():
            chosen = self._sound_picker.preview_choice(
                random_mode=True,
                preferred_sound_id=self.sound_var.get(),
            )
            return resolve_playback_path(
                alarm_sound_id=chosen,
                custom_sound_enabled=False,
                simulation=self._simulation,
            )
        return resolve_playback_path(
            alarm_sound_id=self.sound_var.get(),
            custom_sound_enabled=bool(self.custom_var.get()),
            simulation=self._simulation,
        )

    def _on_test_sound(self) -> None:
        if self._real_alarm_active:
            self.status_label.configure(
                text="Sound test unavailable while a real glucose alarm is active.",
                text_color=("#b45309", "#fbbf24"),
            )
            return
        path, warning = self._draft_resolve_path()
        result = self._audio.start_preview(
            path,
            fallback_path=emergency_path(),
            config_warning=warning,
        )
        if result.ignored:
            self.status_label.configure(
                text=result.warning or "Sound test ignored.",
                text_color=("#b45309", "#fbbf24"),
            )
            return
        if not result.ok:
            self.status_label.configure(
                text=result.error or "Unable to start sound test.",
                text_color=("#b45309", "#fbbf24"),
            )
            self.preview_label.configure(text="Sound test: error")
            return

        self._preview_token = result.token
        note = "Sound test playing (max 5 seconds)"
        if result.using_fallback or result.warning:
            note = f"{note} — fallback audio"
        self.preview_label.configure(text=note, text_color=("#b45309", "#fbbf24"))
        self.status_label.configure(
            text=result.warning or "Sound test started.",
            text_color=("gray30", "gray70") if not result.warning else ("#b45309", "#fbbf24"),
        )
        self._cancel_preview_timer()
        token = result.token
        self._preview_after_id = self.after(
            PREVIEW_MS,
            lambda: self._on_preview_timeout(token),
        )

    def _on_preview_timeout(self, token: int) -> None:
        self._preview_after_id = None
        self._audio.stop_preview(token)
        if self._audio.active_purpose != PlaybackPurpose.REAL_ALARM:
            self.preview_label.configure(
                text="Sound test: stopped",
                text_color=("gray40", "gray65"),
            )

    def _on_stop_test(self) -> None:
        self._cancel_preview_timer()
        self._audio.stop_preview(self._preview_token)
        self._preview_token = None
        if self._audio.active_purpose != PlaybackPurpose.REAL_ALARM:
            self.preview_label.configure(
                text="Sound test: stopped",
                text_color=("gray40", "gray65"),
            )

    def _cancel_preview_timer(self) -> None:
        if self._preview_after_id is not None:
            try:
                self.after_cancel(self._preview_after_id)
            except Exception:  # noqa: BLE001
                pass
            self._preview_after_id = None

    def _on_save(self) -> None:
        try:
            threshold = validate_threshold(self.threshold_entry.get())
            updated = with_threshold(self._settings, threshold)

            custom_enabled = bool(self.custom_var.get()) and not bool(self.random_var.get())
            if custom_enabled and self._pending_custom_source is not None:
                import_custom_wav(
                    self._pending_custom_source,
                    simulation=self._simulation,
                )
            elif custom_enabled:
                # Must already have an application-owned custom file.
                from nightguard.sounds import custom_sound_path, validate_wav_file

                validate_wav_file(custom_sound_path(simulation=self._simulation))

            updated = with_sound_preferences(
                updated,
                alarm_sound_id=self.sound_var.get(),
                custom_sound_enabled=custom_enabled,
                random_alarm_sound=bool(self.random_var.get()),
            )
            save_settings(
                updated,
                path=self._settings_path,
                simulation=self._simulation,
            )
        except (ValueError, SoundValidationError) as exc:
            self.status_label.configure(text=str(exc), text_color=("#b45309", "#fbbf24"))
            return
        except SettingsError as exc:
            self.status_label.configure(text=str(exc), text_color=("#b45309", "#fbbf24"))
            return

        self._stop_preview_only()
        callback = self._on_saved
        self.grab_release()
        self.destroy()
        if callback is not None:
            callback(updated)

    def _stop_preview_only(self) -> None:
        self._cancel_preview_timer()
        self._audio.stop_preview(self._preview_token)
        self._preview_token = None

    def _on_cancel(self) -> None:
        self._stop_preview_only()
        self.grab_release()
        self.destroy()
