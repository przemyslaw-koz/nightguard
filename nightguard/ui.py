"""NightGuard CustomTkinter main window (Milestone 2)."""

from __future__ import annotations

from datetime import datetime, timezone
from queue import Empty, Queue

import customtkinter as ctk

from nightguard.connection_dialog import ConnectionConfig, ConnectionDialog
from nightguard.credentials import CredentialStoreError, get_mongodb_uri
from nightguard.models import (
    direction_glyph,
    format_age,
    format_delta,
    format_interval,
    measurement_age,
)
from nightguard.monitor import (
    ConnectionStatus,
    MeasurementStatus,
    MonitoringWorker,
    MonitorUpdate,
    create_worker_for_uri,
)
from nightguard.settings import AppSettings, load_settings


_COLOR_NORMAL = ("gray10", "gray90")
_COLOR_MUTED = ("gray40", "gray65")
_COLOR_WARNING = ("#b45309", "#fbbf24")
_QUEUE_POLL_MS = 200
_AGE_TICK_MS = 1000
_SENTINEL = object()


class NightGuardApp(ctk.CTk):
    """Main application window with live glucose display."""

    def __init__(
        self,
        *,
        settings: AppSettings | None = None,
        mongodb_uri: str | None | object = _SENTINEL,
        auto_start: bool = True,
    ) -> None:
        super().__init__()

        self.title("NightGuard")
        self.geometry("420x520")
        self.minsize(360, 440)

        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("dark-blue")

        self._settings = settings if settings is not None else _safe_load_settings()
        self._credential_error: str | None = None
        if mongodb_uri is _SENTINEL:
            self._mongodb_uri, self._credential_error = _safe_load_uri()
        else:
            self._mongodb_uri = mongodb_uri  # type: ignore[assignment]

        self._result_queue: Queue[MonitorUpdate] = Queue()
        self._worker: MonitoringWorker | None = None
        self._generation = 0
        self._latest_update: MonitorUpdate | None = None
        self._connection_dialog: ConnectionDialog | None = None
        self._queue_after_id: str | None = None
        self._age_after_id: str | None = None
        self._closed = False

        self._build_layout()
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        if auto_start:
            self.after(0, self._bootstrap)

    def _build_layout(self) -> None:
        container = ctk.CTkFrame(self, fg_color="transparent")
        container.pack(expand=True, fill="both", padx=24, pady=24)

        center = ctk.CTkFrame(container, fg_color="transparent")
        center.place(relx=0.5, rely=0.42, anchor="center")

        self.title_label = ctk.CTkLabel(
            center,
            text="NightGuard",
            font=ctk.CTkFont(size=18),
            text_color=_COLOR_MUTED,
        )
        self.title_label.pack(pady=(0, 18))

        glucose_row = ctk.CTkFrame(center, fg_color="transparent")
        glucose_row.pack()

        self.glucose_label = ctk.CTkLabel(
            glucose_row,
            text="---",
            font=ctk.CTkFont(size=72, weight="bold"),
            text_color=_COLOR_NORMAL,
        )
        self.glucose_label.pack(side="left")

        self.trend_label = ctk.CTkLabel(
            glucose_row,
            text="",
            font=ctk.CTkFont(size=36),
            text_color=_COLOR_MUTED,
            width=56,
        )
        self.trend_label.pack(side="left", padx=(8, 0), pady=(18, 0))

        self.unit_label = ctk.CTkLabel(
            center,
            text="mg/dL",
            font=ctk.CTkFont(size=18),
            text_color=_COLOR_MUTED,
        )
        self.unit_label.pack(pady=(4, 10))

        self.delta_label = ctk.CTkLabel(
            center,
            text="—",
            font=ctk.CTkFont(size=22),
            text_color=_COLOR_MUTED,
        )
        self.delta_label.pack(pady=(0, 4))

        self.interval_label = ctk.CTkLabel(
            center,
            text="Previous reading unavailable",
            font=ctk.CTkFont(size=12),
            text_color=_COLOR_MUTED,
        )
        self.interval_label.pack(pady=(0, 14))

        self.age_label = ctk.CTkLabel(
            center,
            text="Last reading: —",
            font=ctk.CTkFont(size=13),
            text_color=_COLOR_MUTED,
        )
        self.age_label.pack(pady=(0, 14))

        self.connection_label = ctk.CTkLabel(
            center,
            text="Not configured",
            font=ctk.CTkFont(size=14),
            text_color=_COLOR_MUTED,
        )
        self.connection_label.pack(pady=(0, 6))

        self.measurement_label = ctk.CTkLabel(
            center,
            text="",
            font=ctk.CTkFont(size=12),
            text_color=_COLOR_MUTED,
        )
        self.measurement_label.pack(pady=(0, 18))

        self.settings_button = ctk.CTkButton(
            center,
            text="Connection settings",
            width=170,
            command=self.open_connection_dialog,
        )
        self.settings_button.pack()

        self.footer_label = ctk.CTkLabel(
            container,
            text="NightGuard — Development build",
            font=ctk.CTkFont(size=11),
            text_color=("gray50", "gray55"),
        )
        self.footer_label.pack(side="bottom", pady=(0, 4))

    def _bootstrap(self) -> None:
        self._schedule_queue_pump()
        self._schedule_age_tick()
        if self._credential_error:
            self.connection_label.configure(
                text="Not configured",
                text_color=_COLOR_WARNING,
            )
            self.measurement_label.configure(
                text=self._credential_error,
                text_color=_COLOR_WARNING,
            )
            self.open_connection_dialog(existing_uri_present=False)
            return
        if not self._mongodb_uri:
            self.connection_label.configure(text="Not configured")
            self.open_connection_dialog(existing_uri_present=False)
            return
        self._start_monitoring(self._mongodb_uri, self._settings.database_name)

    def open_connection_dialog(self, *, existing_uri_present: bool | None = None) -> None:
        if self._connection_dialog is not None and self._connection_dialog.winfo_exists():
            self._connection_dialog.focus_set()
            return
        present = (
            bool(self._mongodb_uri)
            if existing_uri_present is None
            else existing_uri_present
        )
        self._connection_dialog = ConnectionDialog(
            self,
            initial_database_name=self._settings.database_name,
            existing_uri_present=present,
            on_saved=self._on_connection_saved,
        )

    def _on_connection_saved(self, config: ConnectionConfig) -> None:
        self._connection_dialog = None
        self._mongodb_uri = config.uri
        self._settings = AppSettings(
            database_name=config.database_name,
            poll_interval_seconds=self._settings.poll_interval_seconds,
        )
        self._start_monitoring(config.uri, config.database_name)

    def _start_monitoring(self, uri: str, database_name: str) -> None:
        self._stop_worker(close_source=True)
        self._generation += 1
        self.connection_label.configure(text="Connecting", text_color=_COLOR_MUTED)
        self.measurement_label.configure(text="")
        try:
            worker = create_worker_for_uri(
                uri,
                database_name,
                generation=self._generation,
                poll_interval_seconds=self._settings.poll_interval_seconds,
                result_queue=self._result_queue,
            )
        except Exception:  # noqa: BLE001 — sanitized UI message only
            self.connection_label.configure(
                text="Connection lost",
                text_color=_COLOR_WARNING,
            )
            self.measurement_label.configure(
                text="Unable to start monitoring with the saved settings.",
                text_color=_COLOR_WARNING,
            )
            return
        self._worker = worker
        worker.start()

    def _stop_worker(self, *, close_source: bool) -> None:
        worker = self._worker
        self._worker = None
        if worker is not None:
            worker.stop(close_source=close_source)

    def _schedule_queue_pump(self) -> None:
        if self._closed:
            return
        self._pump_queue()
        self._queue_after_id = self.after(_QUEUE_POLL_MS, self._schedule_queue_pump)

    def _schedule_age_tick(self) -> None:
        if self._closed:
            return
        self._refresh_age_label()
        self._age_after_id = self.after(_AGE_TICK_MS, self._schedule_age_tick)

    def _pump_queue(self) -> None:
        while True:
            try:
                update = self._result_queue.get_nowait()
            except Empty:
                break
            if update.generation != self._generation:
                # Discard updates from obsolete connection workers.
                continue
            self._apply_update(update)

    def _apply_update(self, update: MonitorUpdate) -> None:
        self._latest_update = update
        self.connection_label.configure(
            text=_connection_text(update.connection_status),
            text_color=_connection_color(update.connection_status),
        )

        unreliable = update.measurement_status in {
            MeasurementStatus.STALE,
            MeasurementStatus.UNVERIFIED,
        }
        value_color = _COLOR_WARNING if unreliable else _COLOR_NORMAL

        if update.reading is None or update.measurement_status in {
            MeasurementStatus.NONE,
            MeasurementStatus.INVALID,
        }:
            self.glucose_label.configure(text="---", text_color=_COLOR_MUTED)
            self.trend_label.configure(text="", text_color=_COLOR_MUTED)
            self.delta_label.configure(text="—", text_color=_COLOR_MUTED)
            self.interval_label.configure(
                text="Previous reading unavailable",
                text_color=_COLOR_MUTED,
            )
        else:
            self.glucose_label.configure(
                text=str(update.reading.glucose_mg_dl),
                text_color=value_color,
            )
            self._apply_snapshot_details(update, unreliable=unreliable)

        self.measurement_label.configure(
            text=_measurement_text(update),
            text_color=_measurement_color(update.measurement_status),
        )
        self._refresh_age_label()

    def _apply_snapshot_details(self, update: MonitorUpdate, *, unreliable: bool) -> None:
        snapshot = update.snapshot
        muted = _COLOR_WARNING if unreliable else _COLOR_MUTED

        if unreliable:
            # Do not present an old delta/trend as a current reliable change.
            self.trend_label.configure(text="", text_color=muted)
            self.delta_label.configure(text="—", text_color=muted)
            self.interval_label.configure(
                text="Snapshot unverified" if update.measurement_status
                == MeasurementStatus.UNVERIFIED else "Stale snapshot",
                text_color=muted,
            )
            return

        glyph = direction_glyph(
            None if snapshot is None else snapshot.current_reading.direction
        )
        self.trend_label.configure(text=glyph or "", text_color=_COLOR_MUTED)

        if snapshot is None or snapshot.delta_mg_dl is None:
            self.delta_label.configure(text="—", text_color=_COLOR_MUTED)
            self.interval_label.configure(
                text="Previous reading unavailable",
                text_color=_COLOR_MUTED,
            )
            return

        self.delta_label.configure(
            text=format_delta(snapshot.delta_mg_dl),
            text_color=_COLOR_MUTED,
        )
        self.interval_label.configure(
            text=format_interval(snapshot.interval_seconds),
            text_color=_COLOR_MUTED,
        )

    def _refresh_age_label(self) -> None:
        update = self._latest_update
        if update is None or update.reading is None:
            self.age_label.configure(text="Last reading: —", text_color=_COLOR_MUTED)
            return
        age = measurement_age(update.reading, now=datetime.now(timezone.utc))
        warning = update.measurement_status in {
            MeasurementStatus.STALE,
            MeasurementStatus.UNVERIFIED,
        }
        self.age_label.configure(
            text=f"Last reading: {format_age(age)}",
            text_color=_COLOR_WARNING if warning else _COLOR_MUTED,
        )

    def _on_close(self) -> None:
        self._closed = True
        if self._queue_after_id is not None:
            try:
                self.after_cancel(self._queue_after_id)
            except Exception:  # noqa: BLE001
                pass
        if self._age_after_id is not None:
            try:
                self.after_cancel(self._age_after_id)
            except Exception:  # noqa: BLE001
                pass
        self._stop_worker(close_source=True)
        self.destroy()


def _safe_load_settings() -> AppSettings:
    try:
        return load_settings()
    except Exception:  # noqa: BLE001
        return AppSettings()


def _safe_load_uri() -> tuple[str | None, str | None]:
    try:
        return get_mongodb_uri(), None
    except CredentialStoreError as exc:
        return None, str(exc)


def _connection_text(status: ConnectionStatus) -> str:
    return {
        ConnectionStatus.NOT_CONFIGURED: "Not configured",
        ConnectionStatus.CONNECTING: "Connecting",
        ConnectionStatus.CONNECTED: "Connected",
        ConnectionStatus.CONNECTION_LOST: "Connection lost",
    }[status]


def _connection_color(status: ConnectionStatus) -> tuple[str, str]:
    if status == ConnectionStatus.CONNECTED:
        return _COLOR_MUTED
    if status in {ConnectionStatus.CONNECTION_LOST, ConnectionStatus.CONNECTING}:
        return _COLOR_WARNING if status == ConnectionStatus.CONNECTION_LOST else _COLOR_MUTED
    return _COLOR_MUTED


def _measurement_text(update: MonitorUpdate) -> str:
    if update.message and update.measurement_status != MeasurementStatus.AVAILABLE:
        return update.message
    return {
        MeasurementStatus.NONE: "No readings available",
        MeasurementStatus.AVAILABLE: "",
        MeasurementStatus.STALE: "Stale reading",
        MeasurementStatus.INVALID: "Invalid reading",
        MeasurementStatus.UNVERIFIED: "Unverified reading",
    }[update.measurement_status]


def _measurement_color(status: MeasurementStatus) -> tuple[str, str]:
    if status in {
        MeasurementStatus.STALE,
        MeasurementStatus.INVALID,
        MeasurementStatus.UNVERIFIED,
    }:
        return _COLOR_WARNING
    return _COLOR_MUTED


def create_app(**kwargs) -> NightGuardApp:
    """Create the application window without starting the event loop."""
    return NightGuardApp(**kwargs)


def run() -> None:
    """Create the application and start the GUI event loop."""
    app = create_app()
    app.mainloop()
