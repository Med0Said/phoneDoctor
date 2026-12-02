"""Turn interactive test results into CheckResults and merge them into a scan."""
from __future__ import annotations

from ..models import CheckResult, Kind, Metric, ScanResult, Status
from .catalog import BY_ID, FAIL, PASS, SKIP, UNSUPPORTED, HwResult

CATEGORY = "hardware_tests"

ADVICE = {
    "touch": "Parts of the touchscreen do not respond. This usually means a damaged screen or digitizer; "
             "a screen replacement fixes it.",
    "multitouch": "The screen does not register several fingers at once; the touch layer may be damaged.",
    "display": "The screen shows defects (dead pixels, lines, burn-in or tint). A screen replacement is the fix.",
    "speaker": "The loudspeaker is silent or distorted. Clean the grille gently; otherwise it needs replacing.",
    "earpiece": "The earpiece is silent or distorted. Clean the grille; otherwise it needs replacing.",
    "microphone": "The microphone does not pick up sound properly. Clean the mic hole gently; otherwise it needs "
                  "repair.",
    "vibration": "The vibration motor does not work; it can be replaced.",
    "flashlight": "The flash LED does not light up; it may be damaged.",
    "camera_back": "The rear camera has a problem (no picture, blur, spots). Clean the lens; otherwise the camera "
                   "module may need replacing.",
    "camera_front": "The front camera has a problem. Clean the lens; otherwise the module may need replacing.",
    "buttons": "A physical button does not respond; the button or its flex cable may need repair.",
    "fingerprint": "The fingerprint sensor does not recognise fingers. Clean it and re-enrol your finger; if it "
                   "still fails, the sensor may be damaged.",
    "charging_port": "The charging port does not connect reliably. Clean it with a wooden toothpick or "
                     "compressed air; if that does not help, the port needs replacing.",
}


def to_check_result(r: HwResult) -> CheckResult:
    t = BY_ID.get(r.test)
    title = t.title if t else r.test
    who = "automatic detection" if r.judged_by == "automatic" else "your judgement"
    metrics = [Metric("Result", r.result, source=who)]
    for k, v in (r.data or {}).items():
        if isinstance(v, (str, int, float, bool)) or (isinstance(v, list) and len(v) < 30):
            metrics.append(Metric(k.replace("_", " "), ", ".join(map(str, v)) if isinstance(v, list) else v))
    base = dict(id=f"{CATEGORY}.{r.test}", category=CATEGORY, title=title, kind=Kind.HARDWARE,
                metrics=metrics, raw_data={"hwtest": r.to_dict()})
    if r.result == PASS:
        return CheckResult(status=Status.OK, value="Passed", details=r.detail or f"Passed ({who}).", **base)
    if r.result == FAIL:
        status = Status.CRITICAL
        dead = (r.data or {}).get("dead_cells")
        total = (r.data or {}).get("cells")
        if r.test == "touch" and isinstance(dead, int) and isinstance(total, int) and total and dead / total < 0.05:
            status = Status.WARNING          # a few unresponsive spots only
        return CheckResult(status=status, value="Failed", details=r.detail or f"Failed ({who}).",
                           recommendation=ADVICE.get(r.test, ""), **base)
    if r.result == UNSUPPORTED:
        return CheckResult(status=Status.SKIPPED, value="Not testable here",
                           details=r.detail or "This test is not supported on this phone or browser.",
                           **{**base, "kind": Kind.INFO})
    return CheckResult(status=Status.SKIPPED, value="Skipped", details=r.detail or "Not done.",
                       **{**base, "kind": Kind.INFO})


def merge_into_scan(scan: ScanResult, results: dict[str, HwResult]) -> None:
    from ..scoring import score_scan
    new = [to_check_result(r) for r in results.values()]
    keep = [r for r in scan.results if r.category != CATEGORY or r.id not in {n.id for n in new}]
    scan.results = keep + new
    score_scan(scan)


def from_page(data: dict) -> HwResult | None:
    """Validate a result posted by the phone page."""
    test, result = str(data.get("test", "")), str(data.get("result", ""))
    if test not in BY_ID or result not in (PASS, FAIL, SKIP, UNSUPPORTED):
        return None
    payload = data.get("data") if isinstance(data.get("data"), dict) else {}
    clean = {k: v for k, v in payload.items() if isinstance(k, str) and len(k) < 40
             and isinstance(v, (str, int, float, bool, list)) and len(str(v)) < 500}
    return HwResult(test, result, str(data.get("judged_by", "user"))[:20], str(data.get("detail", ""))[:300], clean)
