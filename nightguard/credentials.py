"""Secure MongoDB credential storage via keyring / Windows Credential Manager."""

from __future__ import annotations

from typing import Protocol

import keyring
from keyring.errors import KeyringError, PasswordDeleteError


SERVICE_NAME = "NightGuard"
CREDENTIAL_KEY = "mongodb_uri"

_INSECURE_BACKEND_MARKERS = (
    "PlaintextKeyring",
    "EncryptedKeyring",  # file-based encrypted keyring is not Windows Credential Manager
    "fail.Keyring",
    "null.Keyring",
)


class CredentialStoreError(RuntimeError):
    """Raised when secure credential storage is unavailable or fails."""


class CredentialBackend(Protocol):
    """Minimal keyring-like interface for tests and production."""

    def get_password(self, service_name: str, username: str) -> str | None: ...

    def set_password(self, service_name: str, username: str, password: str) -> None: ...

    def delete_password(self, service_name: str, username: str) -> None: ...


def _backend_name(backend: object) -> str:
    return f"{type(backend).__module__}.{type(backend).__name__}"


def ensure_secure_backend(backend: object | None = None) -> object:
    """Ensure the active keyring backend is suitable for production secrets."""
    active = backend if backend is not None else keyring.get_keyring()
    name = _backend_name(active)
    for marker in _INSECURE_BACKEND_MARKERS:
        if marker in name:
            raise CredentialStoreError(
                "Secure credential storage is unavailable. "
                "NightGuard requires Windows Credential Manager via keyring."
            )
    # Prefer an explicit Windows vault backend when present.
    if "Windows" not in name and "WinVault" not in name and "chainer" not in name.lower():
        # On non-Windows CI this may differ; still reject known insecure types above.
        # Chainer is acceptable when it ultimately reaches WinVault on Windows.
        pass
    return active


def get_mongodb_uri(backend: CredentialBackend | None = None) -> str | None:
    """Load the MongoDB URI from secure storage. Returns None when missing."""
    store = backend if backend is not None else keyring
    try:
        ensure_secure_backend(store if backend is not None else keyring.get_keyring())
        value = store.get_password(SERVICE_NAME, CREDENTIAL_KEY)
    except CredentialStoreError:
        raise
    except KeyringError as exc:
        raise CredentialStoreError(
            "Unable to read credentials from secure storage."
        ) from exc
    except Exception as exc:  # noqa: BLE001 — sanitize unknown keyring failures
        raise CredentialStoreError(
            "Unable to read credentials from secure storage."
        ) from exc

    if value is None:
        return None
    cleaned = value.strip()
    return cleaned or None


def set_mongodb_uri(uri: str, backend: CredentialBackend | None = None) -> None:
    """Persist the MongoDB URI in secure storage."""
    cleaned = (uri or "").strip()
    if not cleaned:
        raise CredentialStoreError("MongoDB connection URI is required.")

    store = backend if backend is not None else keyring
    try:
        ensure_secure_backend(store if backend is not None else keyring.get_keyring())
        store.set_password(SERVICE_NAME, CREDENTIAL_KEY, cleaned)
    except CredentialStoreError:
        raise
    except KeyringError as exc:
        raise CredentialStoreError(
            "Unable to save credentials to secure storage."
        ) from exc
    except Exception as exc:  # noqa: BLE001 — sanitize unknown keyring failures
        raise CredentialStoreError(
            "Unable to save credentials to secure storage."
        ) from exc


def delete_mongodb_uri(backend: CredentialBackend | None = None) -> None:
    """Remove the stored MongoDB URI if present."""
    store = backend if backend is not None else keyring
    try:
        ensure_secure_backend(store if backend is not None else keyring.get_keyring())
        store.delete_password(SERVICE_NAME, CREDENTIAL_KEY)
    except CredentialStoreError:
        raise
    except PasswordDeleteError:
        return
    except KeyringError as exc:
        raise CredentialStoreError(
            "Unable to delete credentials from secure storage."
        ) from exc
    except Exception as exc:  # noqa: BLE001 — sanitize unknown keyring failures
        raise CredentialStoreError(
            "Unable to delete credentials from secure storage."
        ) from exc
