# NightGuard

NightGuard is a lightweight Windows desktop application for monitoring glucose readings stored in a Nightscout MongoDB Atlas database.

It is intended as a **supplementary overnight glucose monitor**. Its primary purpose is to display the latest glucose reading and provide audible alerts for low glucose, stale readings, and connectivity failures.

**NightGuard is not a replacement for approved CGM or medical device alarms.** Always rely on your prescribed medical devices and clinical guidance for safety-critical monitoring.

## Technology stack

- Python 3.13
- CustomTkinter (desktop GUI)
- PyMongo (MongoDB connectivity)
- keyring (Windows Credential Manager)
- winsound (Windows alarm audio)
- pytest (automated testing)
- PyInstaller (planned — executable distribution)

## Current status

Milestone 3 adds a configurable **audible low glucose alarm** with continuous looping playback, plus an isolated `--simulate` mode for safe manual testing.

**M3 does not support snooze or sound selection.** It does **not** provide audible alerts for connectivity failures or stale data when no low glucose alarm is already active (planned for M6). NightGuard is **not yet ready to replace existing overnight monitoring**. Successful automated tests do not establish clinical reliability.

See [ROADMAP.md](ROADMAP.md) and [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Requirements

- Windows 10 or later
- Python 3.13
- A dedicated **read-only** MongoDB Atlas user for Nightscout
- MongoDB Atlas **IP Access List** entry for the PC running NightGuard
- Working speakers / audio output for alarm verification

## Installation (Windows PowerShell)

From the repository root:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements-dev.txt
```

Regenerate the default alarm sound (optional; asset is already committed):

```powershell
python scripts\generate_alarm_sound.py
```

## Launch the application

```powershell
.\.venv\Scripts\Activate.ps1
python main.py
```

## Simulation mode (safe manual alarm testing)

```powershell
.\.venv\Scripts\Activate.ps1
python main.py --simulate
```

Simulation mode:

- Never connects to MongoDB
- Never accesses Windows Credential Manager / keyring
- Uses isolated temporary settings (does not overwrite live settings)
- Shows a permanent **SIMULATION MODE** banner
- Feeds the same monitoring, alarm, and audio paths as live mode

Configure a low threshold via **Alarm settings**, then use the simulation controls to inject synthetic readings.

## Low glucose alarm

1. Open **Alarm settings**.
2. Enter a low glucose threshold in **mg/dL** and save.
3. Status becomes **Low glucose alarm armed** and the threshold is shown.
4. When a valid reading is **strictly below** the threshold, the alarm becomes **ACTIVE**, the UI shows **LOW GLUCOSE**, and `assets/sounds/emergency_alarm.wav` loops via `winsound`.
5. Exactly **at** the threshold does **not** activate (boundary rule).
6. Subsequent low readings keep the alarm active without restarting playback.
7. Only a **fresh, valid, verified** reading at/above the threshold (not older than the activating measurement) clears the alarm and stops audio.

Failure behavior while ACTIVE:

- Connectivity loss, missing data, invalid data, stale data, or unverified data **do not** clear the alarm.
- Stale readings above the threshold are **not** treated as proof that glucose is currently safe.

Closing the app while an alarm is active requires confirmation; closing stops monitoring and audio.

### Known M3 limitations

- No snooze / mute / dismiss controls
- No sound selection
- No audible connectivity or stale-data alarms unless a low glucose alarm is already active (M6)
- Playback start does not prove the speaker is audible in the room

## First-run connection configuration

1. Launch the application (non-simulation).
2. When no MongoDB URI is stored, a connection dialog appears.
3. Enter the MongoDB connection URI (masked) and database name (default: `nightscout`).
4. Use **Test Connection**, then **Save & Connect**.

Expected URI shape (placeholders only):

```text
mongodb+srv://USERNAME:PASSWORD@HOST/?retryWrites=true&w=majority
```

## Secure credential storage

- MongoDB URI → Windows Credential Manager via `keyring` (`NightGuard` / `mongodb_uri`)
- Non-secret settings (database name, poll interval, low threshold) → `%LOCALAPPDATA%\NightGuard\settings.json`

## Run tests

```powershell
.\.venv\Scripts\Activate.ps1
pytest
```

Tests use synthetic data and mocks only (no MongoDB, keyring secrets, GUI session, or audible playback).

## Security guidelines

- Never commit real credentials, connection strings, or personal medical data.
- Never store the MongoDB URI in `.env` or settings.json.
- Do not disable TLS certificate verification.
- Automated tests must use synthetic data only.

## Medical monitoring limitations

- NightGuard is a supplementary tool, not a medical device.
- It must not replace CGM receiver alarms, pump alarms, or other approved alert systems.
- Reachable MongoDB does not mean the CGM uploader is working or that the reading is fresh.
- Until M6, connectivity/stale failures without an active low alarm may be silent.
- Always maintain independent, clinically approved monitoring and emergency plans.
