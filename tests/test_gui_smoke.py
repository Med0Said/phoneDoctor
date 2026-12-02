"""Construct the GUI off-screen so import errors and broken wiring fail the tests."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

from conftest import FakeDevice  # noqa: E402
from phonedoctor.core.checks import ScanOptions  # noqa: E402
from phonedoctor.core.runner import run_scan  # noqa: E402


@pytest.fixture(scope="module")
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def test_main_window_and_results(app):
    from phonedoctor.core.adb import DeviceEntry
    from phonedoctor.gui.main_window import PAGE_RESULTS, MainWindow
    w = MainWindow()
    w._on_devices([DeviceEntry("X", "device", {"model": "Test"})])
    scan = run_scan(FakeDevice("oppo_a3x_real"), ScanOptions())
    w.last_scan = scan
    w.results_page.show_scan(scan)
    w.stack.setCurrentIndex(PAGE_RESULTS)
    assert w.results_page.liquid_btn.isEnabled()
    w.close()


def test_liquid_wizard_answers(app):
    from phonedoctor.gui.wizards.liquid_wizard import LiquidWizard
    wiz = LiquidWizard("OPPO")
    wiz.lci.options["red"].setChecked(True)
    wiz.questions.groups["history"]["yes"].setChecked(True)
    wiz.questions.groups["fog"]["no"].setChecked(True)
    a = wiz.answers()
    assert a == {"lci": "red", "corrosion": None, "fog": False, "muffled": None, "history": True}
