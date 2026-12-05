"""Dialog for configuring the low glucose alarm threshold."""

from __future__ import annotations

from collections.abc import Callable

import customtkinter as ctk

from nightguard.alarm import validate_threshold
from nightguard.settings import AppSettings, SettingsError, save_settings, with_threshold


class AlarmSettingsDialog(ctk.CTkToplevel):
    """Small dialog for the low glucose threshold (mg/dL)."""

    def __init__(
        self,
        master: ctk.CTk,
        *,
        settings: AppSettings,
        simulation: bool = False,
        settings_path=None,
        on_saved: Callable[[AppSettings], None] | None = None,
    ) -> None:
        super().__init__(master)
        self.title("Alarm settings")
        self.geometry("360x240")
        self.resizable(False, False)
        self.transient(master)
        self.grab_set()

        self._settings = settings
        self._simulation = simulation
        self._settings_path = settings_path
        self._on_saved = on_saved

        frame = ctk.CTkFrame(self, fg_color="transparent")
        frame.pack(expand=True, fill="both", padx=20, pady=16)

        ctk.CTkLabel(
            frame,
            text="Low glucose threshold",
            anchor="w",
            font=ctk.CTkFont(size=13),
        ).pack(fill="x")

        row = ctk.CTkFrame(frame, fg_color="transparent")
        row.pack(fill="x", pady=(6, 8))

        self.threshold_entry = ctk.CTkEntry(row, width=120)
        if settings.low_glucose_threshold_mg_dl is not None:
            self.threshold_entry.insert(0, str(settings.low_glucose_threshold_mg_dl))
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
            wraplength=300,
        ).pack(fill="x", pady=(0, 12))

        buttons = ctk.CTkFrame(frame, fg_color="transparent")
        buttons.pack(fill="x")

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
            wraplength=300,
        )
        self.status_label.pack(fill="x", pady=(12, 0))

        self.protocol("WM_DELETE_WINDOW", self._on_cancel)
        self.after(50, lambda: self.threshold_entry.focus_set())

    def _on_save(self) -> None:
        try:
            threshold = validate_threshold(self.threshold_entry.get())
            updated = with_threshold(self._settings, threshold)
            save_settings(
                updated,
                path=self._settings_path,
                simulation=self._simulation,
            )
        except ValueError as exc:
            self.status_label.configure(text=str(exc), text_color=("#b45309", "#fbbf24"))
            return
        except SettingsError as exc:
            self.status_label.configure(text=str(exc), text_color=("#b45309", "#fbbf24"))
            return

        callback = self._on_saved
        self.grab_release()
        self.destroy()
        if callback is not None:
            callback(updated)

    def _on_cancel(self) -> None:
        self.grab_release()
        self.destroy()
