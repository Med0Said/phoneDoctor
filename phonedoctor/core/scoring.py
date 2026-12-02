"""Weighted health scores (0-100) per category and overall.

Rules:
* OK = 100, WARNING = 55, CRITICAL = 10 points; weighted average per category.
* UNKNOWN and SKIPPED results and INFO-kind results are left out (unread data
  never counts as a pass). A category with nothing scorable gets score None.
* Overall = category scores weighted by category weight. Any CRITICAL caps the
  overall score at 59 so a serious fault is never hidden by many OK items.
* coverage = share of scorable checks whose status was actually determined.
"""
from __future__ import annotations

from collections import Counter

from .categories import CATEGORIES, category_title
from .models import CategoryScore, CheckResult, Kind, ScanResult, SEVERITY, Status

POINTS = {Status.OK: 100, Status.WARNING: 55, Status.CRITICAL: 10}
CRITICAL_CAP = 59

# Per-result weights inside a category (default 1.0). Keep the important ones high.
WEIGHTS: dict[str, float] = {
    "battery.capacity": 3.0,
    "battery.health": 3.0,
    "battery.temperature": 1.5,
    "battery.voltage": 1.0,
    "battery.charging": 1.0,
    "battery.cycles": 0.5,
    "battery.overridden": 0.5,
    "storage.internal": 2.0,
    "storage.health": 2.0,
    "storage.sdcard": 0.5,
    "device.root": 1.0,
    "device.bootloader": 1.0,
    "device.android": 0.5,
    "memory.thermal": 2.0,
    "memory.ram": 1.0,
    "display.errors": 1.0,
    "sensors.missing": 3.0,
    "camera_audio.cameras": 3.0,
    "camera_audio.audio": 3.0,
    "camera_audio.camera_errors": 1.0,
    "camera_audio.audio_errors": 1.0,
    "connectivity.mobile": 2.0,
    "connectivity.wifi": 1.5,
    "software.system": 2.0,
    "software.reboots": 2.5,
    "software.crashes": 1.5,
    "software.anrs": 1.0,
    "apps.battery": 1.0,
    "apps.permissions": 0.5,
    "security.patch": 2.0,
    "security.support": 1.0,
    "security.selinux": 2.0,
    "security.risky": 3.0,
    "security.unknown_sources": 0.5,
    "security.play_protect": 1.0,
    "liquid.risk": 3.0,
    "root.flash": 3.0,
    "root.integrity": 3.0,
    "root.kernel": 1.5,
}


def weight_of(r: CheckResult) -> float:
    return WEIGHTS.get(r.id, 1.0)


def is_scorable(r: CheckResult) -> bool:
    return r.kind != Kind.INFO and r.status != Status.SKIPPED


def worst_status(results: list[CheckResult]) -> Status:
    """Headline status of a group: a real problem wins; otherwise OK if anything
    was verified OK (unread items are counted separately), else UNKNOWN/SKIPPED."""
    statuses = {r.status for r in results}
    for s in (Status.CRITICAL, Status.WARNING, Status.OK, Status.UNKNOWN):
        if s in statuses:
            return s
    return Status.SKIPPED


def score_category(cat_id: str, results: list[CheckResult]) -> CategoryScore:
    scorable = [r for r in results if is_scorable(r)]
    known = [r for r in scorable if r.status in POINTS]
    total_w = sum(weight_of(r) for r in known)
    score = None
    if total_w > 0:
        score = round(sum(POINTS[r.status] * weight_of(r) for r in known) / total_w)
    counts = Counter(r.status.value for r in results)
    coverage = len(known) / len(scorable) if scorable else 0.0
    return CategoryScore(category=cat_id, title=category_title(cat_id), score=score,
                         worst=worst_status(results), counts=dict(counts),
                         coverage=round(coverage, 2))


def score_scan(scan: ScanResult) -> ScanResult:
    by_cat: dict[str, list[CheckResult]] = {}
    for r in scan.results:
        by_cat.setdefault(r.category, []).append(r)
    order = list(CATEGORIES)
    cats = sorted(by_cat, key=lambda c: order.index(c) if c in order else 99)
    scan.category_scores = [score_category(c, by_cat[c]) for c in cats]

    num = den = 0.0
    for cs in scan.category_scores:
        if cs.score is None:
            continue
        w = CATEGORIES[cs.category].weight if cs.category in CATEGORIES else 1.0
        num += cs.score * w
        den += w
    overall = round(num / den) if den else None
    if overall is not None and any(r.status == Status.CRITICAL and is_scorable(r) for r in scan.results):
        overall = min(overall, CRITICAL_CAP)
    scan.overall_score = overall

    scorable = [r for r in scan.results if is_scorable(r)]
    known = [r for r in scorable if r.status in POINTS]
    scan.overall_coverage = round(len(known) / len(scorable), 2) if scorable else 0.0
    return scan


def score_label(score: int | None) -> str:
    if score is None:
        return "Not enough data"
    if score >= 85:
        return "Good"
    if score >= 65:
        return "Fair"
    if score >= 40:
        return "Needs attention"
    return "Poor"


def issues(scan: ScanResult) -> list[CheckResult]:
    """WARNING/CRITICAL results, most severe first, then by score weight."""
    bad = [r for r in scan.results if r.status in (Status.CRITICAL, Status.WARNING)]
    return sorted(bad, key=lambda r: (-SEVERITY[r.status], -weight_of(r)))
