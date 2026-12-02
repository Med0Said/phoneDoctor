"""Compare two saved scans of a phone: what got better, worse or changed."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .categories import category_title
from .models import CheckResult, ScanResult, Status

BETTER, WORSE, CHANGED, NEW, GONE = "better", "worse", "changed", "new", "gone"

# Severity used for direction (UNKNOWN / SKIPPED are not ranked: "changed")
RANK = {Status.OK: 0, Status.WARNING: 1, Status.CRITICAL: 2}

# Values worth tracking as numbers: id -> (label, unit, +1 = higher is better / -1 lower / 0 neutral, tolerance)
TRACKED = {
    "battery.capacity": ("Battery capacity", "%", +1, 1.0),
    "battery.cycles": ("Charge cycles", "", 0, 0.0),
    "storage.internal": ("Free storage", "GB", +1, 0.5),
    "memory.ram": ("Free RAM", "", 0, 0.0),
}


@dataclass
class Change:
    kind: str
    category: str
    title: str
    before: str
    after: str
    note: str = ""


@dataclass
class Comparison:
    old: ScanResult
    new: ScanResult
    changes: list[Change] = field(default_factory=list)
    same_device: bool = True

    @property
    def score_delta(self) -> int | None:
        if self.old.overall_score is None or self.new.overall_score is None:
            return None
        return self.new.overall_score - self.old.overall_score

    def counts(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for c in self.changes:
            out[c.kind] = out.get(c.kind, 0) + 1
        return out


def _number(value) -> float | None:
    if isinstance(value, (int, float)):
        return float(value)
    m = re.search(r"-?\d+(?:\.\d+)?", str(value or ""))
    return float(m.group(0)) if m else None


def _free_gb(r: CheckResult) -> float | None:
    """'61.1 GB free of 102.8 GB' -> 61.1 (handles MB/TB)."""
    m = re.match(r"\s*([\d.]+)\s*(KB|MB|GB|TB)\s+free", str(r.value or ""))
    if not m:
        return None
    return float(m.group(1)) * {"KB": 1e-6, "MB": 1e-3, "GB": 1, "TB": 1e3}[m.group(2)]


def _status_change(old: CheckResult, new: CheckResult) -> Change | None:
    if old.status == new.status:
        return None
    if old.status in RANK and new.status in RANK:
        kind = BETTER if RANK[new.status] < RANK[old.status] else WORSE
    else:
        kind = CHANGED
    return Change(kind, new.category, new.title, f"{old.status.value}: {old.value}", f"{new.status.value}: {new.value}")


def compare(old: ScanResult, new: ScanResult) -> Comparison:
    cmp = Comparison(old, new)
    os_, ns = old.device.get("serial"), new.device.get("serial")
    cmp.same_device = not (os_ and ns and os_ != ns)
    if (old.started_at or "") > (new.started_at or ""):
        old, new = new, old          # always compare older -> newer
        cmp.old, cmp.new = old, new
    before = {r.id: r for r in old.results}
    after = {r.id: r for r in new.results}

    for rid, n in after.items():
        o = before.get(rid)
        if o is None:
            if n.status in (Status.WARNING, Status.CRITICAL):
                cmp.changes.append(Change(NEW, n.category, n.title, "not checked", f"{n.status.value}: {n.value}",
                                          "Not part of the earlier scan"))
            continue
        # numeric tracking first (gives a more useful line than the status alone)
        if rid in TRACKED:
            label, unit, direction, tol = TRACKED[rid]
            a, b = (_free_gb(o), _free_gb(n)) if rid == "storage.internal" else (_number(o.value), _number(n.value))
            if a is not None and b is not None and abs(b - a) > tol:
                delta = b - a
                kind = CHANGED if direction == 0 else (BETTER if delta * direction > 0 else WORSE)
                sign = "+" if delta > 0 else ""
                note = f"{sign}{delta:.1f} {unit}".strip()
                if o.status != n.status:
                    note += f"; now {n.status.value}"
                cmp.changes.append(Change(kind, n.category, label, f"{a:g} {unit}".strip(), f"{b:g} {unit}".strip(),
                                          note))
                continue
        st = _status_change(o, n)
        if st:
            cmp.changes.append(st)
    for rid, o in before.items():
        if rid not in after and o.status in (Status.WARNING, Status.CRITICAL):
            cmp.changes.append(Change(GONE, o.category, o.title, f"{o.status.value}: {o.value}", "not checked",
                                      "Not part of the newer scan"))

    order = {WORSE: 0, NEW: 1, BETTER: 2, CHANGED: 3, GONE: 4}
    cmp.changes.sort(key=lambda c: (order[c.kind], category_title(c.category), c.title))
    return cmp
