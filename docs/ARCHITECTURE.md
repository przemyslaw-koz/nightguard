# NightGuard Architecture

This document describes the intended architecture. Components marked **Implemented (M0)** exist today. Components marked **Planned** belong to future milestones and must not be built ahead of the active roadmap item.

## High-level overview

```text
┌─────────────────────────────────────────────────────────────┐
│                     Main thread (GUI)                       │
│  CustomTkinter window — display readings, status, controls  │
└───────────────────────────▲─────────────────────────────────┘
                            │ thread-safe UI updates
┌───────────────────────────┴─────────────────────────────────┐
│              Background monitoring worker (Planned)         │
│  Poll schedule → data access → alarm evaluation → notify UI │
└───────────┬─────────────────────────────┬───────────────────┘
            │                             │
            ▼                             ▼
┌───────────────────────┐     ┌───────────────────────────────┐
│ Read-only MongoDB     │     │ Alarm state machine (Planned) │
│ data access (Planned) │     │ Low / stale / connectivity    │
└───────────────────────┘     └───────────────┬───────────────┘
                                              │
                                              ▼
                                  ┌───────────────────────────┐
                                  │ Audio playback (Planned)  │
                                  └───────────────────────────┘
```

## Components

### CustomTkinter GUI — Implemented (M0)

- Runs exclusively on the main thread.
- M0 provides a minimal dark window with placeholder glucose (`---`), unit (`mg/dL`), status (`Not connected`), and a development footer.
- Future milestones update labels and controls from thread-safe messages posted by the worker.

### Background monitoring worker — Planned

- Performs all network and database polling off the GUI thread.
- Periodically fetches the latest reading, evaluates freshness and connectivity, and publishes results to the GUI.
- Must never block the UI event loop.

### Read-only MongoDB data access — Planned

- Dedicated module for Nightscout MongoDB Atlas access.
- Uses a read-only database account and TLS verification enabled.
- Credentials come from secure storage / environment configuration — never hardcoded.
- Returns structured reading data (value, timestamp in UTC, optional trend fields) for higher layers.

### Thread-safe worker ↔ GUI communication — Planned

- Worker posts updates via a queue or main-thread scheduling API supported by Tk/CustomTkinter.
- GUI reads updates only on the main thread.
- No shared mutable state without clear synchronization.

### Alarm state machine — Planned (independent)

- Pure business logic, testable without GUI or network.
- Evaluates conditions such as low glucose, stale data, invalid readings, and connectivity failures.
- Owns snooze and automatic reactivation rules (later milestones).
- Emits alarm state changes consumed by the GUI and audio service.

### Audio playback service — Planned

- Windows audio via `winsound` (or equivalent) isolated from GUI and data layers.
- Supports alarm playback and user-initiated sound tests.
- Failures in audio must not crash monitoring.

### Local application settings — Planned

- Persist non-secret preferences (thresholds, poll interval, UI options, selected sound).
- Keep settings separate from credentials.

### Secure credential storage — Planned

- Store production secrets in Windows Credential Manager through `keyring`.
- Never commit secrets; never log connection strings or medical payloads.

## M0 boundary

| Concern                         | M0                          |
|---------------------------------|-----------------------------|
| GUI shell                       | Yes — placeholder only      |
| Package / entry point           | Yes — `main.py`             |
| Tests                           | Smoke import test only      |
| MongoDB / network               | No                          |
| Background polling              | No                          |
| Glucose calculations / deltas   | No                          |
| Alarms / snooze / audio         | No                          |
| Settings / keyring / packaging  | No                          |

## Design constraints

- Prefer simple modules over frameworks.
- Business logic must remain independently testable.
- Use UTC for measurement timestamps internally.
- English for code, docs, and UI labels.
- Implement only the currently requested milestone.
