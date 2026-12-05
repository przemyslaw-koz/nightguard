"""NightGuard CustomTkinter main window (Milestone 3)."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from queue import Empty, Queue
from tkinter import messagebox

import customtkinter as ctk

from nightguard.alarm import AlarmState, LowGlucoseAlarm
from nightguard.alarm_settings_dialog import AlarmSettingsDialog
from nightguard.audio import AlarmAudio, PlaybackPurpose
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
    create_worker,
    create_worker_for_uri,
)
from nightguard.settings import (
    AppSettings,
    load_settings,
    simulation_temp_settings_path,
)
from nightguard.simulation import SimulationDataSource
from nightguard.sounds import (
    EpisodeSoundPicker,
    emergency_path,
    resolve_playback_path,
)


_COLOR_NORMAL = ("gray10", "gray90")
_COLOR_MUTED = ("gray40", "gray65")
_COLOR_WARNING = ("#b45309", "#fbbf24")
_COLOR_ALARM = ("#7f1d1d", "#fecaca")
_COLOR_ALARM_BG = "#3f0a0a"
_QUEUE_POLL_MS = 200
_AGE_TICK_MS = 1000
_TEST_ALARM_MS = 5000
_SENTINEL = object()


class NightGuardApp(ctk.CTk):
    """Main application window with live glucose display and low glucose alarm."""

    def __init__(
        self,
        *,
        settings: AppSettings | None = None,
        mongodb_uri: str | None | object = _SENTINEL,
        auto_start: bool = True,
        simulation: bool = False,
        settings_file: Path | None = None,
        alarm: LowGlucoseAlarm | None = None,
        audio: AlarmAudio | None = None,
        sound_picker: EpisodeSoundPicker | None = None,
        simulation_source: SimulationDataSource | None = None,
    ) -> None:
        super().__init__()

        self._simulation = simulation
        self._settings_file = settings_file
        if simulation and settings_file is None:
            self._settings_file = simulation_temp_settings_path()

        self.title("NightGuard — SIMULATION" if simulation else "NightGuard")
        self.geometry("520x760" if simulation else "480x640")
        self.minsize(420, 560)

        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("dark-blue")

        if settings is not None:
            self._settings = settings
        elif simulation:
            self._settings = _safe_load_settings(
                path=self._settings_file,
                simulation=True,
            )
        else:
            self._settings = _safe_load_settings()

        self._credential_error: str | None = None
        if simulation:
            self._mongodb_uri = None
        elif mongodb_uri is _SENTINEL:
            self._mongodb_uri, self._credential_error = _safe_load_uri()
        else:
            self._mongodb_uri = mongodb_uri  # type: ignore[assignment]

        self._result_queue: Queue[MonitorUpdate] = Queue()
        self._worker: MonitoringWorker | None = None
        self._generation = 0
        self._latest_update: MonitorUpdate | None = None
        self._connection_dialog: ConnectionDialog | None = None
        self._alarm_dialog: AlarmSettingsDialog | None = None
        self._queue_after_id: str | None = None
        self._age_after_id: str | None = None
        self._closed = False
        self._normal_fg = self.cget("fg_color")

        self._alarm = alarm or LowGlucoseAlarm(
            self._settings.low_glucose_threshold_mg_dl
        )
        self._audio = audio or AlarmAudio()
        self._sound_picker = sound_picker or EpisodeSoundPicker()
        self._test_alarm_token: int | None = None
        self._test_alarm_after_id: str | None = None
        self._simulation_source = simulation_source or (
            SimulationDataSource() if simulation else None
        )

        self._build_layout()
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        if auto_start:
            self.after(0, self._bootstrap)

    def _build_layout(self) -> None:
        self._root_container = ctk.CTkFrame(self, fg_color="transparent")
        self._root_container.pack(expand=True, fill="both", padx=20, pady=16)

        if self._simulation:
            self.simulation_banner = ctk.CTkLabel(
                self._root_container,
                text="SIMULATION MODE — not real patient monitoring",
                font=ctk.CTkFont(size=13, weight="bold"),
                text_color=("#7f1d1d", "#fecaca"),
                fg_color=("#450a0a", "#450a0a"),
                corner_radius=6,
            )
            self.simulation_banner.pack(fill="x", pady=(0, 10))

        center = ctk.CTkFrame(self._root_container, fg_color="transparent")
        center.pack(expand=True, fill="both")

        self.title_label = ctk.CTkLabel(
            center,
            text="NightGuard",
            font=ctk.CTkFont(size=18),
            text_color=_COLOR_MUTED,
        )
        self.title_label.pack(pady=(0, 10))

        self.low_warning_label = ctk.CTkLabel(
            center,
            text="",
            font=ctk.CTkFont(size=16, weight="bold"),
            text_color=_COLOR_ALARM,
        )
        self.low_warning_label.pack()

        glucose_row = ctk.CTkFrame(center, fg_color="transparent")
        glucose_row.pack()

        self.glucose_label = ctk.CTkLabel(
            glucose_row,
            text="---",
            font=ctk.CTkFont(size=64, weight="bold"),
            text_color=_COLOR_NORMAL,
        )
        self.glucose_label.pack(side="left")

        self.trend_label = ctk.CTkLabel(
            glucose_row,
            text="",
            font=ctk.CTkFont(size=32),
            text_color=_COLOR_MUTED,
            width=56,
        )
        self.trend_label.pack(side="left", padx=(8, 0), pady=(14, 0))

        self.unit_label = ctk.CTkLabel(
            center,
            text="mg/dL",
            font=ctk.CTkFont(size=16),
            text_color=_COLOR_MUTED,
        )
        self.unit_label.pack(pady=(2, 6))

        self.delta_label = ctk.CTkLabel(
            center,
            text="—",
            font=ctk.CTkFont(size=20),
            text_color=_COLOR_MUTED,
        )
        self.delta_label.pack()

        self.interval_label = ctk.CTkLabel(
            center,
            text="Previous reading unavailable",
            font=ctk.CTkFont(size=12),
            text_color=_COLOR_MUTED,
        )
        self.interval_label.pack(pady=(0, 8))

        self.age_label = ctk.CTkLabel(
            center,
            text="Last reading: —",
            font=ctk.CTkFont(size=13),
            text_color=_COLOR_MUTED,
        )
        self.age_label.pack(pady=(0, 8))

        self.connection_label = ctk.CTkLabel(
            center,
            text="Not configured",
            font=ctk.CTkFont(size=14),
            text_color=_COLOR_MUTED,
        )
        self.connection_label.pack(pady=(0, 4))

        self.measurement_label = ctk.CTkLabel(
            center,
            text="",
            font=ctk.CTkFont(size=12),
            text_color=_COLOR_MUTED,
        )
        self.measurement_label.pack(pady=(0, 8))

        self.alarm_status_label = ctk.CTkLabel(
            center,
            text="Low glucose alarm not configured",
            font=ctk.CTkFont(size=13),
            text_color=_COLOR_MUTED,
        )
        self.alarm_status_label.pack(pady=(0, 2))

        self.threshold_label = ctk.CTkLabel(
            center,
            text="Threshold: not set",
            font=ctk.CTkFont(size=12),
            text_color=_COLOR_MUTED,
        )
        self.threshold_label.pack(pady=(0, 4))

        self.audio_error_label = ctk.CTkLabel(
            center,
            text="",
            font=ctk.CTkFont(size=12, weight="bold"),
            text_color=_COLOR_ALARM,
        )
        self.audio_error_label.pack(pady=(0, 10))

        buttons = ctk.CTkFrame(center, fg_color="transparent")
        buttons.pack(pady=(0, 8))

        self.alarm_settings_button = ctk.CTkButton(
            buttons,
            text="Alarm settings",
            width=140,
            command=self.open_alarm_settings,
        )
        self.alarm_settings_button.pack(side="left", padx=(0, 8))

        self.test_alarm_button = ctk.CTkButton(
            buttons,
            text="Test Alarm",
            width=110,
            command=self._on_test_alarm,
        )
        self.test_alarm_button.pack(side="left", padx=(0, 8))

        self.stop_test_alarm_button = ctk.CTkButton(
            buttons,
            text="Stop test",
            width=90,
            fg_color=("gray75", "gray35"),
            command=self._on_stop_test_alarm,
        )
        self.stop_test_alarm_button.pack(side="left", padx=(0, 8))

        if not self._simulation:
            self.settings_button = ctk.CTkButton(
                buttons,
                text="Connection settings",
                width=160,
                command=self.open_connection_dialog,
            )
            self.settings_button.pack(side="left")

        self.test_alarm_label = ctk.CTkLabel(
            center,
            text="",
            font=ctk.CTkFont(size=12),
            text_color=_COLOR_MUTED,
        )
        self.test_alarm_label.pack(pady=(0, 6))

        if self._simulation:
            self._build_simulation_controls(center)

        self.footer_label = ctk.CTkLabel(
            self._root_container,
            text="NightGuard — Development build",
            font=ctk.CTkFont(size=11),
            text_color=("gray50", "gray55"),
        )
        self.footer_label.pack(side="bottom", pady=(8, 0))

        self._refresh_alarm_labels()
        self._refresh_test_alarm_controls()

    def _build_simulation_controls(self, parent: ctk.CTkFrame) -> None:
        panel = ctk.CTkFrame(parent, fg_color=("gray90", "gray20"))
        panel.pack(fill="x", pady=(8, 0))
        ctk.CTkLabel(
            panel,
            text="Simulation controls (synthetic data)",
            font=ctk.CTkFont(size=12, weight="bold"),
        ).pack(pady=(8, 4))

        grid = ctk.CTkFrame(panel, fg_color="transparent")
        grid.pack(padx=8, pady=(0, 8), fill="x")

        actions = [
            ("Fresh above threshold", self._sim_above),
            ("Fresh below threshold", self._sim_below),
            ("Another low reading", self._sim_another_low),
            ("Fresh recovery", self._sim_recovery),
            ("Stale measurement", self._sim_stale),
            ("Connectivity failure", self._sim_connectivity),
            ("Missing data", self._sim_missing),
            ("Invalid measurement", self._sim_invalid),
        ]
        for index, (label, command) in enumerate(actions):
            button = ctk.CTkButton(grid, text=label, width=190, command=command)
            button.grid(row=index // 2, column=index % 2, padx=4, pady=3, sticky="ew")

    def _bootstrap(self) -> None:
        self._schedule_queue_pump()
        self._schedule_age_tick()
        if self._simulation:
            self._start_simulation_monitoring()
            return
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
        if self._simulation:
            return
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
            current_settings=self._settings,
            on_saved=self._on_connection_saved,
        )

    def open_alarm_settings(self) -> None:
        if self._alarm_dialog is not None and self._alarm_dialog.winfo_exists():
            self._alarm_dialog.focus_set()
            return
        self._alarm_dialog = AlarmSettingsDialog(
            self,
            settings=self._settings,
            audio=self._audio,
            sound_picker=self._sound_picker,
            simulation=self._simulation,
            settings_path=self._settings_file,
            real_alarm_active=self._alarm.state == AlarmState.ACTIVE,
            on_saved=self._on_alarm_settings_saved,
        )

    def _on_connection_saved(self, config: ConnectionConfig) -> None:
        self._connection_dialog = None
        self._mongodb_uri = config.uri
        self._settings = AppSettings(
            database_name=config.database_name,
            poll_interval_seconds=self._settings.poll_interval_seconds,
            low_glucose_threshold_mg_dl=self._settings.low_glucose_threshold_mg_dl,
            alarm_sound_id=self._settings.alarm_sound_id,
            custom_sound_enabled=self._settings.custom_sound_enabled,
            random_alarm_sound=self._settings.random_alarm_sound,
        )
        self._start_monitoring(config.uri, config.database_name)

    def _on_alarm_settings_saved(self, settings: AppSettings) -> None:
        self._alarm_dialog = None
        previous_threshold = self._settings.low_glucose_threshold_mg_dl
        self._settings = settings
        # Preserve last good threshold if somehow cleared; dialog always saves valid.
        if settings.low_glucose_threshold_mg_dl is None and previous_threshold is not None:
            self._settings = AppSettings(
                database_name=settings.database_name,
                poll_interval_seconds=settings.poll_interval_seconds,
                low_glucose_threshold_mg_dl=previous_threshold,
                alarm_sound_id=settings.alarm_sound_id,
                custom_sound_enabled=settings.custom_sound_enabled,
                random_alarm_sound=settings.random_alarm_sound,
            )
        # Newly saved preferences apply to the next alarm episode only.
        self._alarm.configure(self._settings.low_glucose_threshold_mg_dl)
        self._refresh_alarm_labels()
        self._reevaluate_alarm_from_latest()
        self._refresh_test_alarm_controls()

    def _start_simulation_monitoring(self) -> None:
        assert self._simulation_source is not None
        self._stop_worker(close_source=True)
        self._generation += 1
        worker = create_worker(
            self._simulation_source,
            generation=self._generation,
            poll_interval_seconds=self._settings.poll_interval_seconds,
            result_queue=self._result_queue,
        )
        self._worker = worker
        worker.start()
        self.connection_label.configure(text="Connected", text_color=_COLOR_MUTED)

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
        except Exception:  # noqa: BLE001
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
                continue
            self._apply_update(update)

    def _apply_update(self, update: MonitorUpdate) -> None:
        self._latest_update = update
        self.connection_label.configure(
            text=_connection_text(update.connection_status),
            text_color=_connection_color(update.connection_status),
        )
        self._reevaluate_alarm_from_latest()

        unreliable = update.measurement_status in {
            MeasurementStatus.STALE,
            MeasurementStatus.UNVERIFIED,
        }
        alarm_active = self._alarm.state == AlarmState.ACTIVE

        if update.reading is None or update.measurement_status in {
            MeasurementStatus.NONE,
            MeasurementStatus.INVALID,
        }:
            self.glucose_label.configure(
                text="---",
                text_color=_COLOR_ALARM if alarm_active else _COLOR_MUTED,
            )
            if not alarm_active:
                self.trend_label.configure(text="", text_color=_COLOR_MUTED)
                self.delta_label.configure(text="—", text_color=_COLOR_MUTED)
                self.interval_label.configure(
                    text="Previous reading unavailable",
                    text_color=_COLOR_MUTED,
                )
        else:
            value_color = (
                _COLOR_ALARM
                if alarm_active
                else (_COLOR_WARNING if unreliable else _COLOR_NORMAL)
            )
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
            self.trend_label.configure(text="", text_color=muted)
            self.delta_label.configure(text="—", text_color=muted)
            self.interval_label.configure(
                text=(
                    "Snapshot unverified"
                    if update.measurement_status == MeasurementStatus.UNVERIFIED
                    else "Stale snapshot"
                ),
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

    def _reevaluate_alarm_from_latest(self) -> None:
        update = self._latest_update
        if update is None:
            transition = self._alarm.evaluate(
                snapshot=None,
                measurement_status=MeasurementStatus.NONE,
                connection_status=ConnectionStatus.NOT_CONFIGURED,
            )
        else:
            transition = self._alarm.evaluate(
                snapshot=update.snapshot,
                measurement_status=update.measurement_status,
                connection_status=update.connection_status,
                reading=update.reading,
            )
        self._apply_alarm_transition(transition)

    def _apply_alarm_transition(self, transition) -> None:
        if transition.started_playback:
            self._cancel_test_alarm_timer()
            sound_id = self._sound_picker.begin_episode(
                random_mode=self._settings.random_alarm_sound
                and not self._settings.custom_sound_enabled,
                preferred_sound_id=self._settings.alarm_sound_id,
            )
            path, warning = resolve_playback_path(
                alarm_sound_id=sound_id,
                custom_sound_enabled=self._settings.custom_sound_enabled
                and not self._settings.random_alarm_sound,
                simulation=self._simulation,
            )
            result = self._audio.start_real(
                path,
                fallback_path=emergency_path(),
                config_warning=warning,
            )
            self._update_audio_status_labels(result)
        if transition.stopped_playback:
            self._audio.stop_real()
            self._sound_picker.end_episode()
            if self._audio.error is None:
                self.audio_error_label.configure(text="")

        if self._audio.error and self._alarm.state == AlarmState.ACTIVE:
            self.audio_error_label.configure(text=self._audio.error)
        elif self._alarm.state != AlarmState.ACTIVE and transition.stopped_playback:
            if not (self._audio.warning or self._audio.error):
                self.audio_error_label.configure(text="")

        self._refresh_alarm_labels()
        self._apply_alarm_visuals()
        self._refresh_test_alarm_controls()

    def _update_audio_status_labels(self, result) -> None:
        if result.error:
            self.audio_error_label.configure(text=result.error)
            return
        if result.warning or result.using_fallback:
            self.audio_error_label.configure(
                text=result.warning or "Using fallback alarm sound."
            )
            return
        self.audio_error_label.configure(text="")

    def _on_test_alarm(self) -> None:
        if self._alarm.state == AlarmState.ACTIVE:
            self.test_alarm_label.configure(
                text="Test Alarm unavailable while a real glucose alarm is active.",
                text_color=_COLOR_WARNING,
            )
            return
        path, warning = resolve_playback_path(
            alarm_sound_id=self._settings.alarm_sound_id,
            custom_sound_enabled=self._settings.custom_sound_enabled,
            simulation=self._simulation,
        )
        if self._settings.random_alarm_sound and not self._settings.custom_sound_enabled:
            chosen = self._sound_picker.preview_choice(
                random_mode=True,
                preferred_sound_id=self._settings.alarm_sound_id,
            )
            path, warning = resolve_playback_path(
                alarm_sound_id=chosen,
                custom_sound_enabled=False,
                simulation=self._simulation,
            )
        result = self._audio.start_preview(
            path,
            fallback_path=emergency_path(),
            config_warning=warning,
        )
        if result.ignored:
            self.test_alarm_label.configure(
                text=result.warning or "Test Alarm ignored.",
                text_color=_COLOR_WARNING,
            )
            return
        if not result.ok:
            self.test_alarm_label.configure(
                text=result.error or "AUDIO PLAYBACK ERROR",
                text_color=_COLOR_ALARM,
            )
            return
        self._test_alarm_token = result.token
        note = "Test Alarm playing (max 5 seconds) — software playback only"
        if result.warning or result.using_fallback:
            note = f"{note}; fallback audio in use"
        self.test_alarm_label.configure(text=note, text_color=_COLOR_WARNING)
        self._cancel_test_alarm_timer()
        token = result.token
        self._test_alarm_after_id = self.after(
            _TEST_ALARM_MS,
            lambda: self._on_test_alarm_timeout(token),
        )

    def _on_test_alarm_timeout(self, token: int) -> None:
        self._test_alarm_after_id = None
        self._audio.stop_preview(token)
        if self._audio.active_purpose != PlaybackPurpose.REAL_ALARM:
            self.test_alarm_label.configure(
                text="Test Alarm stopped",
                text_color=_COLOR_MUTED,
            )

    def _on_stop_test_alarm(self) -> None:
        self._cancel_test_alarm_timer()
        self._audio.stop_preview(self._test_alarm_token)
        self._test_alarm_token = None
        if self._audio.active_purpose != PlaybackPurpose.REAL_ALARM:
            self.test_alarm_label.configure(
                text="Test Alarm stopped",
                text_color=_COLOR_MUTED,
            )

    def _cancel_test_alarm_timer(self) -> None:
        if self._test_alarm_after_id is not None:
            try:
                self.after_cancel(self._test_alarm_after_id)
            except Exception:  # noqa: BLE001
                pass
            self._test_alarm_after_id = None

    def _refresh_test_alarm_controls(self) -> None:
        active = self._alarm.state == AlarmState.ACTIVE
        state = "disabled" if active else "normal"
        self.test_alarm_button.configure(state=state)
        self.stop_test_alarm_button.configure(state=state)
        if active:
            self.test_alarm_label.configure(
                text="Test Alarm disabled during real glucose alarm",
                text_color=_COLOR_WARNING,
            )

    def _refresh_alarm_labels(self) -> None:
        threshold = self._alarm.threshold_mg_dl
        if threshold is None:
            self.threshold_label.configure(text="Threshold: not set")
            self.alarm_status_label.configure(
                text="Low glucose alarm not configured",
                text_color=_COLOR_WARNING,
            )
            return
        self.threshold_label.configure(text=f"Threshold: {threshold} mg/dL")
        if self._alarm.state == AlarmState.ACTIVE:
            self.alarm_status_label.configure(
                text="ALARM ACTIVE",
                text_color=_COLOR_ALARM,
            )
        else:
            self.alarm_status_label.configure(
                text="Low glucose alarm armed",
                text_color=_COLOR_MUTED,
            )

    def _apply_alarm_visuals(self) -> None:
        if self._alarm.state == AlarmState.ACTIVE:
            self.configure(fg_color=_COLOR_ALARM_BG)
            self.low_warning_label.configure(text="LOW GLUCOSE")
            if self._latest_update and self._latest_update.reading is not None:
                self.glucose_label.configure(text_color=_COLOR_ALARM)
        else:
            self.configure(fg_color=self._normal_fg)
            self.low_warning_label.configure(text="")

    def _refresh_age_label(self) -> None:
        update = self._latest_update
        if update is None or update.reading is None:
            self.age_label.configure(text="Last reading: —", text_color=_COLOR_MUTED)
            return
        age = measurement_age(update.reading, now=datetime.now(timezone.utc))
        warning = update.measurement_status in {
            MeasurementStatus.STALE,
            MeasurementStatus.UNVERIFIED,
        } or self._alarm.state == AlarmState.ACTIVE
        self.age_label.configure(
            text=f"Last reading: {format_age(age)}",
            text_color=_COLOR_WARNING if warning else _COLOR_MUTED,
        )

    def _sim_threshold(self) -> int:
        return self._settings.low_glucose_threshold_mg_dl or 80

    def _sim_force_poll(self) -> None:
        if self._worker is not None:
            self._worker._poll_once()

    def _sim_above(self) -> None:
        assert self._simulation_source is not None
        threshold = self._sim_threshold()
        self._simulation_source.inject_reading(threshold + 20, previous_glucose=threshold + 15)
        self._sim_force_poll()

    def _sim_below(self) -> None:
        assert self._simulation_source is not None
        threshold = self._sim_threshold()
        self._simulation_source.inject_reading(max(1, threshold - 10), previous_glucose=threshold + 5)
        self._sim_force_poll()

    def _sim_another_low(self) -> None:
        assert self._simulation_source is not None
        threshold = self._sim_threshold()
        self._simulation_source.inject_reading(max(1, threshold - 15), previous_glucose=threshold - 10)
        self._sim_force_poll()

    def _sim_recovery(self) -> None:
        assert self._simulation_source is not None
        threshold = self._sim_threshold()
        # Slightly newer than any prior activation by using minutes_ago=0.2
        self._simulation_source.inject_reading(
            threshold + 5,
            minutes_ago=0.2,
            previous_glucose=max(1, threshold - 10),
            previous_minutes_ago=5,
        )
        self._sim_force_poll()

    def _sim_stale(self) -> None:
        assert self._simulation_source is not None
        threshold = self._sim_threshold()
        self._simulation_source.inject_stale(threshold + 10)
        self._sim_force_poll()

    def _sim_connectivity(self) -> None:
        assert self._simulation_source is not None
        self._simulation_source.inject_connectivity_failure()
        self._sim_force_poll()

    def _sim_missing(self) -> None:
        assert self._simulation_source is not None
        self._simulation_source.inject_missing()
        self._sim_force_poll()

    def _sim_invalid(self) -> None:
        assert self._simulation_source is not None
        self._simulation_source.inject_invalid()
        self._sim_force_poll()

    def _on_close(self) -> None:
        if self._alarm.state == AlarmState.ACTIVE:
            confirmed = messagebox.askyesno(
                "Alarm active",
                "A low glucose alarm is active.\n\n"
                "Closing NightGuard will stop monitoring and stop the alarm sound.\n\n"
                "Close anyway?",
                parent=self,
            )
            if not confirmed:
                return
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
        self._cancel_test_alarm_timer()
        self._audio.shutdown()
        self._stop_worker(close_source=True)
        self.destroy()


def _safe_load_settings(
    path: Path | None = None,
    *,
    simulation: bool = False,
) -> AppSettings:
    try:
        return load_settings(path=path, simulation=simulation)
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
    if status == ConnectionStatus.CONNECTION_LOST:
        return _COLOR_WARNING
    return _COLOR_MUTED


def _measurement_text(update: MonitorUpdate) -> str:
    if update.message and update.measurement_status != MeasurementStatus.AVAILABLE:
        return update.message
    return {
        MeasurementStatus.NONE: "No readings available",
        MeasurementStatus.AVAILABLE: "",
        MeasurementStatus.STALE: "Stale reading — current glucose unknown",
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


def run(*, simulation: bool = False) -> None:
    """Create the application and start the GUI event loop."""
    app = create_app(simulation=simulation)
    app.mainloop()
