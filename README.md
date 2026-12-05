# NightGuard

NightGuard is a lightweight Windows desktop application for monitoring glucose readings stored in a Nightscout MongoDB Atlas database.

It is intended as a **supplementary overnight glucose monitor**. Its primary purpose is to display the latest glucose reading and provide audible alerts for low glucose, stale readings, and connectivity failures.

**NightGuard is not a replacement for approved CGM or medical device alarms.** Always rely on your prescribed medical devices and clinical guidance for safety-critical monitoring.

## Technology stack

- Python 3.13
- CustomTkinter (desktop GUI)
- PyMongo (MongoDB connectivity)
- keyring (Windows Credential Manager)
- pytest (automated testing)
- winsound (planned — Windows audio)
- PyInstaller (planned — executable distribution)

## Current status

Milestone 2 displays the latest glucose value, Nightscout trend direction, delta versus the previous distinct measurement, and the actual interval between those measurements.

**M2 does not provide audible glucose alarms and must not be used as an overnight alarm system.** Direct database connectivity does not guarantee that the upstream CGM uploader is operational.

See [ROADMAP.md](ROADMAP.md) and [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Requirements

- Windows 10 or later
- Python 3.13
- A dedicated **read-only** MongoDB Atlas user for Nightscout
- MongoDB Atlas **IP Access List** entry for the PC running NightGuard

## Installation (Windows PowerShell)

From the repository root:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements-dev.txt
```

If dependencies change after an update:

```powershell
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
```

If script execution is restricted, run once (current user):

```powershell
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
```

## Launch the application

```powershell
.\.venv\Scripts\Activate.ps1
python main.py
```

## First-run connection configuration

1. Launch the application.
2. When no MongoDB URI is stored, a connection dialog appears.
3. Enter the MongoDB connection URI (masked input) and database name (default: `nightscout`).
4. Use **Test Connection** to verify connectivity and read access without saving.
5. Use **Save & Connect** to store settings after a successful validation.

Expected URI shape (placeholders only):

```text
mongodb+srv://USERNAME:PASSWORD@HOST/?retryWrites=true&w=majority
```

Provide the real URI only through the application GUI. Do not paste credentials into chat, source files, or `.env` files.

Re-open the dialog anytime with **Connection settings** to replace credentials.

## Secure credential storage

- The MongoDB URI is stored in **Windows Credential Manager** through `keyring`.
- Service name: `NightGuard`
- Credential key: `mongodb_uri`
- Non-secret settings (database name, poll interval) are stored in `%LOCALAPPDATA%\NightGuard\settings.json`.
- Credentials are never written to the repository, `.env` files, or plaintext config files.

## MongoDB access requirements

- Use a dedicated **read-only** database user.
- Allow this computer in the Atlas **IP Access List**.
- NightGuard reads the latest `type: "sgv"` document and the previous distinct SGV (`date` strictly earlier) from `entries`.
- TLS certificate verification remains enabled.

## Delta, trend, and interval

- **Delta** = current glucose − previous distinct glucose (`+5`, `-7`, or `0`).
- The previous measurement must have a strictly earlier timestamp; duplicate timestamps are skipped.
- If the previous reading is missing, invalid, or conflicted, delta shows `—` (never a fake zero).
- **Trend** comes only from Nightscout `direction` (for example `FortyFiveDown` → `↘`). It is not derived from delta.
- Missing / `NONE` / `NOT COMPUTABLE` / `RATE OUT OF RANGE` / unknown directions hide the arrow.
- The UI shows the **actual** interval between the two measurements (not an assumed 5 minutes).
- When a snapshot is stale or unverified, delta and trend are de-emphasized so they are not treated as a current change.

## Polling behaviour

- After a successful save/connect, NightGuard queries immediately, then about every 30 seconds.
- Each poll returns one coherent snapshot (current + previous/delta/trend/interval together).
- Database work runs on a background thread; the GUI stays on the main thread.
- Measurement age updates about once per second from the stored measurement timestamp (not from the last query time).
- Connection status (Connected / Connection lost) is separate from measurement freshness (current / stale / invalid / unverified).

## Run tests

```powershell
.\.venv\Scripts\Activate.ps1
pytest
```

Automated tests use synthetic data and mocks only. They do not access MongoDB Atlas or Windows Credential Manager secrets.

## Security guidelines

- Never commit real credentials, connection strings, or personal medical data.
- Never store the MongoDB URI in `.env` or settings.json.
- Do not disable TLS certificate verification.
- Automated tests must use synthetic data only.

## Medical monitoring limitations

- NightGuard is a supplementary tool, not a medical device.
- It must not replace CGM receiver alarms, pump alarms, or other approved alert systems.
- Reachable MongoDB does not mean the CGM uploader is working or that the reading is fresh.
- Stale, invalid, and unverified readings (and their deltas/trends) are indicated visually only — there are no audible alarms yet.
- Displayed delta/trend are informational only and may span irregular intervals.
- Network outages, stale data, or software faults can delay or suppress alerts.
- Always maintain independent, clinically approved monitoring and emergency plans.
