"""Shared connection and measurement status enums."""

from __future__ import annotations

from enum import Enum


class ConnectionStatus(str, Enum):
    NOT_CONFIGURED = "not_configured"
    CONNECTING = "connecting"
    CONNECTED = "connected"
    CONNECTION_LOST = "connection_lost"


class MeasurementStatus(str, Enum):
    NONE = "no_readings"
    AVAILABLE = "reading_available"
    STALE = "stale_reading"
    INVALID = "invalid_reading"
    UNVERIFIED = "unverified_reading"
