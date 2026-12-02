"""dumpsys display, wm size/density, dumpsys power."""
from __future__ import annotations

import re


def parse_display_device(text: str) -> dict:
    """Pick the built-in panel from `dumpsys display` (DisplayDeviceInfo line)."""
    out: dict = {}
    line = None
    for ln in (text or "").splitlines():
        if "DisplayDeviceInfo{" in ln and ("type INTERNAL" in ln or "Built-in" in ln):
            line = ln
            break
    if line is None:
        return out
    m = re.search(r'DisplayDeviceInfo\{"([^"]*)"', line)
    out["name"] = m.group(1) if m else None
    m = re.search(r"\b(\d{3,5}) x (\d{3,5})\b", line)
    if m:
        out["width"], out["height"] = int(m.group(1)), int(m.group(2))
    m = re.search(r"renderFrameRate ([\d.]+)", line)
    if m:
        out["refresh_hz"] = round(float(m.group(1)))
    rates = sorted({round(float(x)) for x in re.findall(r"fps=([\d.]+)", line)})
    if rates:
        out["supported_hz"] = rates
    m = re.search(r"density (\d+), ([\d.]+) x ([\d.]+) dpi", line)
    if m:
        out["density"] = int(m.group(1))
        out["xdpi"], out["ydpi"] = float(m.group(2)), float(m.group(3))
    m = re.search(r"mSupportedHdrTypes=\[([^\]]*)\]", line)
    if m:
        out["hdr_types"] = [t.strip() for t in m.group(1).split(",") if t.strip()]
    m = re.search(r"mMaxLuminance=([\d.]+)", line)
    if m:
        out["max_nits"] = float(m.group(1))
    m = re.search(r"\bstate (ON|OFF|DOZE|DOZE_SUSPEND|ON_SUSPEND|VR|UNKNOWN)\b", line)
    if m:
        out["state"] = m.group(1)
    return out


def parse_wm(text: str) -> dict:
    out = {}
    m = re.search(r"Physical size: (\d+)x(\d+)", text or "")
    if m:
        out["width"], out["height"] = int(m.group(1)), int(m.group(2))
    m = re.search(r"Override size: (\d+)x(\d+)", text or "")
    if m:
        out["override"] = f"{m.group(1)}x{m.group(2)}"
    m = re.search(r"Physical density: (\d+)", text or "")
    if m:
        out["density"] = int(m.group(1))
    return out


def parse_wakefulness(text: str) -> str | None:
    m = re.search(r"mWakefulness=(\w+)", text or "")
    return m.group(1) if m else None
