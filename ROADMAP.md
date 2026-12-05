# NightGuard Roadmap

Milestone-based development plan. Implement only the active milestone. Mark a milestone complete only after all acceptance criteria are met.

## M0 — Project initialization

**Status:** Completed

**Goal:** Initialize the repository, virtual environment, minimal GUI shell, documentation, and smoke tests.

**Acceptance criteria:**

- [x] Python project initialized with `pyproject.toml` and requirements files
- [x] Local `.venv` configured; CustomTkinter and pytest installed for M0
- [x] Minimal dark CustomTkinter window can be launched manually
- [x] Automated smoke tests pass without opening a GUI or network connections
- [x] Git and Cursor ignore files configured; `.env.example` tracked with placeholders only
- [x] Project rules and documentation exist (`README.md`, `docs/ARCHITECTURE.md`, `.cursor/rules/project.mdc`)
- [x] Full roadmap documented
- [x] No credentials, real medical data, external DB connections, or future-milestone features

## M1 — Current glucose reading and measurement timestamp

**Status:** Completed

**Goal:** Display the latest glucose value and its measurement timestamp from Nightscout MongoDB (read-only).

**Acceptance criteria:**

- [x] Read-only MongoDB access layer retrieves the latest entry using synthetic or user-provided configuration (no hardcoded secrets)
- [x] Background worker polls outside the GUI thread
- [x] GUI shows glucose value (mg/dL) and measurement age on the main thread
- [x] Clear status when not connected or when no reading is available
- [x] Unit tests cover parsing/selection of the latest reading with synthetic fixtures
- [x] Manual live-database verification by the user


## M2 — Glucose delta and direction

**Status:** Completed

**Goal:** Show change since the previous reading and direction indicator.

**Acceptance criteria:**

- [x] Delta between consecutive readings computed in business logic (testable without GUI)
- [x] Direction/trend displayed in the UI when available
- [x] Missing previous reading handled gracefully
- [x] Synthetic fixtures cover rising, falling, and flat cases
- [x] Manual live-database verification by the user

## M3 — Configurable low glucose alarm

**Status:** Completed

**Goal:** Raise a low-glucose alarm when the reading is below a configurable threshold.

**Acceptance criteria:**

- [x] Configurable low threshold
- [x] Alarm state machine evaluates low glucose independently of the GUI
- [x] UI reflects active low-glucose alarm state
- [x] Tests cover threshold boundary cases with synthetic values
- [x] Manual audio and simulation verification by the user

## M4 — Alarm sound selection and sound testing

**Status:** Implemented — pending manual audio verification

**Goal:** Allow selecting an alarm sound and testing playback on Windows.

**Acceptance criteria:**

- [x] User can select from available alarm sounds
- [x] Test-sound action plays audio without requiring an active alarm
- [x] Audio playback isolated in a dedicated service
- [x] Missing or invalid sound files handled safely
- [ ] Manual audio verification by the user (required before marking M4 fully completed)

## M5 — Alarm snooze and automatic reactivation

**Status:** Planned

**Goal:** Temporarily silence an active alarm and automatically reactivate after snooze expires if the condition remains.

**Acceptance criteria:**

- [ ] Snooze suppresses audible alarm for a defined duration
- [ ] Alarm reactivates automatically when snooze ends and the condition persists
- [ ] Clearing the underlying condition ends the alarm without waiting for snooze expiry
- [ ] Snooze behavior covered by unit tests on the alarm state machine

## M6 — Connectivity failures, invalid readings, and stale data alarms

**Status:** Planned

**Goal:** Alert on connection failures, invalid data, and stale measurements.

**Acceptance criteria:**

- [ ] Distinct handling for connectivity failure, invalid reading, and stale data
- [ ] Configurable staleness threshold based on measurement timestamps (UTC)
- [ ] UI status clearly indicates the failure mode
- [ ] Alarm logic tested with synthetic time and failure scenarios

## M7 — Persistent settings and secure credential storage

**Status:** Planned

**Goal:** Persist local settings and store credentials securely via Windows Credential Manager.

**Acceptance criteria:**

- [ ] Application settings persist across restarts
- [ ] Credentials stored through `keyring` (not plain-text files in the repo)
- [ ] No secrets logged or committed
- [ ] Settings UI or documented configuration path for connection and alarm preferences

## M8 — Desktop integration and night mode

**Status:** Planned

**Goal:** Improve overnight usability with night-oriented UI and desktop integration.

**Acceptance criteria:**

- [ ] Night mode presentation suitable for low-light use
- [ ] Desktop integration appropriate for Windows (for example always-on-top or tray — as scoped in the milestone implementation)
- [ ] Core monitoring remains usable if optional desktop features fail

## M9 — Optional redundant data sources

**Status:** Planned

**Goal:** Optionally support redundant data sources to improve resilience.

**Acceptance criteria:**

- [ ] Optional secondary source can be configured without breaking primary MongoDB monitoring
- [ ] Failover or redundancy behavior is explicit and testable
- [ ] No credentials hardcoded; security rules unchanged

## M10 — Reliability testing and executable distribution

**Status:** Planned

**Goal:** Harden reliability and ship a Windows executable.

**Acceptance criteria:**

- [ ] Reliability-focused tests for monitoring, alarms, and failure modes
- [ ] PyInstaller (or equivalent) packaging produces a runnable Windows executable
- [ ] Packaging documentation included
- [ ] Distribution artifacts do not embed secrets or personal medical data
