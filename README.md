# NightGuard

NightGuard is a lightweight Windows desktop application for monitoring glucose readings stored in a Nightscout MongoDB Atlas database.

It is intended as a **supplementary overnight glucose monitor**. Its primary purpose is to display the latest glucose reading and provide audible alerts for low glucose, stale readings, and connectivity failures.

**NightGuard is not a replacement for approved CGM or medical device alarms.** Always rely on your prescribed medical devices and clinical guidance for safety-critical monitoring.

## Technology stack

- Python 3.13
- CustomTkinter (desktop GUI)
- PyMongo (planned — MongoDB connectivity)
- pytest (automated testing)
- winsound (planned — Windows audio)
- keyring (planned — secure credential storage)
- PyInstaller (planned — executable distribution)

## Current status

Milestone 0 (project initialization) is complete. The application shows a minimal dark placeholder window. Database connectivity, monitoring, and alarms are not implemented yet. See [ROADMAP.md](ROADMAP.md) and [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Requirements

- Windows 10 or later
- Python 3.13

## Installation (Windows PowerShell)

From the repository root:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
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

## Run tests

```powershell
.\.venv\Scripts\Activate.ps1
pytest
```

## Security guidelines

- Never commit real credentials, connection strings, or personal medical data.
- Use `.env.example` as a template only; keep real secrets out of the repository.
- Future production credentials should be stored in Windows Credential Manager via `keyring`.
- Use a dedicated read-only MongoDB account for application access.
- Do not disable TLS certificate verification.
- Automated tests must use synthetic data only.

## Medical monitoring limitations

- NightGuard is a supplementary tool, not a medical device.
- It must not replace CGM receiver alarms, pump alarms, or other approved alert systems.
- Network outages, stale data, or software faults can delay or suppress alerts.
- Always maintain independent, clinically approved monitoring and emergency plans.
