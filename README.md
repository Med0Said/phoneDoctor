# PhoneDoctor

A desktop tool that scans a USB-connected Android phone (Android 8+, any brand) over ADB and
produces a health report: battery, storage, device state and more. It is **read-only**: it never
changes settings, deletes data or installs anything on the phone.

> Status: **stage 7**. All automatic checks, the liquid-exposure check, interactive hardware
> tests, HTML and PDF reports, scan comparison and Windows packaging work. The charging-speed
> test (stage 5) was postponed and is not built yet.

## Install (development)

Requires Python 3.11+.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m phonedoctor
```

On macOS/Linux use `.venv/bin/python` instead.

### ADB

PhoneDoctor looks for `adb` in this order: `PHONEDOCTOR_ADB` env var, `PATH`, the app data folder
(`%LOCALAPPDATA%\PhoneDoctor\platform-tools` on Windows), a bundled copy, then the usual Android SDK
locations. If none is found it **asks** before downloading Google's official platform-tools from
`dl.google.com` into the app data folder. You can also pick an adb binary via *File > Choose adb…*.

## Usage

1. On the phone, enable *Developer options* and *USB debugging* (the app shows per-brand steps).
2. Connect the cable and accept the *Allow USB debugging?* prompt.
3. Click **Scan phone**. Category cards fill in live.
4. On the results page: overall score, issues sorted by severity (expand for details and advice),
   all checks, and raw command output. **Export HTML** writes a single self-contained file;
   **Save scan** writes JSON that can be reopened later with **Open scan…**.

Reports: **Export HTML** writes one self-contained file (no external requests); **Export PDF**
prints the same page to A4 with Qt WebEngine (ships with PySide6, nothing else to install on
Windows). **Compare…** opens an earlier saved scan of the phone and lists what got worse, better
or changed: battery capacity, free storage, charge cycles and every check whose status moved. The
comparison can be exported as HTML.

Headless scan (handy for testing):

```powershell
.\.venv\Scripts\python.exe -m phonedoctor --scan-to scan.json --html report.html --debug
```

Options: `--full`, `--no-security`, `--root-extras` (rooted phones; accept the root prompt),
`--pdf FILE`. Reports from a saved scan without a phone:
`python -m phonedoctor --report-from scan.json --html r.html --pdf r.pdf`.
`--debug` writes verbose logs and saves every raw command output to
`%LOCALAPPDATA%\PhoneDoctor\debug\<timestamp>\`. Logs are in `%LOCALAPPDATA%\PhoneDoctor\logs\`.

## Checks in this stage

| Category | Check | Notes |
|---|---|---|
| Device | identity, Android version, uptime | model, market name, chipset, build, vendor UI (ColorOS, One UI, MIUI…) |
| Device | IMEI | only Android 8–9; Android 10+ blocks it (reported as Skipped) |
| Device | root, bootloader | su binary / root-manager apps / verified-boot props |
| Battery | level, health flag, temperature, voltage, charging state | `dumpsys battery` + whitelisted `/sys/class/power_supply` nodes |
| Battery | capacity (wear) | vendor state-of-health, or `charge_full`/`charge_full_design`, or OPPO `battery_fcc`, or batterystats learned capacity; <80 % Warning, <70 % Critical |
| Battery | charge cycles | `cycle_count`, `battery_cc` (OPPO), `battery_cycle` (Samsung) |
| Storage | internal space, partitions, largest apps, SD card | `df`, `dumpsys diskstats`, `sm list-volumes` |
| Storage | basic health | read-only `/data` mount, write latency (flash wear needs root, later stage) |
| Memory & CPU | RAM, swap, low-memory kills | `/proc/meminfo`, logcat |
| Memory & CPU | CPU clusters, capped cores, load | cpufreq sysfs, `/proc/loadavg` |
| Memory & CPU | thermal state | `dumpsys thermalservice` status + active cooling, thermal zones (≥75 °C Warning, ≥90 °C Critical) |
| Display | panel | resolution, size, refresh rates, HDR, luminance, state, brightness |
| Display | errors in logs | panel / DSI / ESD / HWC failures in the recent log |
| Sensors | list, declared-but-missing | `pm list features` vs `dumpsys sensorservice` (missing = Critical) |
| Sensors | per sensor | recent readings: working, frozen (Warning), no recent data (Unknown), software-emulated |
| Connectivity | Wi-Fi, Bluetooth, mobile/SIM, NFC, GPS, USB | GPS uses Android's GNSS statistics (fixes, satellite CN0) |
| Camera & Audio | cameras, audio devices | facing, MP, flash, API level; speaker/earpiece/mic registered; re-read when the vendor HAL is restarting |
| Camera & Audio | errors in logs | strong failure patterns only (HAL died, camera error state, amplifier faults) |

| Software health | app crashes, ANRs | `dumpsys dropbox` history + recent log; same app 3+ times = Warning |
| Software health | system crashes | system_server restarts, watchdog, tombstones, kernel crash logs |
| Software health | restarts | `persist.sys.boot.reason.history`: panic / watchdog / thermal = unexpected |
| Software health | SELinux denials, kernel log | info only; kernel log needs root |
| Apps | inventory, battery use, sources, permissions | per-UID power use since last charge (background ≥3 % of capacity = Warning); apps from outside stores with SMS/mic/contacts = Warning |
| Security | patch age, Android support | patch >12 months Warning, >24 Critical; approximate Google support dates |
| Security | SELinux, encryption, Play Protect | `getenforce`, `ro.crypto.*`, verifier settings |
| Security | developer options | flagged but **not scored** (USB debugging must be on to scan) |
| Security | unknown sources, risky apps | apps allowed to install apps; `core/data/known_risky.json`; accessibility / notification / device-admin access held by apps from outside stores |
| Security | root, bootloader | reported by the device check under Security |
| Root extras | flash wear, kernel errors, partition integrity | only if root is detected **and** the option is ticked; `su -c` read-only; eMMC/UFS JEDEC life estimates, dmesg, dm-verity |

`core/data/known_risky.json` is deliberately short: add package names only from verified indicator
sources. The risky-apps check is not a malware scanner.

### Liquid exposure (`core/liquid.py`, `core/checks/liquid.py`)

Software cannot confirm or rule out water damage, so the result is a **risk level** (NONE FOUND /
POSSIBLE / LIKELY) with its evidence list, and the report always states this limitation. The phrase
"no water damage" is never produced.

| Evidence | Strength | Source |
|---|---|---|
| USB port reports contaminant/moisture now (`dumpsys usb`, Pixel/Samsung-style ports) | strong | automatic |
| Moisture / liquid / "USB port disabled" events in logcat or dropbox; charging stopped for moisture | strong | automatic |
| USB compliance warnings, ≥3 rapid disconnect/reconnect cycles, USB over-current/CC faults | moderate | automatic |
| Speaker/earpiece/mic not detected | moderate | earlier result |
| Frozen proximity/light/barometer/humidity, missing sensor, touch-controller resets (≥3), display or audio log errors, unexpected restarts, hot battery, voltage sag, plugged-but-discharging | weak | earlier results / log |
| Indicator sticker red/pink, visible corrosion | strong | user-reported |
| Fog under lens/screen, known liquid contact | moderate | user-reported |
| Muffled speaker | weak | user-reported |

Weights: strong 5, moderate 2, weak 1 (all weak items together capped at 3). Total ≥2 or any strong
item → POSSIBLE; at least one strong item **and** total ≥6 → LIKELY. Weak signals alone can never
reach LIKELY. After a scan, **Liquid checklist…** on the results page guides you to the indicator
sticker (per-brand text) and asks four questions; answers are marked *user-reported* and the score
is recomputed without re-scanning.

### Interactive hardware tests (`core/hwtest/`, `helper_web/index.html`)

After a scan, **Hardware tests…** on the results page (or tick *Hardware tests* before scanning)
opens a guided list. The app asks before it touches the phone, then:

1. starts a small web server on **127.0.0.1 only**, with a random token in every URL;
2. runs `adb reverse tcp:P tcp:P` so the phone reaches it as `http://localhost:P` (a secure origin,
   so the browser allows camera, microphone, vibration and torch);
3. opens the page in an installed Chromium browser (Chrome, Brave, Edge, Samsung Internet…), or
   Android's chooser if none is found. **Nothing is installed**;
4. removes the `adb reverse` rule when the dialog closes.

| Test | Runs on | How it is judged |
|---|---|---|
| Touchscreen grid (8 columns), multi-touch | phone page | automatic when every square / ≥2 fingers respond, otherwise you decide; a few dead squares (<5 %) = Warning |
| Display colours (red, green, blue, white, black, grey) | phone page | you |
| Loudspeaker (rising tone + left/right) | phone page | you |
| Microphone (record 4 s, level meter, playback) | phone page | you (peak level recorded) |
| Vibration, flashlight (torch constraint), rear/front camera preview | phone page | you; "not testable here" when the browser cannot control it |
| Earpiece | by hand (call voicemail) | you; browsers cannot route to the earpiece |
| Physical buttons | PC: `getevent -lq` (read-only) | automatic: Volume up, Volume down, Power |
| Fingerprint | PC: `dumpsys fingerprint` accept/reject counters | automatic: unlock succeeds → pass; only rejections → fail |
| Charging port | PC: watches the phone disconnect and reconnect, then checks it is powered | automatic; always last because it interrupts the page |

Results go into the *Hardware tests* category of the current scan (and the saved JSON/report),
marked as judged automatically or by you. Failures count as Critical hardware issues.

### Privacy

Reports are meant to be shared with repair shops, so personal identifiers are stripped from all
stored raw output of the connectivity and location commands: MAC and IP addresses, Wi-Fi names,
coordinates, cell-tower IDs and IMEI/IMSI-length numbers. The full system log is never stored; only
the redacted lines that matched an error pattern are kept. (`--debug` captures are local and are
**not** redacted.)

### Log-based checks

The system log only keeps recent history (on a busy phone that can be just minutes). Every
log-based result states the time window it covered; "none found" means none in that window.

### Statuses and score

`OK`, `WARNING`, `CRITICAL`, `UNKNOWN` (data could not be read: **never** counted as a pass) and
`SKIPPED`. Category score = weighted average of OK (100) / WARNING (55) / CRITICAL (10) results;
UNKNOWN, SKIPPED and informational results are excluded. Any CRITICAL caps the overall score at 59.
The report shows *data coverage* so a high score from few readable checks is visible.

Note: `dumpsys diskstats` makes Android write and delete a 512-byte temp file in `/data/system`
to measure latency. That is the system's own self-test; no user data or settings are touched.

## Project layout

```
phonedoctor/
  core/adb.py            adb discovery/download, device list, timeouts, disconnect detection
  core/models.py         CheckResult / Metric / ScanResult (+ JSON)
  core/units.py          uV/mV, uA/mA, uAh/mAh, deci-degC normalisation (sign preserved)
  core/parsers/          pure text parsers (unit-tested)
  core/checks/           one module per check + registry in __init__.py
  core/scoring.py        category and overall scores
  core/runner.py         run_scan() + ScanWorker (QThread signals)
  gui/                   PySide6 main window, connect guide, cards, results view
  report/                Jinja2 template + HTML writer + inline SVG
tests/                   pytest; samples/<vendor>/ hold command outputs
```

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

No phone is needed. `tests/samples/` has outputs for Pixel, Samsung, Xiaomi and OPPO, including
an overridden battery (`UPDATES STOPPED`), a sign-inverted `current_now` (OPPO), a full and slow
storage, an unlocked/rooted device, and `adb devices` in every state.
**These samples are hand-built from the documented output formats, not captured from real phones.**
To add real ones, run a scan with `--debug` and copy the files from the debug folder into a new
`tests/samples/<vendor>/` folder using the same file names.

## Adding a new check

1. Create `phonedoctor/core/checks/my_check.py`:

```python
from ..models import Kind, Metric, Status
from .base import Check

class MyCheck(Check):
    id = "mything"          # result ids become "mything.<sub>"
    category = "memory"     # a key of core/categories.py
    title = "My thing"

    def run(self, ctx):
        text = ctx.shell_text("cat /proc/meminfo")       # recorded as raw data automatically
        if not text:
            return [self.unknown("total", "RAM", "meminfo not readable")]
        ...
        return [self.result("total", "RAM", Status.OK, value="8 GB",
                            metrics=[Metric("Total", 8, "GB")])]
```

2. Put the parsing in `core/parsers/` as a pure function and test it with sample text.
3. Register the class in `ALL_CHECKS` in `core/checks/__init__.py`; optionally add weights in
   `core/scoring.py`.

Rules: read-only commands only; return `UNKNOWN` with an explanation when a value is missing or
implausible; never raise for vendor differences (the runner turns crashes into `UNKNOWN`, but
don't rely on it); mark root-only checks with `requires_root = True`.

## Packaging (Windows)

```powershell
.\build.ps1                         # dist\PhoneDoctor\PhoneDoctor.exe (folder build)
.\build.ps1 -BundleAdb              # also bundle Google's adb (downloaded from dl.google.com)
.\build.ps1 -BundleAdb -Installer   # also dist\PhoneDoctor-Setup-<version>.exe (~150 MB)
```

The installer needs [Inno Setup 6](https://jrsoftware.org/isinfo.php) on the build PC
(`winget install JRSoftware.InnoSetup`). It produces a standard setup wizard
(`installer/phonedoctor.iss`):

- installs to Program Files, or "for me only" without admin rights (the wizard asks);
- Start-menu shortcut, optional desktop shortcut, entry in *Apps & features* with uninstaller;
- stops the bundled adb server before upgrading or uninstalling so no files stay locked;
- silent install for IT use: `PhoneDoctor-Setup-0.1.0.exe /VERYSILENT /CURRENTUSER`.

adb priority: an adb already on the PC (PATH, Android SDK) is used first; the bundled copy is only
a fallback. Two different adb versions would otherwise keep killing each other's server and disturb
Android Studio. Scans, reports and logs stay in the user's data folder and are not removed on uninstall.

The icon is drawn by `tools/make_icon.py` (writes `assets/phonedoctor.ico`). `phonedoctor.spec` also
builds on macOS (`.app`) and Linux with `pyinstaller phonedoctor.spec`; build on each target OS.

## Design

The interface is deliberately quiet: warm paper background, a near-black header band, one deep
teal accent, muted status colours (forest green / amber-brown / brick red) that survive printing,
and tabular monospace numbers. Colours live in `gui/style.py` and at the top of
`report/templates/report.html.j2`; keep the two in sync.

## Disclaimer

The report is an indication based on what the phone's software reports. It is not a certified
hardware test, and liquid damage can never be confirmed or ruled out by software.
