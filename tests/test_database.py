"""Tests for read-only MongoDB glucose data access (mocked)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest
from pymongo.errors import ConnectionFailure, OperationFailure

from nightguard.database import (
    ENTRIES_COLLECTION,
    SGV_FILTER,
    SGV_PROJECTION,
    SGV_SORT,
    ConnectivityError,
    FetchStatus,
    GlucoseDataSource,
)


NOW = datetime(2026, 12, 5, 16, 0, 0, tzinfo=timezone.utc)
CURRENT_MS = int((NOW - timedelta(minutes=1)).timestamp() * 1000)
PREVIOUS_MS = int((NOW - timedelta(minutes=6)).timestamp() * 1000)
PLACEHOLDER_URI = "mongodb+srv://USERNAME:PASSWORD@HOST/?retryWrites=true&w=majority"


def _collection_mock(
    *,
    latest: dict | None,
    previous: dict | None = None,
    conflict_docs_by_date: dict[int, list[dict]] | None = None,
) -> MagicMock:
    collection = MagicMock()
    conflict_docs_by_date = conflict_docs_by_date or {}

    def find_one(filter_doc, projection=None, sort=None):
        assert projection == SGV_PROJECTION or projection is not None
        assert sort == SGV_SORT
        if filter_doc == SGV_FILTER:
            return latest
        if "date" in filter_doc and isinstance(filter_doc["date"], dict):
            assert "$lt" in filter_doc["date"]
            assert filter_doc["type"] == "sgv"
            if latest is not None:
                assert filter_doc["date"]["$lt"] == latest["date"]
            return previous
        return None

    def find(filter_doc, projection=None):
        date_value = filter_doc.get("date")
        docs = conflict_docs_by_date.get(date_value, [])
        if not docs and latest is not None and date_value == latest.get("date"):
            docs = [latest]
        if (
            not docs
            and previous is not None
            and date_value == previous.get("date")
        ):
            docs = [previous]
        cursor = MagicMock()
        cursor.limit.return_value = list(docs)
        return cursor

    collection.find_one.side_effect = find_one
    collection.find.side_effect = find
    return collection


def _source_with_collection(collection: MagicMock) -> GlucoseDataSource:
    client = MagicMock()
    database = MagicMock()
    client.__getitem__.return_value = database
    database.__getitem__.return_value = collection
    return GlucoseDataSource(PLACEHOLDER_URI, "nightscout", client=client)


def test_fetch_uses_entries_collection_and_query_shape() -> None:
    latest = {
        "type": "sgv",
        "sgv": 124,
        "date": CURRENT_MS,
        "direction": "FortyFiveDown",
    }
    previous = {
        "type": "sgv",
        "sgv": 129,
        "date": PREVIOUS_MS,
        "direction": "Flat",
    }
    collection = _collection_mock(latest=latest, previous=previous)
    source = _source_with_collection(collection)

    result = source.fetch_latest(now=NOW)

    database = source._client.__getitem__.return_value
    source._client.__getitem__.assert_called_with("nightscout")
    database.__getitem__.assert_called_with(ENTRIES_COLLECTION)
    assert SGV_FILTER == {"type": "sgv"}
    assert SGV_SORT == [("date", -1)]
    assert SGV_PROJECTION == {
        "_id": 0,
        "type": 1,
        "sgv": 1,
        "date": 1,
        "direction": 1,
    }
    assert result.status == FetchStatus.OK
    assert result.reading is not None
    assert result.reading.glucose_mg_dl == 124
    assert result.reading.direction == "FortyFiveDown"
    assert result.snapshot is not None
    assert result.snapshot.delta_mg_dl == -5
    assert result.snapshot.interval_seconds == 5 * 60

    # Latest then previous distinct query.
    assert collection.find_one.call_count >= 2
    second_filter = collection.find_one.call_args_list[1].args[0]
    assert second_filter == {"type": "sgv", "date": {"$lt": CURRENT_MS}}


def test_empty_collection_returns_no_data() -> None:
    collection = _collection_mock(latest=None)
    source = _source_with_collection(collection)

    result = source.fetch_latest(now=NOW)

    assert result.status == FetchStatus.NO_DATA
    assert result.reading is None
    assert result.snapshot is None


def test_single_measurement_has_no_delta() -> None:
    latest = {"type": "sgv", "sgv": 110, "date": CURRENT_MS, "direction": "Flat"}
    collection = _collection_mock(latest=latest, previous=None)
    source = _source_with_collection(collection)

    result = source.fetch_latest(now=NOW)

    assert result.status == FetchStatus.OK
    assert result.snapshot is not None
    assert result.snapshot.delta_mg_dl is None
    assert result.snapshot.previous_reading is None


def test_connectivity_failure() -> None:
    collection = MagicMock()
    collection.find_one.side_effect = ConnectionFailure("synthetic timeout")
    source = _source_with_collection(collection)

    result = source.fetch_latest(now=NOW)

    assert result.status == FetchStatus.CONNECTIVITY
    assert "PASSWORD" not in result.message
    assert "mongodb+srv" not in result.message.lower()


def test_invalid_latest_measurement_not_replaced() -> None:
    latest = {"type": "sgv", "sgv": "bad", "date": CURRENT_MS}
    previous = {"type": "sgv", "sgv": 120, "date": PREVIOUS_MS}
    collection = _collection_mock(latest=latest, previous=previous)
    source = _source_with_collection(collection)

    result = source.fetch_latest(now=NOW)

    assert result.status == FetchStatus.INVALID
    assert result.reading is None
    assert result.snapshot is None


def test_invalid_previous_measurement_keeps_current_without_delta() -> None:
    latest = {"type": "sgv", "sgv": 124, "date": CURRENT_MS, "direction": "Flat"}
    previous = {"type": "sgv", "sgv": "bad", "date": PREVIOUS_MS}
    collection = _collection_mock(latest=latest, previous=previous)
    source = _source_with_collection(collection)

    result = source.fetch_latest(now=NOW)

    assert result.status == FetchStatus.OK
    assert result.reading is not None
    assert result.reading.glucose_mg_dl == 124
    assert result.snapshot is not None
    assert result.snapshot.delta_mg_dl is None


def test_duplicate_timestamps_ignored_for_previous_selection() -> None:
    latest = {"type": "sgv", "sgv": 124, "date": CURRENT_MS}
    # Previous query uses $lt, so same-timestamp duplicates never become previous.
    previous = {"type": "sgv", "sgv": 120, "date": PREVIOUS_MS}
    collection = _collection_mock(latest=latest, previous=previous)
    source = _source_with_collection(collection)

    result = source.fetch_latest(now=NOW)

    second_filter = collection.find_one.call_args_list[1].args[0]
    assert second_filter["date"]["$lt"] == CURRENT_MS
    assert result.snapshot is not None
    assert result.snapshot.delta_mg_dl == 4


def test_conflicting_duplicate_latest_is_invalid() -> None:
    latest = {"type": "sgv", "sgv": 124, "date": CURRENT_MS}
    conflicts = {
        CURRENT_MS: [
            {"sgv": 124},
            {"sgv": 130},
        ]
    }
    collection = _collection_mock(
        latest=latest,
        previous={"type": "sgv", "sgv": 120, "date": PREVIOUS_MS},
        conflict_docs_by_date=conflicts,
    )
    source = _source_with_collection(collection)

    result = source.fetch_latest(now=NOW)

    assert result.status == FetchStatus.INVALID
    assert result.snapshot is None


def test_conflicting_previous_makes_delta_unavailable() -> None:
    latest = {"type": "sgv", "sgv": 124, "date": CURRENT_MS, "direction": "Flat"}
    previous = {"type": "sgv", "sgv": 120, "date": PREVIOUS_MS}
    conflicts = {
        CURRENT_MS: [latest],
        PREVIOUS_MS: [{"sgv": 120}, {"sgv": 118}],
    }
    collection = _collection_mock(
        latest=latest,
        previous=previous,
        conflict_docs_by_date=conflicts,
    )
    source = _source_with_collection(collection)

    result = source.fetch_latest(now=NOW)

    assert result.status == FetchStatus.OK
    assert result.reading is not None
    assert result.snapshot is not None
    assert result.snapshot.delta_mg_dl is None


def test_test_connection_empty_collection_ok() -> None:
    collection = MagicMock()
    collection.find_one.return_value = None
    client = MagicMock()
    database = MagicMock()
    client.__getitem__.return_value = database
    database.__getitem__.return_value = collection
    source = GlucoseDataSource(PLACEHOLDER_URI, "nightscout", client=client)

    source.test_connection()

    client.admin.command.assert_called_once_with("ping")
    collection.find_one.assert_called_once()


def test_test_connection_auth_failure_sanitized() -> None:
    collection = MagicMock()
    client = MagicMock()
    database = MagicMock()
    client.__getitem__.return_value = database
    database.__getitem__.return_value = collection
    client.admin.command.side_effect = OperationFailure("auth failed", code=18)
    source = GlucoseDataSource(PLACEHOLDER_URI, "nightscout", client=client)

    with pytest.raises(ConnectivityError) as exc_info:
        source.test_connection()

    message = str(exc_info.value)
    assert "PASSWORD" not in message
    assert "authentication" in message.lower() or "username" in message.lower()


def test_invalid_uri_rejected_without_client() -> None:
    with pytest.raises(ConnectivityError, match="Invalid MongoDB connection URI"):
        GlucoseDataSource("not-a-uri", "nightscout")


def test_close_closes_owned_client() -> None:
    client = MagicMock()
    database = MagicMock()
    collection = MagicMock()
    client.__getitem__.return_value = database
    database.__getitem__.return_value = collection
    source = GlucoseDataSource(PLACEHOLDER_URI, "nightscout", client=client)
    owned = GlucoseDataSource.__new__(GlucoseDataSource)
    owned._database_name = "nightscout"
    owned._owns_client = True
    owned._client = MagicMock()
    owned.close()
    owned._client.close.assert_called_once()
    source.close()
    client.close.assert_not_called()


def test_no_write_operations_on_fetch() -> None:
    collection = _collection_mock(latest=None)
    source = _source_with_collection(collection)
    source.fetch_latest(now=NOW)

    assert collection.insert_one.call_count == 0
    assert collection.insert_many.call_count == 0
    assert collection.update_one.call_count == 0
    assert collection.update_many.call_count == 0
    assert collection.delete_one.call_count == 0
    assert collection.delete_many.call_count == 0
    assert collection.bulk_write.call_count == 0
    assert collection.create_index.call_count == 0
