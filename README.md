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

Milestone 4 adds **alarm sound selection**, custom WAV import, optional **random sound per episode**, and manual sound testing (**Test sound** / **Test Alarm**).

**Snooze is not implemented until M5.** Audible connectivity and stale-data alarms are not implemented until M6. Manual sound testing verifies only the tested playback conditions — successful software playback does **not** guarantee that you will wake up. System volume, headphones, and audio routing still matter. NightGuard remains a supplementary monitor and is **not ready to replace** existing overnight monitoring.

See [ROADMAP.md](ROADMAP.md) and [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Requirements

- Windows 10 or later
- Python 3.13
- A dedicated **read-only** MongoDB Atlas user for Nightscout
- MongoDB Atlas **IP Access List** entry for the PC running NightGuard
- Working speakers / audio output for alarm verification

## Installation (Windows PowerShell)

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements-dev.txt
```

Regenerate built-in alarm sounds (optional; assets are committed):

```powershell
python scripts\generate_alarm_sound.py
```

## Launch

```powershell
.\.venv\Scripts\Activate.ps1
python main.py
```

Simulation mode (no MongoDB / no keyring):

```powershell
python main.py --simulate
```

## Built-in alarm sounds

| Id | Display name | Pattern |
|----|--------------|---------|
| `emergency` | Emergency Siren | Alternating oscillating tones (default) |
| `fire` | Fire Alarm | Short warning impulses with brief gaps |
| `industrial` | Industrial Alarm | Slower two-tone alternating signal |
| `pulsating` | Pulsating Alarm | Amplitude/frequency pulsating warning |

Assets live under `assets/sounds/` and are generated with the stdlib-only script above.

## Sound preferences

Open **Alarm settings** to configure:

- Low glucose threshold (mg/dL)
- Built-in sound selection
- Optional custom WAV (copied to `%LOCALAPPDATA%\NightGuard\sounds\custom_alarm.wav`)
- Optional **random built-in sound for each new alarm episode**
- **Test sound** / **Stop test** (preview, max 5 seconds)

From the main window, **Test Alarm** / **Stop test** preview the currently **saved** configuration (also max 5 seconds).

Preferences persist in `%LOCALAPPDATA%\NightGuard\settings.json` (`alarm_sound_id`, `custom_sound_enabled`, `random_alarm_sound`). Missing values default to the emergency sound for M3 upgrades.

### Random selection

- Chooses one built-in sound when a **new** low-glucose episode starts
- Avoids repeating the immediately previous episode’s sound when possible
- Keeps that sound for the whole active episode (no mid-alarm rotation)
- Manual previews do **not** change episode history

### Preview vs real alarm

- Real alarms always take priority over previews
- Preview cannot interrupt an active real alarm
- A real alarm interrupts an active preview
- Preview timeouts / Stop test never stop a real alarm
- Saving new preferences does not interrupt an active real alarm; they apply to the **next** episode

### Fallback

If the selected/custom sound cannot be played, NightGuard attempts the built-in Emergency Siren and shows a visible warning. If fallback also fails, it shows **AUDIO PLAYBACK ERROR** without clearing the glucose alarm state.

## Low glucose alarm (M3+)

- Activates when glucose is **strictly below** the configured threshold
- Loops continuously until a fresh, valid, verified recovery reading clears it
- Connectivity / stale / invalid / missing data do not silently clear an active alarm

## Run tests

```powershell
.\.venv\Scripts\Activate.ps1
pytest
```

## Security guidelines

- Never commit real credentials, connection strings, or personal medical data.
- Never store the MongoDB URI in `.env` or settings.json.
- Custom sounds stay under LOCALAPPDATA (not the Git repo).
- Do not disable TLS certificate verification.

## Medical monitoring limitations

- NightGuard is a supplementary tool, not a medical device.
- Manual sound tests do not prove overnight audibility or that a caregiver will wake.
- Until M6, connectivity/stale failures without an active low alarm may be silent.
- Always maintain independent, clinically approved monitoring and emergency plans.
