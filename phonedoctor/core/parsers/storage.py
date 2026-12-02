"""df, dumpsys diskstats, sm list-volumes."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass


@dataclass
class DfEntry:
    filesystem: str
    total_kb: int
    used_kb: int
    avail_kb: int
    mount: str

    @property
    def used_pct(self) -> float:
        return 100.0 * self.used_kb / self.total_kb if self.total_kb else 0.0


def parse_df(text: str) -> list[DfEntry]:
    """Parse `df -k` (toybox). Handles long filesystem names wrapped on 2 lines."""
    entries: list[DfEntry] = []
    pending: str | None = None
    for line in (text or "").replace("\r", "").splitlines():
        if not line.strip() or line.startswith("Filesystem"):
            continue
        parts = line.split()
        if pending is not None:
            parts = [pending, *parts]
            pending = None
        if len(parts) == 1:
            pending = parts[0]
            continue
        if len(parts) < 6:
            continue
        fs, total, used, avail = parts[0], parts[1], parts[2], parts[3]
        mount = " ".join(parts[5:])
        try:
            entries.append(DfEntry(fs, int(total), int(used), int(avail), mount))
        except ValueError:
            continue
    return entries


def find_mount(entries: list[DfEntry], mount: str) -> DfEntry | None:
    for e in entries:
        if e.mount == mount:
            return e
    return None


_SIZE_LINE = re.compile(r"^([A-Za-z][A-Za-z ]+?) Size:\s*(-?\d+)\s*$")


def parse_diskstats(text: str) -> dict:
    """Parse `dumpsys diskstats`.

    Returns keys: latency_ms, write_speed_kbs, data_free_kb, data_total_kb,
    sizes {category: bytes}, apps [(package, app_bytes, data_bytes, cache_bytes)].
    """
    out: dict = {"sizes": {}, "apps": []}
    if not text:
        return out
    text = text.replace("\r", "")
    m = re.search(r"Latency:\s*(\d+)ms", text)
    if m:
        out["latency_ms"] = int(m.group(1))
    m = re.search(r"Recent Disk Write Speed \(kB/s\) = (\d+)", text)
    if m:
        out["write_speed_kbs"] = int(m.group(1))
    m = re.search(r"Data-Free:\s*(\d+)K\s*/\s*(\d+)K", text)
    if m:
        out["data_free_kb"], out["data_total_kb"] = int(m.group(1)), int(m.group(2))
    lists: dict[str, list] = {}
    for line in text.splitlines():
        sm = _SIZE_LINE.match(line.strip())
        if sm:
            out["sizes"][sm.group(1).strip()] = int(sm.group(2))
            continue
        lm = re.match(r"^(Package Names|App Sizes|App Data Sizes|Cache Sizes):\s*(\[.*\])\s*$", line.strip())
        if lm:
            try:
                lists[lm.group(1)] = json.loads(lm.group(2))
            except json.JSONDecodeError:
                pass
    names = lists.get("Package Names", [])
    app = lists.get("App Sizes", [])
    data = lists.get("App Data Sizes", [])
    cache = lists.get("Cache Sizes", [])
    if names and len(names) == len(app):
        for i, n in enumerate(names):
            out["apps"].append((
                n,
                int(app[i]),
                int(data[i]) if i < len(data) else 0,
                int(cache[i]) if i < len(cache) else 0,
            ))
    return out


def parse_sm_volumes(text: str) -> list[dict]:
    """`sm list-volumes all` -> [{'id','state','uuid'}].

    Lines look like `private mounted null`, `emulated;0 mounted null`,
    `public:179,65 mounted 3A2B-1C4D`.
    """
    vols = []
    for line in (text or "").splitlines():
        parts = line.split()
        if len(parts) >= 2 and re.match(r"^(private|emulated|public|stub)\b", parts[0]):
            vols.append({
                "id": parts[0],
                "state": parts[1],
                "uuid": parts[2] if len(parts) > 2 and parts[2] != "null" else None,
            })
    return vols


def parse_mounts_readonly(text: str, mount_point: str) -> bool | None:
    """From /proc/mounts: True if mount_point is mounted read-only."""
    for line in (text or "").splitlines():
        parts = line.split()
        if len(parts) >= 4 and parts[1] == mount_point:
            opts = parts[3].split(",")
            return "ro" in opts
    return None
