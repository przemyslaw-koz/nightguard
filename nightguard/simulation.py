"""In-memory simulation data source for safe manual alarm testing."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Callable

from nightguard.database import FetchResult, FetchStatus
from nightguard.models import GlucoseReading, GlucoseSnapshot, build_snapshot


Clock = Callable[[], datetime]


@dataclass
class _SimState:
    mode: str = "none"  # none | reading | stale | connectivity | invalid
    current: GlucoseReading | None = None
    previous: GlucoseReading | None = None


class SimulationDataSource:
    """Feeds synthetic snapshots through the real monitoring/alarm paths.

    Never creates a MongoClient and never touches keyring.
    """

    def __init__(self, *, clock: Clock | None = None) -> None:
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._state = _SimState()

    def close(self) -> None:
        return None

    def fetch_latest(self, *, now: datetime | None = None) -> FetchResult:
        clock = now or self._clock()
        mode = self._state.mode
        if mode == "connectivity":
            return FetchResult(
                status=FetchStatus.CONNECTIVITY,
                message="Connection lost",
            )
        if mode == "none":
            return FetchResult(
                status=FetchStatus.NO_DATA,
                message="No readings available",
            )
        if mode == "invalid":
            return FetchResult(
                status=FetchStatus.INVALID,
                message="Invalid reading",
            )
        current = self._state.current
        if current is None:
            return FetchResult(
                status=FetchStatus.NO_DATA,
                message="No readings available",
            )
        snapshot = build_snapshot(current, self._state.previous)
        # Stale is determined by the monitor from measured_at vs now; we only
        # supply the reading with an older timestamp when requested.
        _ = clock
        return FetchResult(
            status=FetchStatus.OK,
            reading=current,
            snapshot=snapshot,
        )

    def inject_reading(
        self,
        glucose_mg_dl: int,
        *,
        minutes_ago: float = 1.0,
        direction: str | None = "Flat",
        previous_glucose: int | None = None,
        previous_minutes_ago: float = 6.0,
    ) -> GlucoseSnapshot:
        now = self._clock()
        current = GlucoseReading(
            glucose_mg_dl=glucose_mg_dl,
            measured_at=now - timedelta(minutes=minutes_ago),
            direction=direction,
        )
        previous = None
        if previous_glucose is not None:
            previous = GlucoseReading(
                glucose_mg_dl=previous_glucose,
                measured_at=now - timedelta(minutes=previous_minutes_ago),
                direction="Flat",
            )
        self._state = _SimState(mode="reading", current=current, previous=previous)
        return build_snapshot(current, previous)

    def inject_stale(
        self,
        glucose_mg_dl: int,
        *,
        minutes_ago: float = 15.0,
        previous_glucose: int | None = None,
    ) -> GlucoseSnapshot:
        return self.inject_reading(
            glucose_mg_dl,
            minutes_ago=minutes_ago,
            previous_glucose=previous_glucose,
            previous_minutes_ago=minutes_ago + 5,
        )

    def inject_connectivity_failure(self) -> None:
        # Keep last reading in place so the monitor can publish UNVERIFIED.
        self._state.mode = "connectivity"

    def inject_missing(self) -> None:
        self._state = _SimState(mode="none")

    def inject_invalid(self) -> None:
        self._state = _SimState(mode="invalid")
