"""dumpsys media.camera (filtered) and media.audio_policy device lists."""
from __future__ import annotations

import re

HW_LEVEL = {0: "LIMITED", 1: "FULL", 2: "LEGACY", 3: "LEVEL_3", 4: "EXTERNAL"}

CAMERA_GREP = ("dumpsys media.camera | grep -E -A1 "
               "'Number of camera devices|^== Camera device [0-9]+|android\\.lens\\.facing \\(|"
               "android\\.sensor\\.info\\.pixelArraySize \\(|android\\.info\\.supportedHardwareLevel \\(|"
               "android\\.flash\\.info\\.available \\(|Camera error traces'")


def parse_camera(text: str) -> dict:
    out: dict = {"count": None, "cameras": {}, "error_traces": None}
    m = re.search(r"Number of camera devices: (\d+)", text or "")
    if m:
        out["count"] = int(m.group(1))
    m = re.search(r"Camera error traces \((\d+)\)", text or "")
    if m:
        out["error_traces"] = int(m.group(1))
    # Device ids in order of their "== Camera device N" headers. The static
    # characteristics follow later as consecutive blocks without a header, in
    # the same order, so a block ends when a key repeats.
    ids = re.findall(r"^== Camera device (\d+)", text or "", re.M)
    blocks: list[dict] = []
    cur: dict | None = None
    lines = (text or "").splitlines()
    for i, ln in enumerate(lines):
        key = None
        for k, needle in (("facing", "android.lens.facing ("), ("pixels", "pixelArraySize ("),
                          ("level", "supportedHardwareLevel ("), ("flash", "flash.info.available (")):
            if needle in ln:
                key = k
                break
        if key is None:
            continue
        if cur is None or key in cur:
            cur = {}
            blocks.append(cur)
        val = (lines[i + 1] if i + 1 < len(lines) else "").strip().strip("[] ").split()
        if not val:
            continue
        if key == "facing":
            cur["facing"] = val[0]
        elif key == "pixels" and len(val) >= 2 and val[0].isdigit():
            w, h = int(val[0]), int(val[1])
            cur["pixels"] = f"{w}x{h}"
            cur["mp"] = round(w * h / 1e6, 1)
        elif key == "level" and val[0].isdigit():
            cur["level"] = HW_LEVEL.get(int(val[0]), val[0])
        elif key == "flash":
            cur["flash"] = val[0].upper() == "TRUE"
    for n, block in enumerate(blocks):
        out["cameras"][ids[n] if n < len(ids) else str(n)] = block
    for cid in ids:
        out["cameras"].setdefault(cid, {})
    return out


# No -m: Android's toybox grep stops printing trailing context once -m is reached.
AUDIO_POLICY_CMD = ("dumpsys media.audio_policy | grep -E -A40 "
                    "'Available (output|input) devices' | head -120")


def parse_audio_devices(text: str) -> dict[str, list[tuple[str, str]]]:
    """-> {'output': [(label, AUDIO_DEVICE_OUT_X)], 'input': [...]}"""
    out: dict[str, list] = {"output": [], "input": []}
    section = None
    for ln in (text or "").splitlines():
        h = re.match(r"^\s*Available (output|input) devices", ln)
        if h:
            section = h.group(1)
            continue
        if section is None:
            continue
        m = re.match(r'^\s+\d+\. Port ID: \d+; "([^"]*)"; \{(AUDIO_DEVICE_(?:OUT|IN)_\w+)', ln)
        if m:
            item = (m.group(1), m.group(2))
            if item not in out[section]:
                out[section].append(item)
        elif re.match(r"^\s{0,1}\S", ln) and not ln.startswith("--"):
            section = None
    return out
