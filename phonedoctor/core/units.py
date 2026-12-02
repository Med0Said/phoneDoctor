"""Unit normalisation for vendor-specific sysfs / dumpsys values.

Vendors disagree on units: the kernel ABI says uV / uA / uAh / deci-degC,
but many drivers report mV / mA / mAh. Helpers return None when a value
cannot be interpreted with confidence; callers must then report UNKNOWN.
"""
from __future__ import annotations


def to_float(v) -> float | None:
    if v is None:
        return None
    try:
        return float(str(v).strip().split()[0])
    except (ValueError, IndexError):
        return None


def voltage_to_v(raw) -> float | None:
    """uV, mV or V -> V. Phone batteries are 2.5-5.5 V (up to ~10 V for dual-cell)."""
    x = to_float(raw)
    if x is None or x <= 0:
        return None
    if x > 100_000:          # microvolts
        v = x / 1_000_000
    elif x > 100:            # millivolts
        v = x / 1000
    else:
        v = x
    return round(v, 3) if 1.0 <= v <= 20.0 else None


def is_micro_scale(voltage_raw) -> bool | None:
    """True if the driver reports micro-units (judged from voltage_now)."""
    x = to_float(voltage_raw)
    if x is None or x <= 0:
        return None
    return x > 100_000


def current_to_ma(raw, micro: bool | None = None) -> float | None:
    """uA or mA -> mA, sign preserved. `micro` comes from is_micro_scale()."""
    x = to_float(raw)
    if x is None:
        return None
    if micro is None:
        # Phones do not draw or accept more than ~15 A, so |x| > 15000 must be uA.
        micro = abs(x) > 15_000
    return round(x / 1000, 1) if micro else round(x, 1)


def charge_to_mah(raw, micro: bool | None = None) -> float | None:
    """uAh or mAh -> mAh. Plausible battery charge is 300..30000 mAh."""
    x = to_float(raw)
    if x is None or x <= 0:
        return None
    if micro is None:
        micro = x > 100_000
    mah = x / 1000 if micro else x
    return round(mah, 1) if 100 <= mah <= 30_000 else None


def temp_to_c(raw, deci: bool | None = None) -> float | None:
    """Battery temperature -> degC.

    `dumpsys battery` always reports tenths of a degree (deci=True). sysfs
    `temp` should too, but some drivers report whole degrees; with deci=None
    values above 70 are taken as tenths (a 70+ C battery would have shut down).
    """
    x = to_float(raw)
    if x is None:
        return None
    if deci is None:
        deci = abs(x) > 70
    c = x / 10 if deci else x
    return round(c, 1) if -40 <= c <= 100 else None


def human_bytes(n: float | None) -> str:
    if n is None:
        return "?"
    n = float(n)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(n) < 1024 or unit == "TB":
            return f"{n:.1f} {unit}" if unit != "B" else f"{int(n)} B"
        n /= 1024
    return f"{n:.1f} TB"


def human_duration(seconds: float | None) -> str:
    if seconds is None:
        return "?"
    s = int(seconds)
    d, s = divmod(s, 86400)
    h, s = divmod(s, 3600)
    m, _ = divmod(s, 60)
    parts = []
    if d:
        parts.append(f"{d}d")
    if h or d:
        parts.append(f"{h}h")
    parts.append(f"{m}m")
    return " ".join(parts)
