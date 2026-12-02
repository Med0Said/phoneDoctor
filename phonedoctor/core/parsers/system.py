"""/proc/meminfo, loadavg, cpufreq and thermal data."""
from __future__ import annotations

import re


def parse_meminfo(text: str) -> dict[str, int]:
    """-> {'MemTotal': kB, ...}"""
    out = {}
    for line in (text or "").splitlines():
        m = re.match(r"^(\w[\w()]*):\s+(\d+)\s*kB", line.strip())
        if m:
            out[m.group(1)] = int(m.group(2))
    return out


def parse_loadavg(text: str) -> tuple[float, float, float] | None:
    try:
        a, b, c = (float(x) for x in text.split()[:3])
        return a, b, c
    except (ValueError, AttributeError):
        return None


def parse_cpu_loop(text: str) -> list[dict]:
    """Lines '<path>/cpuN online min max cur scaling_max' (empty fields allowed)."""
    cpus = []
    for line in (text or "").splitlines():
        m = re.match(r"^\S*/cpu(\d+)\s*(.*)$", line.strip())
        if not m:
            continue
        vals = m.group(2).split()
        nums = [int(v) if v.isdigit() else None for v in vals]
        nums += [None] * (5 - len(nums))
        online, fmin, fmax, cur, smax = nums[:5]
        cpus.append({"cpu": int(m.group(1)), "online": online, "min_khz": fmin, "max_khz": fmax,
                     "cur_khz": cur, "scaling_max_khz": smax})
    return sorted(cpus, key=lambda c: c["cpu"])


def thermal_to_c(raw: int | float | str | None) -> float | None:
    """Thermal zones report milli-degC (most), deci-degC or degC."""
    try:
        x = float(raw)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    if abs(x) >= 1000:
        x /= 1000
    elif abs(x) >= 200:
        x /= 10
    return round(x, 1) if -30 <= x <= 150 else None


def parse_thermal_loop(text: str) -> list[tuple[str, float]]:
    """Lines '<path>/thermal_zoneN <type> <temp>' -> [(type, degC)] (unreadable dropped)."""
    out = []
    for line in (text or "").splitlines():
        parts = line.split()
        if len(parts) >= 3 and "thermal_zone" in parts[0]:
            c = thermal_to_c(parts[2])
            if c is not None:
                out.append((parts[1], c))
    return out


THERMAL_STATUS = {0: "None", 1: "Light", 2: "Moderate", 3: "Severe", 4: "Critical",
                  5: "Emergency", 6: "Shutdown"}


def parse_thermalservice(text: str) -> dict:
    """Thermal status (0-6) and cooling devices currently active (mValue > 0)."""
    out: dict = {"status": None, "cooling_active": [], "temperatures": []}
    m = re.search(r"Thermal Status:\s*(\d+)", text or "")
    if m:
        out["status"] = int(m.group(1))
    for cm in re.finditer(r"CoolingDevice\{mValue=(\d+), mType=\d+, mName=([^}]+)\}", text or ""):
        if int(cm.group(1)) > 0:
            out["cooling_active"].append((cm.group(2), int(cm.group(1))))
    for tm in re.finditer(r"Temperature\{mValue=(-?[\d.]+), mType=(\d+), mName=([^,]+), mStatus=(\d+)", text or ""):
        out["temperatures"].append((tm.group(3), float(tm.group(1)), int(tm.group(4))))
    return out

