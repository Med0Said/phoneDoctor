"""Stage 6: interactive hardware tests (server, results, PC-side detection, dialog)."""
import json
import os
import urllib.error
import urllib.request

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

from conftest import FakeDevice  # noqa: E402
from phonedoctor.core.adb import CommandResult, DeviceEntry  # noqa: E402
from phonedoctor.core.checks import ScanOptions  # noqa: E402
from phonedoctor.core.hwtest import pc_tests  # noqa: E402
from phonedoctor.core.hwtest.catalog import FAIL, PASS, SKIP, UNSUPPORTED, HwResult, available_tests  # noqa: E402
from phonedoctor.core.hwtest.pc_tests import (charging_port_test, parse_fingerprint_counts,  # noqa: E402
                                              parse_getevent_keys)
from phonedoctor.core.hwtest.results import from_page, merge_into_scan, to_check_result  # noqa: E402
from phonedoctor.core.hwtest.server import PageServer  # noqa: E402
from phonedoctor.core.hwtest.session import pick_browser  # noqa: E402
from phonedoctor.core.models import ScanResult, Status  # noqa: E402
from phonedoctor.core.runner import run_scan  # noqa: E402

# ---------------------------------------------------------------- server

@pytest.fixture
def server():
    got = []
    s = PageServer(on_result=got.append)
    s.start()
    s.got = got
    yield s
    s.stop()


def _get(url):
    with urllib.request.urlopen(url, timeout=5) as r:
        return r.status, r.read()


def _post(url, body: bytes):
    req = urllib.request.Request(url, data=body, method="POST", headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=5) as r:
        return r.status, r.read()


def test_server_serves_page_only_with_token(server):
    base = f"http://127.0.0.1:{server.port}"
    code, body = _get(base + server.path())
    assert code == 200 and b"PhoneDoctor tests" in body
    with pytest.raises(urllib.error.HTTPError) as e:
        _get(base + "/t/wrongtoken/")
    assert e.value.code == 404
    with pytest.raises(urllib.error.HTTPError):
        _get(base + "/")


def test_server_state_and_results(server):
    base = f"http://127.0.0.1:{server.port}{server.path()}"
    server.set_test("touch")
    state = json.loads(_get(base + "api/state")[1])
    assert state["test"] == "touch" and state["seq"] == 1
    code, _ = _post(base + "api/result", json.dumps({"test": "touch", "result": "pass", "data": {"cells": 96}}).encode())
    assert code == 200 and server.got[0]["data"]["cells"] == 96
    with pytest.raises(urllib.error.HTTPError) as e:
        _post(base + "api/result", b"not json")
    assert e.value.code == 400


def test_server_binds_localhost_only(server):
    assert server.httpd.server_address[0] == "127.0.0.1"


# ---------------------------------------------------------------- results

def test_from_page_validation():
    assert from_page({"test": "nope", "result": "pass"}) is None
    assert from_page({"test": "touch", "result": "maybe"}) is None
    r = from_page({"test": "touch", "result": "fail", "data": {"dead_cells": 3, "x" * 50: 1, "obj": {"a": 1}}})
    assert r.data == {"dead_cells": 3}


def test_result_mapping():
    assert to_check_result(HwResult("speaker", PASS)).status == Status.OK
    assert to_check_result(HwResult("speaker", FAIL)).status == Status.CRITICAL
    few = to_check_result(HwResult("touch", FAIL, data={"dead_cells": 2, "cells": 128}))
    many = to_check_result(HwResult("touch", FAIL, data={"dead_cells": 30, "cells": 128}))
    assert few.status == Status.WARNING and many.status == Status.CRITICAL
    sk = to_check_result(HwResult("vibration", SKIP))
    un = to_check_result(HwResult("flashlight", UNSUPPORTED))
    assert sk.status == un.status == Status.SKIPPED and sk.kind.value == "info"
    assert "replac" in to_check_result(HwResult("charging_port", FAIL)).recommendation


def test_merge_into_scan_and_json(tmp_path):
    scan = run_scan(FakeDevice("oppo_a3x_real"), ScanOptions())
    before = scan.overall_score
    merge_into_scan(scan, {"speaker": HwResult("speaker", FAIL), "touch": HwResult("touch", PASS, "automatic")})
    merge_into_scan(scan, {"speaker": HwResult("speaker", PASS)})          # re-test replaces
    hw = [r for r in scan.results if r.category == "hardware_tests"]
    assert {r.id: r.status for r in hw} == {"hardware_tests.touch": Status.OK, "hardware_tests.speaker": Status.OK}
    scan.save(tmp_path / "s.json")
    assert len([r for r in ScanResult.load(tmp_path / "s.json").results if r.category == "hardware_tests"]) == 2
    merge_into_scan(scan, {"camera_back": HwResult("camera_back", FAIL)})
    assert scan.overall_score < before or scan.overall_score <= 59


def test_tests_for_features():
    ids = [t.id for t in available_tests({"android.hardware.touchscreen", "android.hardware.camera"})]
    assert "touch" in ids and "camera_back" in ids and "fingerprint" not in ids and "camera_front" not in ids
    assert ids[-1] == "charging_port"        # always last: it interrupts the page
    assert len(available_tests(None)) == 13


# ---------------------------------------------------------------- PC-side parsers

def test_getevent_keys():
    text = ("/dev/input/event0: EV_KEY       KEY_POWER            DOWN\n"
            "/dev/input/event0: EV_KEY       KEY_POWER            UP\n"
            "/dev/input/event1: EV_KEY       KEY_VOLUMEDOWN       DOWN\n"
            "/dev/input/event3: EV_ABS       ABS_MT_POSITION_X    0000021c\n")
    assert parse_getevent_keys(text) == {"KEY_POWER", "KEY_VOLUMEDOWN"}


def test_fingerprint_counts_real_oppo_format():
    line = ('{"service":"Fingerprint21","isUdfps":false,"isPowerbuttonFps":true,"prints":[{"id":0,"count":1,'
            '"accept":1918,"reject":555,"acquire":4049,"lockout":9}]}')
    assert parse_fingerprint_counts("Dumping for sensorId: 0\n" + line + "\n") == (1918, 555)
    assert parse_fingerprint_counts("Can't find service: fingerprint") is None


def test_pick_browser():
    assert pick_browser("package:com.brave.browser\npackage:org.mozilla.firefox\n") == "com.brave.browser"
    assert pick_browser("package:com.android.settings\n") is None


class FakeAdb:
    """Phone present -> gone -> back, and powered after re-plug."""
    path = "adb"

    def __init__(self, seq):
        self.seq = list(seq)

    def devices(self):
        state = self.seq.pop(0) if len(self.seq) > 1 else self.seq[0]
        return [DeviceEntry("S1", "device")] if state else []

    def run(self, args, timeout=None):
        return CommandResult(args, "Current Battery Service state:\n  USB powered: true\n", "", 0, 0.01)


def test_charging_port_unplug_replug(monkeypatch):
    monkeypatch.setattr(pc_tests.time, "sleep", lambda s: None)
    r = charging_port_test(FakeAdb([True, True, False, False, True]), "S1")
    assert r.result == PASS and r.data["powered"] is True


def test_charging_port_never_unplugged(monkeypatch):
    monkeypatch.setattr(pc_tests.time, "sleep", lambda s: None)
    t = iter(range(0, 10_000, 5))
    monkeypatch.setattr(pc_tests.time, "monotonic", lambda: next(t))
    assert charging_port_test(FakeAdb([True]), "S1").result == SKIP


# ---------------------------------------------------------------- dialog

def test_dialog_user_verdicts():
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from phonedoctor.gui.wizards.hardware_dialog import HardwareTestDialog
    d = HardwareTestDialog(FakeAdb([True]), "S1", {"android.hardware.touchscreen"})
    assert [t.id for t in d.tests][:2] == ["touch", "display"]
    d.list.setCurrentRow(1)
    d._verdict(FAIL)
    d._on_page_result({"test": "touch", "result": "pass", "judged_by": "automatic", "data": {"cells": 96}})
    assert d.results["display"].result == FAIL and d.results["touch"].judged_by == "automatic"
    assert "1 problem" in d.summary.text()
    d.done(0)
