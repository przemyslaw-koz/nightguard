"""Tests for secure credential storage helpers (mocked keyring)."""

from __future__ import annotations

from pathlib import Path

import pytest

from nightguard.credentials import (
    CREDENTIAL_KEY,
    SERVICE_NAME,
    CredentialStoreError,
    delete_mongodb_uri,
    ensure_secure_backend,
    get_mongodb_uri,
    set_mongodb_uri,
)
from nightguard.settings import AppSettings, load_settings, save_settings, settings_as_dict


class MemoryKeyring:
    def __init__(self) -> None:
        self._data: dict[tuple[str, str], str] = {}
        self.fail_get = False
        self.fail_set = False

    def get_password(self, service_name: str, username: str) -> str | None:
        if self.fail_get:
            raise RuntimeError("synthetic get failure")
        return self._data.get((service_name, username))

    def set_password(self, service_name: str, username: str, password: str) -> None:
        if self.fail_set:
            raise RuntimeError("synthetic set failure")
        self._data[(service_name, username)] = password

    def delete_password(self, service_name: str, username: str) -> None:
        self._data.pop((service_name, username), None)


# Appear as Windows Credential Manager to satisfy the secure-backend check.
MemoryKeyring.__module__ = "keyring.backends.Windows"
MemoryKeyring.__name__ = "WinVaultKeyring"


class FakePlaintext:
    def get_password(self, service_name: str, username: str) -> str | None:
        return None

    def set_password(self, service_name: str, username: str, password: str) -> None:
        return None

    def delete_password(self, service_name: str, username: str) -> None:
        return None


FakePlaintext.__module__ = "keyring.backends.file"
FakePlaintext.__name__ = "PlaintextKeyring"


PLACEHOLDER_URI = "mongodb+srv://USERNAME:PASSWORD@HOST/?retryWrites=true&w=majority"


def test_save_and_load_credentials_with_mocked_backend() -> None:
    backend = MemoryKeyring()
    set_mongodb_uri(PLACEHOLDER_URI, backend=backend)
    loaded = get_mongodb_uri(backend=backend)
    assert loaded == PLACEHOLDER_URI
    assert backend._data[(SERVICE_NAME, CREDENTIAL_KEY)] == PLACEHOLDER_URI


def test_missing_credentials_return_none() -> None:
    backend = MemoryKeyring()
    assert get_mongodb_uri(backend=backend) is None


def test_credential_storage_failure_is_sanitized() -> None:
    backend = MemoryKeyring()
    backend.fail_set = True
    with pytest.raises(CredentialStoreError) as exc_info:
        set_mongodb_uri(PLACEHOLDER_URI, backend=backend)

    message = str(exc_info.value)
    assert "PASSWORD" not in message
    assert PLACEHOLDER_URI not in message
    assert "secure storage" in message.lower()


def test_insecure_backend_rejected() -> None:
    with pytest.raises(CredentialStoreError, match="Secure credential storage"):
        ensure_secure_backend(FakePlaintext())


def test_settings_do_not_persist_credentials(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    save_settings(
        AppSettings(
            database_name="nightscout",
            poll_interval_seconds=30,
            low_glucose_threshold_mg_dl=75,
        ),
        path=path,
    )
    text = path.read_text(encoding="utf-8")
    assert "PASSWORD" not in text
    assert "USERNAME" not in text
    assert "mongodb+srv" not in text
    loaded = load_settings(path)
    assert "uri" not in settings_as_dict(loaded)
    assert loaded.database_name == "nightscout"
    assert loaded.low_glucose_threshold_mg_dl == 75


def test_threshold_persists_and_reloads(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    save_settings(
        AppSettings(low_glucose_threshold_mg_dl=70),
        path=path,
    )
    loaded = load_settings(path)
    assert loaded.low_glucose_threshold_mg_dl == 70


def test_missing_threshold_loads_as_none(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    path.write_text(
        '{"database_name": "nightscout", "poll_interval_seconds": 30}\n',
        encoding="utf-8",
    )
    loaded = load_settings(path)
    assert loaded.low_glucose_threshold_mg_dl is None


def test_delete_missing_credentials_is_safe() -> None:
    backend = MemoryKeyring()
    delete_mongodb_uri(backend=backend)
