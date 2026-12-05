"""First-run / reconnect MongoDB configuration dialog."""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass

import customtkinter as ctk

from nightguard.credentials import CredentialStoreError, set_mongodb_uri
from nightguard.database import ConnectivityError, GlucoseDataSource
from nightguard.settings import (
    DEFAULT_DATABASE_NAME,
    AppSettings,
    SettingsError,
    save_settings,
)


URI_PLACEHOLDER = "mongodb+srv://USERNAME:PASSWORD@HOST/?retryWrites=true&w=majority"


@dataclass(frozen=True)
class ConnectionConfig:
    uri: str
    database_name: str


class ConnectionDialog(ctk.CTkToplevel):
    """Modal dialog for MongoDB URI and database name."""

    def __init__(
        self,
        master: ctk.CTk,
        *,
        initial_database_name: str = DEFAULT_DATABASE_NAME,
        existing_uri_present: bool = False,
        current_settings: AppSettings | None = None,
        on_saved: Callable[[ConnectionConfig], None] | None = None,
        credential_saver: Callable[[str], None] | None = None,
        settings_saver: Callable[[AppSettings], None] | None = None,
        connection_tester: Callable[[str, str], None] | None = None,
    ) -> None:
        super().__init__(master)
        self.title("Connection settings")
        self.geometry("460x360")
        self.resizable(False, False)
        self.transient(master)
        self.grab_set()

        self._on_saved = on_saved
        self._current_settings = current_settings or AppSettings(
            database_name=initial_database_name
        )
        self._credential_saver = credential_saver or set_mongodb_uri
        self._settings_saver = settings_saver or save_settings
        self._connection_tester = connection_tester or _default_test_connection
        self._busy = False
        self._result: ConnectionConfig | None = None

        self._build(initial_database_name, existing_uri_present)
        self.protocol("WM_DELETE_WINDOW", self._on_cancel)
        self.after(50, self._focus_uri)

    def _build(self, database_name: str, existing_uri_present: bool) -> None:
        frame = ctk.CTkFrame(self, fg_color="transparent")
        frame.pack(expand=True, fill="both", padx=20, pady=16)

        ctk.CTkLabel(
            frame,
            text="MongoDB Connection URI",
            anchor="w",
            font=ctk.CTkFont(size=13),
        ).pack(fill="x")

        self.uri_entry = ctk.CTkEntry(
            frame,
            show="*",
            placeholder_text=URI_PLACEHOLDER,
        )
        self.uri_entry.pack(fill="x", pady=(4, 12))

        if existing_uri_present:
            ctk.CTkLabel(
                frame,
                text="A URI is already stored. Enter a new value to replace it.",
                anchor="w",
                font=ctk.CTkFont(size=11),
                text_color=("gray40", "gray65"),
            ).pack(fill="x", pady=(0, 8))

        ctk.CTkLabel(
            frame,
            text="Database Name",
            anchor="w",
            font=ctk.CTkFont(size=13),
        ).pack(fill="x")

        self.database_entry = ctk.CTkEntry(frame)
        self.database_entry.insert(0, database_name or DEFAULT_DATABASE_NAME)
        self.database_entry.pack(fill="x", pady=(4, 16))

        buttons = ctk.CTkFrame(frame, fg_color="transparent")
        buttons.pack(fill="x", pady=(0, 12))

        self.test_button = ctk.CTkButton(
            buttons,
            text="Test Connection",
            width=130,
            command=self._on_test,
        )
        self.test_button.pack(side="left")

        self.save_button = ctk.CTkButton(
            buttons,
            text="Save & Connect",
            width=130,
            command=self._on_save,
        )
        self.save_button.pack(side="left", padx=(8, 0))

        self.cancel_button = ctk.CTkButton(
            buttons,
            text="Cancel",
            width=90,
            fg_color=("gray75", "gray35"),
            command=self._on_cancel,
        )
        self.cancel_button.pack(side="right")

        self.status_label = ctk.CTkLabel(
            frame,
            text="Enter connection details.",
            anchor="w",
            justify="left",
            wraplength=400,
            font=ctk.CTkFont(size=12),
            text_color=("gray30", "gray70"),
        )
        self.status_label.pack(fill="x", pady=(8, 0))

    def _focus_uri(self) -> None:
        try:
            self.uri_entry.focus_set()
        except Exception:  # noqa: BLE001
            pass

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        state = "disabled" if busy else "normal"
        self.test_button.configure(state=state)
        self.save_button.configure(state=state)
        self.uri_entry.configure(state=state)
        self.database_entry.configure(state=state)

    def _set_status(self, message: str, *, error: bool = False) -> None:
        color = ("#b45309", "#fbbf24") if error else (("gray30", "gray70"))
        self.status_label.configure(text=message, text_color=color)

    def _read_fields(self) -> tuple[str, str] | None:
        uri = self.uri_entry.get().strip()
        database_name = self.database_entry.get().strip() or DEFAULT_DATABASE_NAME
        if not uri:
            self._set_status("MongoDB connection URI is required.", error=True)
            return None
        return uri, database_name

    def _on_test(self) -> None:
        fields = self._read_fields()
        if fields is None or self._busy:
            return
        uri, database_name = fields
        self._set_busy(True)
        self._set_status("Testing connection…")
        threading.Thread(
            target=self._test_worker,
            args=(uri, database_name, False),
            daemon=True,
            name="nightguard-test-connection",
        ).start()

    def _on_save(self) -> None:
        fields = self._read_fields()
        if fields is None or self._busy:
            return
        uri, database_name = fields
        self._set_busy(True)
        self._set_status("Validating connection…")
        threading.Thread(
            target=self._test_worker,
            args=(uri, database_name, True),
            daemon=True,
            name="nightguard-save-connection",
        ).start()

    def _test_worker(self, uri: str, database_name: str, save: bool) -> None:
        error_message: str | None = None
        try:
            self._connection_tester(uri, database_name)
            if save:
                self._credential_saver(uri)
                self._settings_saver(
                    AppSettings(
                        database_name=database_name,
                        poll_interval_seconds=self._current_settings.poll_interval_seconds,
                        low_glucose_threshold_mg_dl=(
                            self._current_settings.low_glucose_threshold_mg_dl
                        ),
                        alarm_sound_id=self._current_settings.alarm_sound_id,
                        custom_sound_enabled=self._current_settings.custom_sound_enabled,
                        random_alarm_sound=self._current_settings.random_alarm_sound,
                    )
                )
                self._result = ConnectionConfig(uri=uri, database_name=database_name)
        except CredentialStoreError as exc:
            error_message = str(exc)
        except SettingsError as exc:
            error_message = str(exc)
        except ConnectivityError as exc:
            error_message = str(exc)
        except Exception:  # noqa: BLE001 — never surface raw exception text
            error_message = "Connection test failed. Check the URI and network settings."

        self.after(0, lambda: self._finish_test(error_message, save))

    def _finish_test(self, error_message: str | None, save: bool) -> None:
        self._set_busy(False)
        if error_message:
            self._set_status(error_message, error=True)
            return
        if save and self._result is not None:
            self._set_status("Saved. Connecting…")
            callback = self._on_saved
            result = self._result
            self.grab_release()
            self.destroy()
            if callback is not None:
                callback(result)
            return
        self._set_status("Connection successful.")

    def _on_cancel(self) -> None:
        if self._busy:
            return
        self.grab_release()
        self.destroy()


def _default_test_connection(uri: str, database_name: str) -> None:
    source = GlucoseDataSource(uri, database_name)
    try:
        source.test_connection()
    finally:
        source.close()
