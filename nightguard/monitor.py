"""Background glucose polling worker."""

from __future__ import annotations

import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from queue import Empty, Queue
from typing import Protocol

from nightguard.database import FetchResult, FetchStatus, GlucoseDataSource
from nightguard.models import (
    DEFAULT_STALE_THRESHOLD,
    GlucoseReading,
    GlucoseSnapshot,
    is_stale,
)
from nightguard.settings import DEFAULT_POLL_INTERVAL_SECONDS
from nightguard.status import ConnectionStatus, MeasurementStatus

# Re-export for existing imports.
__all__ = [
    "ConnectionStatus",
    "MeasurementStatus",
    "MonitorUpdate",
    "MonitoringWorker",
    "SupportsFetch",
    "create_worker",
    "create_worker_for_uri",
]


@dataclass(frozen=True)
class MonitorUpdate:
    """Thread-safe message from the worker to the GUI."""

    generation: int
    connection_status: ConnectionStatus
    measurement_status: MeasurementStatus
    reading: GlucoseReading | None = None
    snapshot: GlucoseSnapshot | None = None
    message: str = ""


class SupportsFetch(Protocol):
    def fetch_latest(self, *, now: datetime | None = None) -> FetchResult: ...

    def close(self) -> None: ...


class MonitoringWorker:
    """Polls a glucose data source off the GUI thread.

    Results are placed on a queue for the GUI to consume via ``after()``.
    Only one worker should be active; start a new generation when reconnecting.
    """

    def __init__(
        self,
        data_source: SupportsFetch,
        *,
        generation: int,
        poll_interval_seconds: int = DEFAULT_POLL_INTERVAL_SECONDS,
        result_queue: Queue[MonitorUpdate] | None = None,
        stale_threshold=DEFAULT_STALE_THRESHOLD,
        clock=None,
    ) -> None:
        self._data_source = data_source
        self._generation = generation
        self._poll_interval = max(1, int(poll_interval_seconds))
        self._queue: Queue[MonitorUpdate] = result_queue or Queue()
        self._stale_threshold = stale_threshold
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._query_lock = threading.Lock()
        self._last_valid: GlucoseSnapshot | None = None

    @property
    def generation(self) -> int:
        return self._generation

    @property
    def result_queue(self) -> Queue[MonitorUpdate]:
        return self._queue

    @property
    def is_alive(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._run,
            name=f"nightguard-monitor-{self._generation}",
            daemon=True,
        )
        self._thread.start()

    def stop(self, *, timeout: float = 5.0, close_source: bool = True) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=timeout)
        self._thread = None
        if close_source:
            try:
                self._data_source.close()
            except Exception:  # noqa: BLE001 — shutdown must continue
                pass

    def drain_updates(self) -> list[MonitorUpdate]:
        """Non-blocking drain of queued updates (for tests / GUI pump)."""
        updates: list[MonitorUpdate] = []
        while True:
            try:
                updates.append(self._queue.get_nowait())
            except Empty:
                break
        return updates

    def _run(self) -> None:
        self._publish(
            connection_status=ConnectionStatus.CONNECTING,
            measurement_status=MeasurementStatus.NONE,
            snapshot=None,
            message="Connecting",
        )
        # First query immediately; then wait between polls.
        while not self._stop.is_set():
            self._poll_once()
            if self._stop.wait(self._poll_interval):
                break

    def _poll_once(self) -> None:
        # Prevent overlapping queries within this worker.
        if not self._query_lock.acquire(blocking=False):
            return
        try:
            result = self._data_source.fetch_latest(now=self._clock())
            self._handle_result(result)
        finally:
            self._query_lock.release()

    def _handle_result(self, result: FetchResult) -> None:
        now = self._clock()

        if result.status == FetchStatus.CONNECTIVITY:
            snapshot = self._last_valid
            measurement_status = (
                MeasurementStatus.UNVERIFIED
                if snapshot is not None
                else MeasurementStatus.NONE
            )
            self._publish(
                connection_status=ConnectionStatus.CONNECTION_LOST,
                measurement_status=measurement_status,
                snapshot=snapshot,
                message=result.message or "Connection lost",
            )
            return

        if result.status == FetchStatus.NO_DATA:
            self._last_valid = None
            self._publish(
                connection_status=ConnectionStatus.CONNECTED,
                measurement_status=MeasurementStatus.NONE,
                snapshot=None,
                message=result.message or "No readings available",
            )
            return

        if result.status == FetchStatus.INVALID:
            self._publish(
                connection_status=ConnectionStatus.CONNECTED,
                measurement_status=MeasurementStatus.INVALID,
                snapshot=None,
                message=result.message or "Invalid reading",
            )
            return

        snapshot = result.snapshot
        if snapshot is None and result.reading is not None:
            snapshot = GlucoseSnapshot(current_reading=result.reading)
        assert snapshot is not None
        self._last_valid = snapshot
        stale = is_stale(
            snapshot.current_reading,
            now=now,
            threshold=self._stale_threshold,
        )
        self._publish(
            connection_status=ConnectionStatus.CONNECTED,
            measurement_status=(
                MeasurementStatus.STALE if stale else MeasurementStatus.AVAILABLE
            ),
            snapshot=snapshot,
            message="Stale reading" if stale else "",
        )

    def _publish(
        self,
        *,
        connection_status: ConnectionStatus,
        measurement_status: MeasurementStatus,
        snapshot: GlucoseSnapshot | None,
        message: str,
    ) -> None:
        reading = None if snapshot is None else snapshot.current_reading
        self._queue.put(
            MonitorUpdate(
                generation=self._generation,
                connection_status=connection_status,
                measurement_status=measurement_status,
                reading=reading,
                snapshot=snapshot,
                message=message,
            )
        )


def create_worker_for_uri(
    uri: str,
    database_name: str,
    *,
    generation: int,
    poll_interval_seconds: int,
    result_queue: Queue[MonitorUpdate] | None = None,
) -> MonitoringWorker:
    """Factory used by the GUI — not invoked on module import."""
    source = GlucoseDataSource(uri, database_name)
    return create_worker(
        source,
        generation=generation,
        poll_interval_seconds=poll_interval_seconds,
        result_queue=result_queue,
    )


def create_worker(
    data_source: SupportsFetch,
    *,
    generation: int,
    poll_interval_seconds: int,
    result_queue: Queue[MonitorUpdate] | None = None,
) -> MonitoringWorker:
    """Create a monitoring worker for any SupportsFetch data source."""
    return MonitoringWorker(
        data_source,
        generation=generation,
        poll_interval_seconds=poll_interval_seconds,
        result_queue=result_queue,
    )
