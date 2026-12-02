"""Stage 7: scan comparison, PDF export, GUI smoke for the new dialogs."""
import copy
import os
import re
import subprocess
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from conftest import FakeDevice, ROOT  # noqa: E402
from phonedoctor.core.checks import ScanOptions  # noqa: E402
from phonedoctor.core.compare import BETTER, CHANGED, NEW, WORSE, compare  # noqa: E402
from phonedoctor.core.models import Status  # noqa: E402
from phonedoctor.core.runner import run_scan  # noqa: E402
from phonedoctor.core.scoring import score_scan  # noqa: E402
from phonedoctor.report.html_report import render_compare  # noqa: E402


def _pair():
    old = run_scan(FakeDevice("pixel"), ScanOptions())
    old.started_at = "2026-06-01T10:00:00+01:00"
    new = copy.deepcopy(old)
    new.started_at = "2026-12-01T10:00:00+01:00"
    by = {r.id: r for r in new.results}
    by["battery.capacity"].value = "75% of original"
    by["battery.capacity"].status = Status.WARNING
    by["storage.internal"].value = "4.0 GB free of 119.2 GB"
    by["battery.cycles"].value = 480
    score_scan(new)
    return old, new


def test_compare_tracks_capacity_storage_and_cycles():
    old, new = _pair()
    cmp = compare(old, new)
    rows = {c.title: c for c in cmp.changes}
    cap = rows["Battery capacity"]
    assert cap.kind == WORSE and cap.before == "91 %" and cap.after == "75 %" and cap.note == "-16.0 %; now WARNING"
    assert rows["Free storage"].kind == WORSE
    assert rows["Charge cycles"].kind == CHANGED and rows["Charge cycles"].after == "480"
    assert cmp.score_delta <= 0                 # may already be capped by another critical item
    assert cmp.changes[0].kind == WORSE          # worst first


def test_compare_orders_older_to_newer_and_detects_improvement():
    old, new = _pair()
    cmp = compare(new, old)                      # arguments swapped on purpose
    assert cmp.old.started_at < cmp.new.started_at
    old2, new2 = _pair()
    cmp2 = compare(new2, old2)
    assert any(c.kind == WORSE for c in cmp2.changes)
    # improvement: newer scan fixes the capacity warning
    fixed = copy.deepcopy(new2)
    fixed.started_at = "2027-01-01T10:00:00+01:00"
    r = next(r for r in fixed.results if r.id == "battery.capacity")
    r.value, r.status = "95% of original", Status.OK
    assert any(c.kind == BETTER and c.title == "Battery capacity" for c in compare(new2, fixed).changes)


def test_compare_new_issue_and_other_device():
    old, new = _pair()
    new.results = [r for r in new.results]
    old.results = [r for r in old.results if r.id != "battery.capacity"]
    new.device = {**new.device, "serial": "OTHER"}
    cmp = compare(old, new)
    assert not cmp.same_device
    assert any(c.kind == NEW and c.title == "Battery capacity (wear)" for c in cmp.changes)


def test_compare_html():
    old, new = _pair()
    html = render_compare(compare(old, new))
    assert "Battery capacity" in html and "-16.0 %" in html
    assert html.count("Battery capacity") == 1         # one line per item, not one per number and status
    assert not re.search(r'(src|href)\s*=\s*["\']https?://', html)


def test_pdf_export_cli(tmp_path):
    scan = run_scan(FakeDevice("oppo_a3x_real"), ScanOptions())
    js, pdf = tmp_path / "s.json", tmp_path / "r.pdf"
    scan.save(js)
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen"}
    r = subprocess.run([sys.executable, "-m", "phonedoctor", "--report-from", str(js), "--pdf", str(pdf)],
                       cwd=ROOT, env=env, capture_output=True, text=True, timeout=180)
    assert r.returncode == 0, r.stderr[-2000:]
    data = Path(pdf).read_bytes()
    assert data[:5] == b"%PDF-" and len(data) > 20_000


def test_compare_dialog_builds():
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from phonedoctor.gui.wizards.compare_dialog import CompareDialog
    old, new = _pair()
    d = CompareDialog(compare(old, new))
    d.close()
