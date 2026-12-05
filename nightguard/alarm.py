"""Pure low-glucose alarm state machine (GUI- and MongoDB-independent)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import Enum

from nightguard.models import GlucoseReading, GlucoseSnapshot
from nightguard.status import ConnectionStatus, MeasurementStatus


class AlarmState(str, Enum):
    UNCONFIGURED = "unconfigured"
    ARMED = "armed"
    ACTIVE = "active"


# Boundary rule (documented + tested):
# A valid glucose reading activates the alarm when glucose_mg_dl < threshold.
# A reading exactly at the threshold does not activate and may confirm recovery.
LOW_ALARM_ACTIVATES_BELOW = True


@dataclass(frozen=True)
class AlarmTransition:
    """Result of one alarm evaluation or configuration change."""

    state: AlarmState
    threshold_mg_dl: int | None
    started_playback: bool = False
    stopped_playback: bool = False
    message: str = ""


class LowGlucoseAlarm:
    """Evaluate low-glucose alarm transitions from measurement snapshots.

    High glucose never triggers an alarm in M3.
    Delta and trend are ignored.
    """

    def __init__(self, threshold_mg_dl: int | None = None) -> None:
        self._threshold: int | None = None
        self._state = AlarmState.UNCONFIGURED
        self._activated_at_measurement: datetime | None = None
        if threshold_mg_dl is not None:
            self.configure(threshold_mg_dl)

    @property
    def state(self) -> AlarmState:
        return self._state

    @property
    def threshold_mg_dl(self) -> int | None:
        return self._threshold

    @property
    def activated_at_measurement(self) -> datetime | None:
        return self._activated_at_measurement

    def configure(self, threshold_mg_dl: int | None) -> AlarmTransition:
        """Set or clear the threshold. Does not evaluate a snapshot by itself."""
        previous = self._state
        if threshold_mg_dl is None:
            self._threshold = None
            self._state = AlarmState.UNCONFIGURED
            self._activated_at_measurement = None
            return AlarmTransition(
                state=self._state,
                threshold_mg_dl=None,
                stopped_playback=previous == AlarmState.ACTIVE,
                message="Low glucose alarm not configured",
            )

        self._threshold = int(threshold_mg_dl)
        if self._state == AlarmState.UNCONFIGURED:
            self._state = AlarmState.ARMED
        # ACTIVE remains ACTIVE until a fresh recovery clears it, or until
        # reevaluate_snapshot determines the latest reading requires a change.
        return AlarmTransition(
            state=self._state,
            threshold_mg_dl=self._threshold,
            message="Low glucose alarm armed",
        )

    def evaluate(
        self,
        *,
        snapshot: GlucoseSnapshot | None,
        measurement_status: MeasurementStatus,
        connection_status: ConnectionStatus,
        reading: GlucoseReading | None = None,
    ) -> AlarmTransition:
        """Evaluate alarm state after a monitoring update."""
        if self._threshold is None:
            self._state = AlarmState.UNCONFIGURED
            self._activated_at_measurement = None
            return AlarmTransition(
                state=AlarmState.UNCONFIGURED,
                threshold_mg_dl=None,
                message="Low glucose alarm not configured",
            )

        current = reading
        if current is None and snapshot is not None:
            current = snapshot.current_reading

        if self._state == AlarmState.ACTIVE:
            return self._evaluate_while_active(
                current=current,
                measurement_status=measurement_status,
                connection_status=connection_status,
            )

        # ARMED (or returned to ARMED)
        self._state = AlarmState.ARMED
        if current is None:
            return AlarmTransition(
                state=AlarmState.ARMED,
                threshold_mg_dl=self._threshold,
                message="Low glucose alarm armed",
            )

        if measurement_status == MeasurementStatus.INVALID:
            return AlarmTransition(
                state=AlarmState.ARMED,
                threshold_mg_dl=self._threshold,
                message="Low glucose alarm armed",
            )

        if _is_low(current.glucose_mg_dl, self._threshold):
            # Activate on valid low readings, including stale/unverified ones —
            # they must not be silently ignored. Only fresh recovery may clear.
            return self._activate(current)

        return AlarmTransition(
            state=AlarmState.ARMED,
            threshold_mg_dl=self._threshold,
            message="Low glucose alarm armed",
        )

    def _evaluate_while_active(
        self,
        *,
        current: GlucoseReading | None,
        measurement_status: MeasurementStatus,
        connection_status: ConnectionStatus,
    ) -> AlarmTransition:
        # Connectivity / missing / invalid / stale / unverified must NOT clear.
        if current is None:
            return self._stay_active("ALARM ACTIVE")
        if connection_status != ConnectionStatus.CONNECTED:
            return self._stay_active("ALARM ACTIVE")
        if measurement_status in {
            MeasurementStatus.NONE,
            MeasurementStatus.INVALID,
            MeasurementStatus.STALE,
            MeasurementStatus.UNVERIFIED,
        }:
            return self._stay_active("ALARM ACTIVE")
        if measurement_status != MeasurementStatus.AVAILABLE:
            return self._stay_active("ALARM ACTIVE")

        # Fresh, valid, verified reading.
        if _is_low(current.glucose_mg_dl, self._threshold or 0):
            return self._stay_active("ALARM ACTIVE")

        # Recovery candidate must not be older than the activating measurement.
        if (
            self._activated_at_measurement is not None
            and current.measured_at < self._activated_at_measurement
        ):
            return self._stay_active("ALARM ACTIVE")

        return self._clear_to_armed()

    def _activate(self, reading: GlucoseReading) -> AlarmTransition:
        already_active = self._state == AlarmState.ACTIVE
        self._state = AlarmState.ACTIVE
        if not already_active:
            self._activated_at_measurement = reading.measured_at
        return AlarmTransition(
            state=AlarmState.ACTIVE,
            threshold_mg_dl=self._threshold,
            started_playback=not already_active,
            message="ALARM ACTIVE",
        )

    def _stay_active(self, message: str) -> AlarmTransition:
        self._state = AlarmState.ACTIVE
        return AlarmTransition(
            state=AlarmState.ACTIVE,
            threshold_mg_dl=self._threshold,
            message=message,
        )

    def _clear_to_armed(self) -> AlarmTransition:
        self._state = AlarmState.ARMED
        self._activated_at_measurement = None
        return AlarmTransition(
            state=AlarmState.ARMED,
            threshold_mg_dl=self._threshold,
            stopped_playback=True,
            message="Low glucose alarm armed",
        )


def _is_low(glucose_mg_dl: int, threshold_mg_dl: int) -> bool:
    """Return True when glucose is strictly below the configured threshold."""
    return glucose_mg_dl < threshold_mg_dl


def validate_threshold(raw: object) -> int:
    """Validate a user-provided low glucose threshold in mg/dL."""
    if raw is None or isinstance(raw, bool):
        raise ValueError("Low glucose threshold is required.")
    try:
        if isinstance(raw, str):
            cleaned = raw.strip()
            if not cleaned:
                raise ValueError("Low glucose threshold is required.")
            value = float(cleaned)
        elif isinstance(raw, (int, float)):
            value = float(raw)
        else:
            raise ValueError("Invalid low glucose threshold.")
    except (TypeError, ValueError) as exc:
        raise ValueError("Invalid low glucose threshold.") from exc

    if value != value or value in (float("inf"), float("-inf")):  # NaN / inf
        raise ValueError("Invalid low glucose threshold.")
    if not value.is_integer() and abs(value - round(value)) > 1e-9:
        raise ValueError("Low glucose threshold must be a whole number (mg/dL).")
    threshold = int(round(value))
    if threshold < 1 or threshold > 1000:
        raise ValueError("Low glucose threshold must be between 1 and 1000 mg/dL.")
    return threshold
