"""Read-only MongoDB access for Nightscout glucose entries."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Mapping
from urllib.parse import urlparse

from pymongo import MongoClient
from pymongo.collection import Collection
from pymongo.errors import ConfigurationError, ConnectionFailure, OperationFailure, PyMongoError

from nightguard.models import (
    GlucoseReading,
    GlucoseSnapshot,
    MeasurementValidationError,
    build_snapshot,
    parse_sgv_document,
)


ENTRIES_COLLECTION = "entries"
SGV_FILTER: dict[str, str] = {"type": "sgv"}
SGV_PROJECTION: dict[str, int] = {
    "_id": 0,
    "type": 1,
    "sgv": 1,
    "date": 1,
    "direction": 1,
}
SGV_SORT: list[tuple[str, int]] = [("date", -1)]
_CONFLICT_SCAN_LIMIT = 20

SERVER_SELECTION_TIMEOUT_MS = 5000
CONNECT_TIMEOUT_MS = 5000
SOCKET_TIMEOUT_MS = 5000
OPERATION_TIMEOUT_MS = 10000


class FetchStatus(str, Enum):
    OK = "ok"
    NO_DATA = "no_data"
    INVALID = "invalid"
    CONNECTIVITY = "connectivity"


@dataclass(frozen=True)
class FetchResult:
    """Outcome of a latest-measurement fetch. Never includes secrets."""

    status: FetchStatus
    reading: GlucoseReading | None = None
    snapshot: GlucoseSnapshot | None = None
    message: str = ""


class DatabaseError(RuntimeError):
    """Base class for sanitized database failures."""


class ConnectivityError(DatabaseError):
    """MongoDB is unreachable, unauthorized, or misconfigured."""


class GlucoseDataSource:
    """Synchronous read-only glucose data source backed by PyMongo."""

    def __init__(
        self,
        uri: str,
        database_name: str,
        *,
        client: MongoClient | None = None,
    ) -> None:
        cleaned_uri = (uri or "").strip()
        if not cleaned_uri:
            raise ConnectivityError("MongoDB connection URI is required.")
        _validate_uri_shape(cleaned_uri)

        db_name = (database_name or "").strip()
        if not db_name:
            raise ConnectivityError("MongoDB database name is required.")

        self._database_name = db_name
        self._owns_client = client is None
        try:
            self._client = client or MongoClient(
                cleaned_uri,
                serverSelectionTimeoutMS=SERVER_SELECTION_TIMEOUT_MS,
                connectTimeoutMS=CONNECT_TIMEOUT_MS,
                socketTimeoutMS=SOCKET_TIMEOUT_MS,
                timeoutMS=OPERATION_TIMEOUT_MS,
                tls=True,
            )
        except ConfigurationError as exc:
            raise ConnectivityError("Invalid MongoDB connection URI.") from exc
        except PyMongoError as exc:
            raise ConnectivityError(_sanitize_mongo_message(exc)) from exc

    @property
    def database_name(self) -> str:
        return self._database_name

    def _entries(self) -> Collection:
        return self._client[self._database_name][ENTRIES_COLLECTION]

    def test_connection(self) -> None:
        """Verify connectivity and read access to the entries collection.

        An empty collection is a valid result when permissions are correct.
        """
        try:
            self._client.admin.command("ping")
            # Read probe: never writes; empty result is acceptable.
            self._entries().find_one(
                SGV_FILTER,
                projection=SGV_PROJECTION,
                sort=SGV_SORT,
            )
        except OperationFailure as exc:
            raise ConnectivityError(_map_operation_failure(exc)) from exc
        except ConfigurationError as exc:
            raise ConnectivityError("Invalid MongoDB connection URI.") from exc
        except ConnectionFailure as exc:
            raise ConnectivityError(
                "Unable to reach MongoDB. Check the network and Atlas IP Access List."
            ) from exc
        except PyMongoError as exc:
            raise ConnectivityError(_sanitize_mongo_message(exc)) from exc

    def fetch_latest(self, *, now: datetime | None = None) -> FetchResult:
        """Fetch the latest SGV and the previous distinct measurement as one snapshot."""
        clock = now or datetime.now(timezone.utc)
        try:
            document = self._entries().find_one(
                SGV_FILTER,
                projection=SGV_PROJECTION,
                sort=SGV_SORT,
            )
        except OperationFailure as exc:
            return FetchResult(
                status=FetchStatus.CONNECTIVITY,
                message=_map_operation_failure(exc),
            )
        except ConfigurationError:
            return FetchResult(
                status=FetchStatus.CONNECTIVITY,
                message="Invalid MongoDB connection URI.",
            )
        except ConnectionFailure:
            return FetchResult(
                status=FetchStatus.CONNECTIVITY,
                message="Unable to reach MongoDB. Check the network and Atlas IP Access List.",
            )
        except PyMongoError as exc:
            return FetchResult(
                status=FetchStatus.CONNECTIVITY,
                message=_sanitize_mongo_message(exc),
            )

        if document is None:
            return FetchResult(
                status=FetchStatus.NO_DATA,
                message="No readings available",
            )

        current_ms = _document_date_ms(document)
        if current_ms is None:
            return FetchResult(status=FetchStatus.INVALID, message="Invalid reading")

        try:
            if self._has_conflicting_sgv_at_date(current_ms):
                return FetchResult(
                    status=FetchStatus.INVALID,
                    message="Invalid reading",
                )
            current = parse_sgv_document(document, now=clock)
        except MeasurementValidationError:
            return FetchResult(status=FetchStatus.INVALID, message="Invalid reading")
        except OperationFailure as exc:
            return FetchResult(
                status=FetchStatus.CONNECTIVITY,
                message=_map_operation_failure(exc),
            )
        except ConnectionFailure:
            return FetchResult(
                status=FetchStatus.CONNECTIVITY,
                message="Unable to reach MongoDB. Check the network and Atlas IP Access List.",
            )
        except PyMongoError as exc:
            return FetchResult(
                status=FetchStatus.CONNECTIVITY,
                message=_sanitize_mongo_message(exc),
            )

        previous = self._fetch_previous_distinct(current_ms, clock=clock)
        snapshot = build_snapshot(current, previous)
        return FetchResult(
            status=FetchStatus.OK,
            reading=current,
            snapshot=snapshot,
        )

    def _fetch_previous_distinct(
        self,
        current_timestamp_ms: int | float,
        *,
        clock: datetime,
    ) -> GlucoseReading | None:
        """Return the latest SGV strictly earlier than the current timestamp."""
        try:
            previous_doc = self._entries().find_one(
                {"type": "sgv", "date": {"$lt": current_timestamp_ms}},
                projection=SGV_PROJECTION,
                sort=SGV_SORT,
            )
        except PyMongoError:
            # Connectivity during the secondary read is reported by the caller path
            # only when the primary read fails; treat secondary failure as no delta.
            return None

        if previous_doc is None:
            return None

        previous_ms = _document_date_ms(previous_doc)
        if previous_ms is None:
            return None

        try:
            if self._has_conflicting_sgv_at_date(previous_ms):
                return None
            return parse_sgv_document(previous_doc, now=clock)
        except MeasurementValidationError:
            return None
        except PyMongoError:
            return None

    def _has_conflicting_sgv_at_date(self, date_ms: int | float) -> bool:
        """True when multiple distinct SGV values share the same timestamp."""
        cursor = (
            self._entries()
            .find(
                {"type": "sgv", "date": date_ms},
                projection={"_id": 0, "sgv": 1},
            )
            .limit(_CONFLICT_SCAN_LIMIT)
        )
        return _sgv_values_conflict(cursor)

    def close(self) -> None:
        """Close the underlying MongoClient when owned by this data source."""
        if self._owns_client and self._client is not None:
            self._client.close()


def _sgv_values_conflict(documents: Any) -> bool:
    parsed: set[int] = set()
    saw_unparseable = False
    count = 0
    for doc in documents:
        count += 1
        raw = doc.get("sgv") if isinstance(doc, Mapping) else None
        try:
            if isinstance(raw, bool) or raw is None:
                saw_unparseable = True
                continue
            parsed.add(int(round(float(raw))))
        except (TypeError, ValueError):
            saw_unparseable = True
    if count <= 1:
        return False
    if saw_unparseable:
        return True
    return len(parsed) > 1


def _document_date_ms(document: Mapping[str, Any]) -> int | float | None:
    raw = document.get("date")
    if isinstance(raw, bool) or raw is None:
        return None
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    if value < 0:
        return None
    return int(value) if value.is_integer() else value


def _validate_uri_shape(uri: str) -> None:
    """Reject obviously invalid URIs without echoing secrets."""
    lowered = uri.lower()
    if not (lowered.startswith("mongodb://") or lowered.startswith("mongodb+srv://")):
        raise ConnectivityError(
            "Invalid MongoDB connection URI. Expected mongodb:// or mongodb+srv://."
        )
    try:
        parsed = urlparse(uri)
    except Exception as exc:  # noqa: BLE001
        raise ConnectivityError("Invalid MongoDB connection URI.") from exc
    if not parsed.scheme or not parsed.netloc:
        raise ConnectivityError("Invalid MongoDB connection URI.")


def _map_operation_failure(exc: OperationFailure) -> str:
    code = getattr(exc, "code", None)
    # Authentication / authorization codes commonly seen with Atlas.
    if code in {18, 13, 11, 8000, 8001, 8002}:
        if code == 13:
            return "Insufficient database privileges. Use a dedicated read-only user."
        return "MongoDB authentication failed. Check the username and password."
    details = str(exc).lower()
    if "auth" in details:
        return "MongoDB authentication failed. Check the username and password."
    if "not authorized" in details or "unauthorized" in details:
        return "Insufficient database privileges. Use a dedicated read-only user."
    return "MongoDB operation failed. Check the URI, database name, and user permissions."


def _sanitize_mongo_message(exc: BaseException) -> str:
    """Map PyMongo errors to short messages that never include the URI or password."""
    text = str(exc).lower()
    if "authentication" in text or "auth failed" in text or "bad auth" in text:
        return "MongoDB authentication failed. Check the username and password."
    if "timed out" in text or "timeout" in text:
        return "Connection timed out. Check the network and Atlas IP Access List."
    if "name or service not known" in text or "nodename" in text or "dns" in text:
        return "Unable to resolve MongoDB host. Check the URI and network DNS."
    if "ssl" in text or "tls" in text:
        return "TLS connection failed. Certificate verification remains required."
    if "ip" in text and "whitelist" in text:
        return "Unable to reach MongoDB. Check the Atlas IP Access List."
    return "Unable to connect to MongoDB. Check the URI, network, and Atlas settings."


def document_fields_for_tests(document: Mapping[str, Any]) -> dict[str, Any]:
    """Test helper: project only M2 fields from a synthetic document."""
    return {
        key: document[key]
        for key in ("type", "sgv", "date", "direction")
        if key in document
    }
