"""ADB wrapper: locating/downloading adb, device detection, safe command execution.

Everything here is read-only towards the phone. The only shell commands
issued come from the checks, which only read state (getprop, dumpsys, cat...).
"""
from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .paths import app_data_dir, bundled_dir

log = logging.getLogger(__name__)

ADB_EXE = "adb.exe" if sys.platform == "win32" else "adb"
PLATFORM_TOOLS_URL = {
    "win32": "https://dl.google.com/android/repository/platform-tools-latest-windows.zip",
    "darwin": "https://dl.google.com/android/repository/platform-tools-latest-darwin.zip",
    "linux": "https://dl.google.com/android/repository/platform-tools-latest-linux.zip",
}

DEFAULT_TIMEOUT = 20.0

# ---------------------------------------------------------------- errors


class AdbError(Exception):
    """Base class for ADB problems."""


class AdbNotFound(AdbError):
    pass


class DeviceDisconnected(AdbError):
    """Device vanished (unplugged, rebooted, adb server died)."""


class DeviceUnauthorized(AdbError):
    pass


# ---------------------------------------------------------------- locating adb


def _candidate_paths() -> list[Path]:
    """adb already on the PC first, our own copies last.

    Two different adb versions fight over the one background server (each kills the
    other's), which would disrupt Android Studio and other tools, so a bundled or
    downloaded adb is only used when the PC has none.
    """
    cands: list[Path] = []
    env = os.environ.get("PHONEDOCTOR_ADB")
    if env:
        cands.append(Path(env))
    which = shutil.which("adb")
    if which:
        cands.append(Path(which))
    for var in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
        if os.environ.get(var):
            cands.append(Path(os.environ[var]) / "platform-tools" / ADB_EXE)
    if sys.platform == "win32" and os.environ.get("LOCALAPPDATA"):
        cands.append(Path(os.environ["LOCALAPPDATA"]) / "Android" / "Sdk" / "platform-tools" / ADB_EXE)
    elif sys.platform == "darwin":
        cands.append(Path.home() / "Library" / "Android" / "sdk" / "platform-tools" / ADB_EXE)
    else:
        cands.append(Path.home() / "Android" / "Sdk" / "platform-tools" / ADB_EXE)
    cands.append(app_data_dir() / "platform-tools" / ADB_EXE)
    cands.append(bundled_dir() / "platform-tools" / ADB_EXE)
    return cands


def find_adb() -> Path | None:
    for p in _candidate_paths():
        if p.is_file():
            log.info("Using adb at %s", p)
            return p
    return None


def download_platform_tools(
    progress: Callable[[int, int], None] | None = None,
    dest: Path | None = None,
) -> Path:
    """Download Google's official platform-tools zip and extract it.

    Only call this after the user agreed. Returns the path to adb.
    """
    plat = "linux" if sys.platform.startswith("linux") else sys.platform
    url = PLATFORM_TOOLS_URL.get(plat)
    if not url:
        raise AdbError(f"No platform-tools download for platform {sys.platform}")
    dest = dest or app_data_dir()
    dest.mkdir(parents=True, exist_ok=True)
    zip_path = dest / "platform-tools.zip"
    log.info("Downloading %s", url)
    req = urllib.request.Request(url, headers={"User-Agent": "PhoneDoctor"})
    with urllib.request.urlopen(req, timeout=60) as resp, open(zip_path, "wb") as out:
        total = int(resp.headers.get("Content-Length") or 0)
        done = 0
        while chunk := resp.read(256 * 1024):
            out.write(chunk)
            done += len(chunk)
            if progress:
                progress(done, total)
    extract_platform_tools(zip_path, dest)
    zip_path.unlink(missing_ok=True)
    adb = dest / "platform-tools" / ADB_EXE
    if not adb.is_file():
        raise AdbError("Download finished but adb was not found in the archive")
    return adb


def extract_platform_tools(zip_path: Path, dest: Path) -> None:
    dest_resolved = dest.resolve()
    with zipfile.ZipFile(zip_path) as zf:
        for member in zf.infolist():
            target = (dest / member.filename).resolve()
            if not str(target).startswith(str(dest_resolved)):
                raise AdbError(f"Unsafe path in archive: {member.filename}")
        zf.extractall(dest)
    if sys.platform != "win32":
        for name in ("adb", "fastboot"):
            p = dest / "platform-tools" / name
            if p.exists():
                p.chmod(0o755)


# ---------------------------------------------------------------- devices


@dataclass
class DeviceEntry:
    serial: str
    state: str                     # device / unauthorized / offline / no permissions / recovery ...
    props: dict[str, str] = field(default_factory=dict)

    @property
    def model(self) -> str:
        return self.props.get("model", "").replace("_", " ")

    @property
    def ready(self) -> bool:
        return self.state == "device"

    def describe(self) -> str:
        name = self.model or self.serial
        return {
            "device": f"{name} - connected",
            "unauthorized": f"{self.serial} - waiting for you to allow USB debugging on the phone",
            "offline": f"{self.serial} - offline (reconnect the cable)",
            "no permissions": f"{self.serial} - no USB permission on this computer (udev rules)",
            "recovery": f"{name} - in recovery mode",
            "sideload": f"{name} - in sideload mode",
        }.get(self.state, f"{name} - {self.state}")


def parse_devices(text: str) -> list[DeviceEntry]:
    """Parse `adb devices -l` output."""
    out: list[DeviceEntry] = []
    for line in text.replace("\r", "").splitlines():
        line = line.strip()
        if not line or line.startswith("List of devices") or line.startswith("*"):
            continue
        # "no permissions" contains a space and is followed by explanatory text
        m = re.match(r"^(\S+)\s+(no permissions|device|unauthorized|offline|recovery|sideload|bootloader|host|authorizing|connecting)\b(.*)$", line)
        if not m:
            continue
        serial, state, rest = m.groups()
        props = dict(re.findall(r"(\w+):(\S+)", rest))
        out.append(DeviceEntry(serial=serial, state=state, props=props))
    return out


@dataclass
class CommandResult:
    args: list[str]
    stdout: str
    stderr: str
    returncode: int
    duration: float
    timed_out: bool = False

    @property
    def ok(self) -> bool:
        return self.returncode == 0 and not self.timed_out


_DISCONNECT_PATTERNS = re.compile(
    r"device '.*' not found|no devices/emulators found|device offline|"
    r"device still authorizing|error: closed|cannot connect to daemon",
    re.I,
)
_UNAUTHORIZED = re.compile(r"device unauthorized", re.I)


def _normalize(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "")


class Adb:
    """Thin, timeout-safe wrapper around the adb client binary."""

    def __init__(self, adb_path: Path | str, default_timeout: float = DEFAULT_TIMEOUT):
        self.path = str(adb_path)
        self.default_timeout = default_timeout

    def run(self, args: list[str], timeout: float | None = None) -> CommandResult:
        full = [self.path, *args]
        t0 = time.monotonic()
        kwargs: dict = {}
        if sys.platform == "win32":
            kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW  # type: ignore[attr-defined]
        try:
            proc = subprocess.run(
                full,
                capture_output=True,
                timeout=timeout or self.default_timeout,
                stdin=subprocess.DEVNULL,
                **kwargs,
            )
        except subprocess.TimeoutExpired as e:
            return CommandResult(
                full,
                _normalize((e.stdout or b"").decode("utf-8", "replace")),
                "timeout",
                -1,
                time.monotonic() - t0,
                timed_out=True,
            )
        except FileNotFoundError as e:
            raise AdbNotFound(str(e)) from e
        return CommandResult(
            full,
            _normalize(proc.stdout.decode("utf-8", "replace")),
            _normalize(proc.stderr.decode("utf-8", "replace")),
            proc.returncode,
            time.monotonic() - t0,
        )

    def version(self) -> str:
        r = self.run(["version"], timeout=10)
        first = r.stdout.splitlines()[0] if r.stdout else ""
        return first

    def start_server(self) -> bool:
        r = self.run(["start-server"], timeout=30)
        return r.ok

    def devices(self) -> list[DeviceEntry]:
        r = self.run(["devices", "-l"], timeout=10)
        if r.timed_out:
            raise AdbError("adb did not answer (adb server stuck?)")
        return parse_devices(r.stdout)

    def device(self, serial: str) -> Device:
        return Device(self, serial)


class Device:
    """A single connected phone. All methods are read-only."""

    def __init__(self, adb: Adb, serial: str):
        self.adb = adb
        self.serial = serial
        # Optional sink receiving (command, CommandResult) for debug capture.
        self.raw_sink: Callable[[str, CommandResult], None] | None = None

    def _check_connection_error(self, r: CommandResult) -> None:
        if r.ok:
            return
        err = r.stderr + ("" if r.stdout.strip() else "")
        if _UNAUTHORIZED.search(err):
            raise DeviceUnauthorized(err.strip())
        if _DISCONNECT_PATTERNS.search(err):
            raise DeviceDisconnected(err.strip())

    def shell(self, cmd: str, timeout: float | None = None) -> CommandResult:
        r = self.adb.run(["-s", self.serial, "shell", cmd], timeout=timeout)
        log.debug("shell[%s] %r -> rc=%s %.2fs", self.serial, cmd, r.returncode, r.duration)
        if self.raw_sink:
            try:
                self.raw_sink(cmd, r)
            except Exception:  # debug capture must never break a scan
                log.exception("raw sink failed")
        self._check_connection_error(r)
        if r.timed_out:
            # A timeout may also mean the phone was unplugged: confirm.
            if not self.is_connected():
                raise DeviceDisconnected("device stopped responding")
        return r

    def is_connected(self) -> bool:
        r = self.adb.run(["-s", self.serial, "get-state"], timeout=5)
        return r.ok and r.stdout.strip() == "device"

    def read_file(self, path: str, timeout: float | None = None) -> str | None:
        """Return file content, or None if missing / not readable."""
        r = self.shell(f"cat {path} 2>/dev/null", timeout=timeout)
        if r.returncode != 0 or not r.stdout.strip():
            return None
        return r.stdout
