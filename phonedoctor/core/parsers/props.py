"""getprop, /proc/uptime and `service call` parcel output."""
from __future__ import annotations

import re

_PROP_RE = re.compile(r"^\[([^\]]+)\]: \[(.*?)\]\s*$", re.M | re.S)


def parse_getprop(text: str) -> dict[str, str]:
    if not text:
        return {}
    return {k: v.strip() for k, v in _PROP_RE.findall(text.replace("\r", ""))}


def first_prop(props: dict[str, str], *keys: str) -> str | None:
    for k in keys:
        v = props.get(k, "").strip()
        if v:
            return v
    return None


def parse_uptime(text: str) -> float | None:
    """/proc/uptime -> seconds since boot."""
    try:
        return float(text.split()[0])
    except (IndexError, ValueError, AttributeError):
        return None


def parse_service_call_string(text: str) -> str | None:
    """Decode the UTF-16 string from a `service call` Parcel dump.

    Example line:  0x00000000: 00000000 0000000f 00350033 00380036 '........3.5.6.8.'
    Returns None if the parcel holds an exception or no printable string.
    """
    if not text or "Parcel" not in text:
        return None
    hexwords: list[str] = []
    for line in text.splitlines():
        m = re.search(r"0x[0-9a-f]+:\s+((?:[0-9a-f]{8}\s*)+)", line)
        if m:
            hexwords.extend(m.group(1).split())
    if len(hexwords) < 3:
        return None
    if int(hexwords[0], 16) != 0:   # non-zero status = exception (e.g. SecurityException)
        return None
    chars: list[str] = []
    for w in hexwords[2:]:
        # each 32-bit word holds two UTF-16LE code units, printed big-endian
        lo, hi = int(w[4:], 16), int(w[:4], 16)
        for cu in (lo, hi):
            if cu:
                chars.append(chr(cu))
    s = "".join(chars).strip()
    return s if s and all(c.isprintable() for c in s) else None
