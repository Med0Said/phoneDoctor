"""Runner, scoring, JSON round-trip and HTML report."""
import re

from conftest import FakeDevice
from phonedoctor.core.checks import ScanOptions, checks_for
from phonedoctor.core.checks.base import Check
from phonedoctor.core.models import CheckResult, Kind, ScanResult, Status
from phonedoctor.core.runner import run_scan
from phonedoctor.core.scoring import CRITICAL_CAP, issues, score_scan
from phonedoctor.report.html_report import render_html


def _r(id_, status, kind=Kind.HARDWARE, cat="battery"):
    return CheckResult(id=id_, category=cat, title=id_, status=status, value="x", kind=kind)


def test_scoring_ignores_unknown_and_info():
    scan = ScanResult(tool_version="t", started_at="now", results=[
        _r("battery.a", Status.OK), _r("battery.b", Status.UNKNOWN),
        _r("battery.c", Status.WARNING, Kind.INFO),
    ])
    score_scan(scan)
    assert scan.category_scores[0].score == 100
    assert scan.category_scores[0].coverage == 0.5


def test_scoring_all_unknown_gives_none():
    scan = ScanResult(tool_version="t", started_at="now", results=[_r("battery.a", Status.UNKNOWN)])
    score_scan(scan)
    assert scan.category_scores[0].score is None
    assert scan.overall_score is None


def test_scoring_critical_caps_overall():
    results = [_r(f"storage.x{i}", Status.OK, cat="storage") for i in range(20)]
    results.append(_r("battery.capacity", Status.CRITICAL))
    results += [_r(f"battery.o{i}", Status.OK) for i in range(20)]
    scan = score_scan(ScanResult(tool_version="t", started_at="now", results=results))
    assert scan.overall_score <= CRITICAL_CAP
    assert issues(scan)[0].id == "battery.capacity"


def test_full_scan_each_vendor_roundtrip(tmp_path):
    for vendor in ("pixel", "samsung", "xiaomi", "oppo"):
        progress = []
        scan = run_scan(FakeDevice(vendor), ScanOptions(), on_progress=lambda i, n, s: progress.append(i))
        assert scan.complete and not scan.errors
        assert progress[-1] == len(checks_for(ScanOptions()))
        p = tmp_path / f"{vendor}.json"
        scan.save(p)
        back = ScanResult.load(p)
        assert [r.to_dict() for r in back.results] == [r.to_dict() for r in scan.results]
        assert back.overall_score == scan.overall_score


def test_raw_data_kept_once_per_check():
    scan = run_scan(FakeDevice("pixel"), ScanOptions())
    battery = [r for r in scan.results if r.category == "battery"]
    assert "dumpsys battery" in battery[0].raw_data
    assert all(not r.raw_data for r in battery[1:])


def test_disconnect_mid_scan_marks_rest():
    # dies during the first check (device info): battery and storage must not run
    scan = run_scan(FakeDevice("pixel", disconnect_after=2), ScanOptions())
    assert not scan.complete
    assert any("disconnected" in e.lower() for e in scan.errors)
    assert scan.results[-1].status == Status.SKIPPED
    # nothing after the disconnect may claim OK
    idx = next(i for i, r in enumerate(scan.results) if "disconnected" in r.details.lower())
    assert all(r.status != Status.OK for r in scan.results[idx:])


def test_crashing_check_becomes_unknown():
    class Boom(Check):
        id, category, title = "boom", "battery", "Boom"

        def run(self, ctx):
            raise ValueError("vendor weirdness")

    scan = run_scan(FakeDevice("oppo"), ScanOptions(), checks=[Boom()])
    assert scan.results[0].status == Status.UNKNOWN
    assert "vendor weirdness" in scan.results[0].details
    assert scan.complete


def test_html_report_self_contained():
    scan = run_scan(FakeDevice("oppo"), ScanOptions())
    html = render_html(scan)
    assert "OPPO Reno7" in html
    assert "cannot be confirmed" in html or "can never be confirmed" in html
    # no external resources: no src/href pointing to http(s)
    assert not re.search(r'(src|href)\s*=\s*["\']https?://', html)
    assert "<script" not in html
    assert "Battery capacity (wear)" in html


def test_category_headline_status():
    from phonedoctor.core.scoring import worst_status
    ok, unk, warn = _r("battery.a", Status.OK), _r("battery.b", Status.UNKNOWN), _r("battery.c", Status.WARNING)
    assert worst_status([ok, unk]) == Status.OK          # one unreadable item does not hide verified OKs
    assert worst_status([ok, unk, warn]) == Status.WARNING
    assert worst_status([unk]) == Status.UNKNOWN
    assert worst_status([]) == Status.SKIPPED
