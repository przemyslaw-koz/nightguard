# NightGuard Architecture

This document describes the intended architecture. Components marked **Implemented** exist for the stated milestone. Components marked **Planned** belong to future milestones and must not be built ahead of the active roadmap item.

## High-level overview

```text
┌─────────────────────────────────────────────────────────────┐
│                     Main thread (GUI)                       │
│  CustomTkinter — value, trend, delta, interval, age, status │
│  after() pumps a thread-safe queue and refreshes age labels │
└───────────────────────────▲─────────────────────────────────┘
                            │ MonitorUpdate (GlucoseSnapshot)
┌───────────────────────────┴─────────────────────────────────┐
│           Background monitoring worker (Implemented M1/M2)  │
│  Immediate first poll → wait interval → fetch → enqueue     │
└───────────┬─────────────────────────────────────────────────┘
            │
            ▼
┌───────────────────────┐     ┌───────────────────────────────┐
│ Read-only MongoDB     │     │ Alarm state machine (Planned) │
│ latest + previous SGV │     │ Low / stale / connectivity    │
└───────────────────────┘     └───────────────┬───────────────┘
                                              │
                                              ▼
                                  ┌───────────────────────────┐
                                  │ Audio playback (Planned)  │
                                  └───────────────────────────┘

Secure credentials (M1): Windows Credential Manager via keyring
Local settings (M1): %LOCALAPPDATA%/NightGuard/settings.json
```

## Components

### CustomTkinter GUI — Implemented (M0–M2)

- Runs exclusively on the main thread.
- Displays glucose value, Nightscout trend glyph, delta, measurement interval, age, connection status, and measurement status.
- Connection settings dialog configures URI (masked) and database name.
- Consumes `MonitorUpdate` messages via `queue.Queue` + `after()`.
- Updates measurement age locally about once per second without extra database queries.
- When a snapshot is stale or unverified, delta and trend are de-emphasized.

### Background monitoring worker — Implemented (M1/M2)

- `nightguard/monitor.py` uses `threading.Thread`, `threading.Event`, and `queue.Queue`.
- Performs the first query immediately after connect, then polls on the configured interval (default 30s).
- Each successful poll publishes one coherent `GlucoseSnapshot` (never mixes readings across cycles).
- Avoids overlapping queries with a non-blocking lock.
- Uses a generation counter so obsolete workers cannot update the active GUI.
- Recovers automatically from transient connectivity failures without spawning extra poller threads.
- Does not evaluate clinical alarms.

### Read-only MongoDB data access — Implemented (M1/M2)

- `nightguard/database.py` uses synchronous PyMongo.
- One `MongoClient` per active connection; closed on shutdown or reconnect.
- Bounded timeouts; TLS with normal certificate verification.
- Reads the latest `entries` document with `type: "sgv"`, then the previous distinct SGV with `date < current`.
- Projects `type`, `sgv`, `date`, and `direction` only.
- Detects conflicting SGV values that share a timestamp; conflicts invalidate the latest reading or suppress delta for the previous reading.
- Distinguishes `ok`, `no_data`, `invalid`, and `connectivity` outcomes.
- Never writes, indexes, or falls back to an older document when the latest is invalid.

### Thread-safe worker ↔ GUI communication — Implemented (M1)

- Worker enqueues `MonitorUpdate` values containing an optional `GlucoseSnapshot`.
- GUI drains the queue on the main thread.
- Updates from a previous generation are discarded.

### Glucose model — Implemented (M1/M2)

- `nightguard/models.py` validates SGV documents, optional direction, UTC timestamps, age/staleness, delta, and interval helpers.
- Trend glyphs are mapped from Nightscout `direction` only — never inferred from delta.
- Provisional 10-minute freshness threshold remains visual indication only.

### Local application settings — Implemented (partial, M1)

- Non-secret settings: database name and poll interval in `%LOCALAPPDATA%/NightGuard/settings.json`.
- Broader settings UI remains planned for later milestones.

### Secure credential storage — Implemented (M1)

- MongoDB URI in Windows Credential Manager via `keyring` (`NightGuard` / `mongodb_uri`).
- Insecure keyring backends are rejected.
- Credentials are never stored in `.env`, settings.json, or the repository.

### Alarm state machine — Planned

- Pure business logic for low glucose, stale data, invalid readings, connectivity failures, snooze, and reactivation.

### Audio playback service — Planned

- Windows audio via `winsound` (or equivalent), isolated from GUI and data layers.

## Delta and distinct measurement selection

1. Load the latest SGV document (sort `date` descending).
2. Reject the latest reading if the same timestamp has conflicting SGV values.
3. Load the previous document with `date: { $lt: current_date }` (duplicate timestamps of the current reading are excluded).
4. If the previous timestamp has conflicting SGV values or fails validation, keep the current reading and leave delta unavailable.
5. Otherwise `delta = current.sgv - previous.sgv` and `interval_seconds` is taken from the real timestamps.

## Connection status versus measurement freshness

| Concern | Meaning |
|---------|---------|
| Connected | MongoDB query path succeeded |
| Connection lost | Database unreachable / auth / network failure |
| Reading available | Latest SGV parsed and within freshness threshold |
| Stale reading | Valid SGV older than the provisional threshold |
| Invalid reading | Latest document present but not usable |
| Unverified reading | Last valid snapshot retained while connectivity is lost |
| No readings available | Empty collection / no SGV documents |

A successful MongoDB query does **not** mean the upstream CGM uploader is working or that the value is clinically current.

## Milestone boundary (M2)

| Concern | M2 |
|---------|----|
| GUI shell + connection dialog | Yes |
| keyring credential storage | Yes |
| MongoDB latest + previous SGV | Yes |
| Background polling (single worker) | Yes |
| Delta / interval / Nightscout trend | Yes |
| Audible alarms / snooze | No |
| High/low classification colors | No |
| System tray / packaging | No |

## Design constraints

- Prefer simple modules over frameworks.
- Business logic must remain independently testable.
- Use UTC for measurement timestamps internally.
- English for code, docs, and UI labels.
- Implement only the currently requested milestone.
- Never log connection strings, passwords, or personal medical payloads.
