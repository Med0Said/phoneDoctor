"""dumpsys battery, /sys/class/power_supply and batterystats capacity lines."""
from __future__ import annotations

import re

BATTERY_STATUS = {1: "Unknown", 2: "Charging", 3: "Discharging", 4: "Not charging", 5: "Full"}
BATTERY_HEALTH = {
    1: "Unknown", 2: "Good", 3: "Overheat", 4: "Dead",
    5: "Over voltage", 6: "Unspecified failure", 7: "Cold",
}


def parse_dumpsys_battery(text: str) -> dict:
    """Return a dict of lower-cased keys -> raw string values, plus derived fields.

    Derived keys: status_text, health_text, plugged (list of sources),
    updates_stopped (True if someone ran `dumpsys battery set`: values may be fake).
    """
    out: dict = {}
    if not text:
        return out
    text = text.replace("\r", "")
    out["updates_stopped"] = "UPDATES STOPPED" in text
    for line in text.splitlines():
        m = re.match(r"^\s+([A-Za-z][A-Za-z0-9 _\-]*?):\s*(.*?)\s*$", line)
        if m:
            key = m.group(1).strip().lower()
            out.setdefault(key, m.group(2))
    plugged = []
    for src, key in (("AC", "ac powered"), ("USB", "usb powered"),
                     ("Wireless", "wireless powered"), ("Dock", "dock powered")):
        if out.get(key, "").lower() == "true":
            plugged.append(src)
    out["plugged"] = plugged
    for key, table, name in (("status", BATTERY_STATUS, "status_text"),
                             ("health", BATTERY_HEALTH, "health_text")):
        try:
            out[name] = table.get(int(out[key]), f"Code {out[key]}")
        except (KeyError, ValueError):
            pass
    return out


def parse_power_supply_dump(text: str) -> dict[str, dict[str, str]]:
    """Parse lines `supply/node=value` produced by our sysfs read loop.

    Empty values (unreadable because of SELinux) are dropped.
    """
    out: dict[str, dict[str, str]] = {}
    for line in (text or "").replace("\r", "").splitlines():
        m = re.match(r"^([\w.\-]+)/(\w+)=(.*)$", line)
        if not m:
            continue
        supply, node, val = m.groups()
        val = val.strip()
        if val:
            out.setdefault(supply, {})[node] = val
    return out


def parse_uevent(text: str) -> dict[str, str]:
    """POWER_SUPPLY_FOO=bar lines from a uevent file -> {'foo': 'bar'}."""
    out = {}
    for line in (text or "").splitlines():
        m = re.match(r"^POWER_SUPPLY_(\w+)=(.*)$", line.strip())
        if m and m.group(2).strip():
            out[m.group(1).lower()] = m.group(2).strip()
    return out


def parse_batterystats_capacity(text: str) -> dict[str, float]:
    """Pick capacity figures (mAh) and charge cycles from `dumpsys batterystats`.

    Keys: estimated (design value from power_profile), last_learned,
    min_learned, max_learned, cycles (if printed by the vendor).
    """
    out: dict[str, float] = {}
    pats = {
        "estimated": r"Estimated battery capacity:\s*([\d.]+)\s*mAh",
        "last_learned": r"Last learned battery capacity:\s*([\d.]+)\s*mAh",
        "min_learned": r"Min learned battery capacity:\s*([\d.]+)\s*mAh",
        "max_learned": r"Max learned battery capacity:\s*([\d.]+)\s*mAh",
        "cycles": r"(?:charge|battery)[ _]?cycles?(?: count)?\s*[:=]\s*(\d+)",
    }
    for key, pat in pats.items():
        m = re.search(pat, text or "", re.I)
        if m:
            try:
                out[key] = float(m.group(1))
            except ValueError:
                pass
    return out
