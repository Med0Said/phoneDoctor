"""Hardware tests driven from the PC over ADB (all read-only)."""
from __future__ import annotations

import json
import re
import subprocess
import sys
import threading
import time
from typing import Callable

from ..adb import Adb, Device
from .catalog import FAIL, PASS, SKIP, UNSUPPORTED, HwResult

KEYS = {"KEY_VOLUMEUP": "Volume up", "KEY_VOLUMEDOWN": "Volume down", "KEY_POWER": "Power"}
_KEY_LINE = re.compile(r"EV_KEY\s+(KEY_\w+)\s+DOWN")


def parse_getevent_keys(text: str) -> set[str]:
    return {m.group(1) for m in _KEY_LINE.finditer(text or "")}


def buttons_test(device: Device, seconds: int = 30, on_key: Callable[[str], None] | None = None,
                 cancel: threading.Event | None = None) -> HwResult:
    """Stream `getevent -lq` (read-only) and wait for each button press."""
    args = [device.adb.path, "-s", device.serial, "shell", "getevent -lq"]
    kw = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}
    seen: set[str] = set()
    try:
        proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                                encoding="utf-8", errors="replace", **kw)
    except OSError as e:
        return HwResult("buttons", UNSUPPORTED, "automatic", f"Could not read input events: {e}")
    lines: list[str] = []

    def reader():
        assert proc.stdout is not None
        for line in proc.stdout:
            lines.append(line)

    t = threading.Thread(target=reader, daemon=True)
    t.start()
    deadline = time.monotonic() + seconds
    try:
        while time.monotonic() < deadline and not (cancel and cancel.is_set()):
            new = parse_getevent_keys("".join(lines)) & set(KEYS)
            for k in sorted(new - seen):
                if on_key:
                    on_key(KEYS[k])
            seen |= new
            if seen >= set(KEYS):
                break
            time.sleep(0.2)
    finally:
        proc.kill()
    missing = [KEYS[k] for k in KEYS if k not in seen]
    data = {"detected": [KEYS[k] for k in KEYS if k in seen], "missing": missing}
    if not missing:
        return HwResult("buttons", PASS, "automatic", "Volume up, Volume down and Power all detected.", data)
    if cancel and cancel.is_set():
        return HwResult("buttons", SKIP, "automatic", "Cancelled.", data)
    if not seen:
        return HwResult("buttons", SKIP, "automatic", f"No button press detected in {seconds} s (test not done?).",
                        data)
    return HwResult("buttons", FAIL, "automatic", f"Not detected: {', '.join(missing)}.", data)


def parse_fingerprint_counts(text: str) -> tuple[int, int] | None:
    """(accept, reject) summed over enrolled users from `dumpsys fingerprint` JSON line."""
    acc = rej = 0
    found = False
    for line in (text or "").splitlines():
        line = line.strip()
        if line.startswith("{") and '"prints"' in line:
            try:
                d = json.loads(line)
            except ValueError:
                continue
            for p in d.get("prints", []):
                acc += int(p.get("accept", 0))
                rej += int(p.get("reject", 0))
                found = True
    return (acc, rej) if found else None


def fingerprint_test(device: Device, seconds: int = 60, cancel: threading.Event | None = None,
                     on_status: Callable[[str], None] | None = None) -> HwResult:
    before = parse_fingerprint_counts(device.shell("dumpsys fingerprint", timeout=20).stdout)
    if before is None:
        return HwResult("fingerprint", UNSUPPORTED, "automatic",
                        "This phone does not expose fingerprint statistics; judge the test yourself.")
    deadline = time.monotonic() + seconds
    rejected = False
    while time.monotonic() < deadline and not (cancel and cancel.is_set()):
        time.sleep(2)
        try:
            now = parse_fingerprint_counts(device.shell("dumpsys fingerprint", timeout=20).stdout)
        except Exception:
            continue  # phone may be busy locking/unlocking
        if now is None:
            continue
        if now[0] > before[0]:
            return HwResult("fingerprint", PASS, "automatic", "A fingerprint was recognised.",
                            {"accepted": now[0] - before[0], "rejected": now[1] - before[1]})
        if now[1] > before[1] and not rejected:
            rejected = True
            if on_status:
                on_status("Finger read but not recognised; try again with an enrolled finger.")
    if rejected:
        return HwResult("fingerprint", FAIL, "automatic",
                        "The sensor reads fingers but never recognised one (dirty sensor, damage, or "
                        "a finger that is not enrolled).")
    return HwResult("fingerprint", SKIP, "automatic", f"No fingerprint attempt seen in {seconds} s.")


def charging_port_test(adb: Adb, serial: str, cancel: threading.Event | None = None,
                       on_status: Callable[[str], None] | None = None) -> HwResult:
    """Wait for the phone to disappear (unplugged) and come back (re-plugged), then check power."""
    def present() -> bool:
        try:
            return any(d.serial == serial and d.ready for d in adb.devices())
        except Exception:
            return False

    def wait(target: bool, seconds: int) -> bool:
        end = time.monotonic() + seconds
        while time.monotonic() < end and not (cancel and cancel.is_set()):
            if present() == target:
                return True
            time.sleep(0.5)
        return False

    if on_status:
        on_status("Unplug the cable now…")
    if not wait(False, 45):
        return HwResult("charging_port", SKIP, "automatic", "The phone was not unplugged (test not done).")
    if on_status:
        on_status("Unplugged. Plug the cable back in…")
    t_unplug = time.monotonic()
    if not wait(True, 90):
        return HwResult("charging_port", FAIL, "automatic",
                        "The phone did not reconnect within 90 s after re-plugging. Check the port for dirt or "
                        "damage, and try another cable.")
    reconnect_s = round(time.monotonic() - t_unplug, 1)
    time.sleep(1.5)
    out = Device(adb, serial).shell("dumpsys battery", timeout=20).stdout
    powered = bool(re.search(r"(AC|USB|Wireless) powered: true", out))
    data = {"seconds_until_reconnect": reconnect_s, "powered": powered}
    if powered:
        return HwResult("charging_port", PASS, "automatic", "Disconnect and reconnect detected; the phone "
                        "receives power and data through the port.", data)
    return HwResult("charging_port", FAIL, "automatic", "Data reconnected but the phone reports no power "
                    "source. The port's power pins or the cable may be faulty.", data)
