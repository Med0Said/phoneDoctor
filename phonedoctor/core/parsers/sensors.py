"""dumpsys sensorservice: sensor list and recent events."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

_SENSOR = re.compile(
    r"^0x([0-9a-f]+)\)\s+(.+?)\s*\|\s*(.*?)\s*\|\s*ver:\s*(\d+)\s*\|\s*type:\s*([\w.]+)\((\d+)\)", re.I)
_EVENTS_HDR = re.compile(r"^(\S.*?): last (\d+) events")
_EVENT = re.compile(r"^\s*\d+\s+\(ts=([\d.]+), wall=([\d:.]+)\)\s*(.*)$")

VIRTUAL_HINTS = ("aosp", "pseudo", "virtual", "fusion", "emulat")


@dataclass
class Sensor:
    handle: str
    name: str
    vendor: str
    type_name: str      # android.sensor.accelerometer
    type_id: int
    wakeup: bool
    events: list[list[float]] = field(default_factory=list)
    last_wall: str | None = None

    @property
    def short_type(self) -> str:
        return self.type_name.rsplit(".", 1)[-1]

    @property
    def virtual(self) -> bool:
        s = f"{self.name} {self.vendor}".lower()
        return any(h in s for h in VIRTUAL_HINTS)


def parse_sensorservice(text: str) -> list[Sensor]:
    sensors: list[Sensor] = []
    by_name: dict[str, Sensor] = {}
    lines = (text or "").replace("\r", "").splitlines()
    in_list = False
    current: Sensor | None = None
    for ln in lines:
        if ln.startswith("Sensor List:"):
            in_list = True
            continue
        if in_list:
            m = _SENSOR.match(ln.strip())
            if m:
                handle, name, vendor, _ver, tname, tid = m.groups()
                s = Sensor(handle, name.strip(), vendor.strip(), tname, int(tid),
                           wakeup="wakeup" in name.lower() and "non-wakeup" not in name.lower())
                sensors.append(s)
                by_name.setdefault(s.name, s)
                continue
            if ln and not ln.startswith(("\t", " ")) and not ln.startswith("0x"):
                in_list = False
        h = _EVENTS_HDR.match(ln)
        if h:
            current = by_name.get(h.group(1).strip())
            continue
        if current is not None:
            e = _EVENT.match(ln)
            if e:
                vals = [float(v) for v in re.findall(r"-?\d+(?:\.\d+)?(?:e-?\d+)?", e.group(3))]
                current.events.append(vals)
                current.last_wall = e.group(2)
            elif ln.strip() and not ln.startswith(("\t", " ")):
                current = None
    return sensors


def is_stuck(sensor: Sensor, min_events: int = 5) -> bool:
    """Continuous sensors always show noise; identical readings mean frozen data."""
    ev = [e for e in sensor.events if e]
    if len(ev) < min_events:
        return False
    return all(e == ev[0] for e in ev)


def varies(sensor: Sensor) -> bool:
    ev = [e for e in sensor.events if e]
    return len(ev) >= 2 and any(e != ev[0] for e in ev)
