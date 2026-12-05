"""Tests for the background monitoring worker."""

from __future__ import annotations

import threading
from datetime import datetime, timedelta, timezone
from queue import Empty, Queue
from typing import Callable

from nightguard.database import FetchResult, FetchStatus
from nightguard.models import GlucoseReading, GlucoseSnapshot, build_snapshot
from nightguard.monitor import (
    ConnectionStatus,
    MeasurementStatus,
    MonitoringWorker,
    MonitorUpdate,
)


NOW = datetime(2026, 12, 5, 16, 0, 0, tzinfo=timezone.utc)


class FakeSource:
    def __init__(self, handler: Callable[[], FetchResult]) -> None:
        self._handler = handler
        self.closed = False
        self.calls = 0
        self._active = 0
        self.max_active = 0
        self._lock = threading.Lock()

    def fetch_latest(self, *, now: datetime | None = None) -> FetchResult:
        with self._lock:
            self.calls += 1
            self._active += 1
            self.max_active = max(self.max_active, self._active)
        try:
            return self._handler()
        finally:
            with self._lock:
                self._active -= 1

    def close(self) -> None:
        self.closed = True


def _reading(minutes_ago: int = 1, glucose: int = 124, direction: str | None = "Flat") -> GlucoseReading:
    return GlucoseReading(
        glucose_mg_dl=glucose,
        measured_at=NOW - timedelta(minutes=minutes_ago),
        direction=direction,
    )


def _ok_result(
    current: GlucoseReading,
    previous: GlucoseReading | None = None,
) -> FetchResult:
    snapshot = build_snapshot(current, previous)
    return FetchResult(
        status=FetchStatus.OK,
        reading=current,
        snapshot=snapshot,
    )


def _wait_for(predicate: Callable[[], bool], timeout: float = 2.0) -> bool:
    end = threading.Event()
    elapsed = 0.0
    step = 0.01
    while elapsed < timeout:
        if predicate():
            return True
        end.wait(step)
        elapsed += step
    return predicate()


def _collect_until(
    queue: Queue[MonitorUpdate],
    predicate: Callable[[list[MonitorUpdate]], bool],
    timeout: float = 3.0,
) -> list[MonitorUpdate]:
    collected: list[MonitorUpdate] = []
    end = threading.Event()
    elapsed = 0.0
    step = 0.01
    while elapsed < timeout:
        while True:
            try:
                collected.append(queue.get_nowait())
            except Empty:
                break
        if predicate(collected):
            return collected
        end.wait(step)
        elapsed += step
    return collected


def test_successful_polling_delivers_complete_snapshot() -> None:
    current = _reading(1, 124, "FortyFiveDown")
    previous = _reading(6, 129, "Flat")
    source = FakeSource(lambda: _ok_result(current, previous))
    queue: Queue[MonitorUpdate] = Queue()
    worker = MonitoringWorker(
        source,
        generation=1,
        poll_interval_seconds=60,
        result_queue=queue,
        clock=lambda: NOW,
    )
    worker.start()
    updates = _collect_until(
        queue,
        lambda items: any(
            i.connection_status == ConnectionStatus.CONNECTED for i in items
        ),
    )
    worker.stop()

    assert updates[0].connection_status == ConnectionStatus.CONNECTING
    success = [u for u in updates if u.connection_status == ConnectionStatus.CONNECTED]
    assert success
    update = success[-1]
    assert update.measurement_status == MeasurementStatus.AVAILABLE
    assert update.reading is not None
    assert update.reading.glucose_mg_dl == 124
    assert update.snapshot is not None
    assert update.snapshot.delta_mg_dl == -5
    assert update.snapshot.interval_seconds == 5 * 60
    assert update.snapshot.current_reading.direction == "FortyFiveDown"


def test_current_available_when_delta_unavailable() -> None:
    current = _reading(1, 110, None)
    source = FakeSource(lambda: _ok_result(current, None))
    queue: Queue[MonitorUpdate] = Queue()
    worker = MonitoringWorker(
        source,
        generation=1,
        poll_interval_seconds=60,
        result_queue=queue,
        clock=lambda: NOW,
    )
    worker.start()
    updates = _collect_until(
        queue,
        lambda items: any(
            i.measurement_status == MeasurementStatus.AVAILABLE for i in items
        ),
    )
    worker.stop()
    update = [u for u in updates if u.snapshot is not None][-1]
    assert update.reading is not None
    assert update.snapshot is not None
    assert update.snapshot.delta_mg_dl is None
    assert update.reading.direction is None


def test_missing_direction_does_not_invalidate_current() -> None:
    current = _reading(1, 140, None)
    previous = _reading(6, 135, "Flat")
    source = FakeSource(lambda: _ok_result(current, previous))
    queue: Queue[MonitorUpdate] = Queue()
    worker = MonitoringWorker(
        source,
        generation=1,
        poll_interval_seconds=60,
        result_queue=queue,
        clock=lambda: NOW,
    )
    worker.start()
    updates = _collect_until(
        queue,
        lambda items: any(i.snapshot is not None for i in items),
    )
    worker.stop()
    update = [u for u in updates if u.snapshot is not None][-1]
    assert update.measurement_status == MeasurementStatus.AVAILABLE
    assert update.snapshot is not None
    assert update.snapshot.delta_mg_dl == 5
    assert update.snapshot.current_reading.direction is None


def test_failed_polling_result_and_recovery() -> None:
    sequence = [
        FetchResult(status=FetchStatus.CONNECTIVITY, message="Connection lost"),
        _ok_result(_reading()),
    ]
    index = {"value": 0}

    def handler() -> FetchResult:
        i = min(index["value"], len(sequence) - 1)
        index["value"] += 1
        return sequence[i]

    source = FakeSource(handler)
    queue: Queue[MonitorUpdate] = Queue()
    worker = MonitoringWorker(
        source,
        generation=3,
        poll_interval_seconds=1,
        result_queue=queue,
        clock=lambda: NOW,
    )
    worker.start()
    updates = _collect_until(
        queue,
        lambda items: (
            any(u.connection_status == ConnectionStatus.CONNECTION_LOST for u in items)
            and any(
                u.connection_status == ConnectionStatus.CONNECTED
                and u.measurement_status == MeasurementStatus.AVAILABLE
                for u in items
            )
        ),
        timeout=4.0,
    )
    worker.stop()

    assert any(u.connection_status == ConnectionStatus.CONNECTION_LOST for u in updates)
    assert any(
        u.connection_status == ConnectionStatus.CONNECTED
        and u.measurement_status == MeasurementStatus.AVAILABLE
        for u in updates
    )


def test_no_overlapping_queries() -> None:
    release = threading.Event()

    def slow() -> FetchResult:
        release.wait(timeout=0.5)
        return _ok_result(_reading())

    source = FakeSource(slow)
    worker = MonitoringWorker(
        source,
        generation=1,
        poll_interval_seconds=60,
        clock=lambda: NOW,
    )
    thread = threading.Thread(target=worker._poll_once)
    thread.start()
    assert _wait_for(lambda: source._active == 1)
    worker._poll_once()
    release.set()
    thread.join(timeout=2)
    assert source.max_active == 1
    assert source.calls == 1
    worker.stop()


def test_worker_shutdown_closes_source() -> None:
    source = FakeSource(
        lambda: FetchResult(status=FetchStatus.NO_DATA, message="No readings available")
    )
    worker = MonitoringWorker(
        source,
        generation=1,
        poll_interval_seconds=60,
        clock=lambda: NOW,
    )
    worker.start()
    assert _wait_for(lambda: source.calls >= 1)
    worker.stop(timeout=2.0, close_source=True)
    assert worker.is_alive is False
    assert source.closed is True


def test_obsolete_generation_updates_are_identifiable() -> None:
    source = FakeSource(lambda: _ok_result(_reading()))
    queue: Queue[MonitorUpdate] = Queue()
    worker = MonitoringWorker(
        source,
        generation=7,
        poll_interval_seconds=60,
        result_queue=queue,
        clock=lambda: NOW,
    )
    worker.start()
    updates = _collect_until(
        queue,
        lambda items: any(
            i.connection_status == ConnectionStatus.CONNECTED for i in items
        ),
    )
    worker.stop()
    assert updates
    assert all(update.generation == 7 for update in updates)


def test_connection_lost_keeps_last_snapshot_as_unverified() -> None:
    current = _reading(1, 124, "Flat")
    previous = _reading(6, 120, "Flat")
    sequence = [
        _ok_result(current, previous),
        FetchResult(status=FetchStatus.CONNECTIVITY, message="Connection lost"),
    ]
    index = {"value": 0}

    def handler() -> FetchResult:
        i = min(index["value"], len(sequence) - 1)
        index["value"] += 1
        return sequence[i]

    source = FakeSource(handler)
    queue: Queue[MonitorUpdate] = Queue()
    worker = MonitoringWorker(
        source,
        generation=1,
        poll_interval_seconds=1,
        result_queue=queue,
        clock=lambda: NOW,
    )
    worker.start()
    updates = _collect_until(
        queue,
        lambda items: any(
            u.measurement_status == MeasurementStatus.UNVERIFIED for u in items
        ),
        timeout=4.0,
    )
    worker.stop()
    lost = [
        u
        for u in updates
        if u.connection_status == ConnectionStatus.CONNECTION_LOST
    ]
    assert lost
    assert lost[-1].reading is not None
    assert lost[-1].snapshot is not None
    assert lost[-1].snapshot.delta_mg_dl == 4
    assert lost[-1].measurement_status == MeasurementStatus.UNVERIFIED


def test_stale_snapshot_is_identified() -> None:
    stale_current = GlucoseReading(
        glucose_mg_dl=100,
        measured_at=NOW - timedelta(minutes=15),
        direction="Flat",
    )
    previous = GlucoseReading(
        glucose_mg_dl=105,
        measured_at=NOW - timedelta(minutes=20),
        direction="Flat",
    )
    source = FakeSource(lambda: _ok_result(stale_current, previous))
    queue: Queue[MonitorUpdate] = Queue()
    worker = MonitoringWorker(
        source,
        generation=1,
        poll_interval_seconds=60,
        result_queue=queue,
        clock=lambda: NOW,
    )
    worker.start()
    updates = _collect_until(
        queue,
        lambda items: any(
            i.measurement_status == MeasurementStatus.STALE for i in items
        ),
    )
    worker.stop()
    stale_updates = [u for u in updates if u.measurement_status == MeasurementStatus.STALE]
    assert stale_updates
    assert stale_updates[-1].snapshot is not None
    assert stale_updates[-1].snapshot.delta_mg_dl == -5


def test_no_mixed_snapshots_across_cycles() -> None:
    first = _ok_result(_reading(1, 120, "Flat"), _reading(6, 115, "Flat"))
    second = _ok_result(_reading(1, 130, "SingleUp"), _reading(6, 120, "Flat"))
    sequence = [first, second]
    index = {"value": 0}

    def handler() -> FetchResult:
        i = min(index["value"], len(sequence) - 1)
        index["value"] += 1
        return sequence[i]

    source = FakeSource(handler)
    queue: Queue[MonitorUpdate] = Queue()
    worker = MonitoringWorker(
        source,
        generation=1,
        poll_interval_seconds=1,
        result_queue=queue,
        clock=lambda: NOW,
    )
    worker.start()
    updates = _collect_until(
        queue,
        lambda items: sum(1 for u in items if u.snapshot is not None) >= 2,
        timeout=4.0,
    )
    worker.stop()
    snapshots = [u.snapshot for u in updates if u.snapshot is not None]
    assert snapshots[0].current_reading.glucose_mg_dl == 120
    assert snapshots[0].delta_mg_dl == 5
    assert snapshots[-1].current_reading.glucose_mg_dl == 130
    assert snapshots[-1].delta_mg_dl == 10
    # Each snapshot is self-contained — never mixes previous from another cycle.
    assert snapshots[-1].previous_reading is not None
    assert snapshots[-1].previous_reading.glucose_mg_dl == 120
