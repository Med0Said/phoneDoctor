"""Phase 2: guided interactive hardware tests (PC side)."""
from __future__ import annotations

import logging
import threading

from PySide6.QtCore import QObject, Qt, QThread, Signal
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMessageBox,
                               QPushButton, QVBoxLayout)

from ...core.adb import Adb, Device
from ...core.hwtest.catalog import FAIL, MANUAL, PASS, PC, PHONE, SKIP, UNSUPPORTED, HwResult, HwTest, available_tests
from ...core.hwtest.pc_tests import buttons_test, charging_port_test, fingerprint_test
from ...core.hwtest.results import from_page
from ...core.hwtest.session import HardwareSession

log = logging.getLogger(__name__)

MARK = {PASS: "✔", FAIL: "✘", SKIP: "–", UNSUPPORTED: "n/a"}
CONSENT = ("PhoneDoctor will open a test page on your phone:\n\n"
           "• A small web page is served by this computer and reached through the USB cable "
           "(adb reverse). Nothing is installed on the phone.\n"
           "• It opens in your phone's browser. The browser will ask for camera and microphone access "
           "for those tests; you can refuse.\n"
           "• The cable link is removed when you close this window.\n\n"
           "Unlock the phone and keep it unlocked. Open the test page now?")


class _Bridge(QObject):
    page_result = Signal(dict)


class _Worker(QThread):
    status = Signal(str)
    done = Signal(object)

    def __init__(self, fn):
        super().__init__()
        self.fn = fn
        self.cancel = threading.Event()

    def run(self):
        try:
            self.done.emit(self.fn(self))
        except Exception as e:  # device lost etc.
            log.exception("hardware test failed")
            self.done.emit(e)


class HardwareTestDialog(QDialog):
    def __init__(self, adb: Adb, serial: str, features: set[str] | None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Hardware tests")
        self.resize(900, 560)
        self.adb, self.serial = adb, serial
        self.device = Device(adb, serial)
        self.tests: list[HwTest] = available_tests(features)
        self.results: dict[str, HwResult] = {}
        self.session: HardwareSession | None = None
        self.worker: _Worker | None = None
        self.bridge = _Bridge()
        self.bridge.page_result.connect(self._on_page_result)

        lay = QHBoxLayout(self)
        self.list = QListWidget()
        self.list.setMinimumWidth(240)
        for t in self.tests:
            it = QListWidgetItem(self._label(t))
            it.setData(Qt.UserRole, t.id)
            self.list.addItem(it)
        self.list.currentRowChanged.connect(self._select)
        lay.addWidget(self.list)

        right = QVBoxLayout()
        self.title = QLabel()
        self.title.setObjectName("h1")
        self.where = QLabel()
        self.where.setObjectName("muted")
        self.instr = QLabel()
        self.instr.setWordWrap(True)
        self.instr.setStyleSheet("font-size: 15px;")
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setStyleSheet("font-size: 15px; font-weight: 600;")
        right.addWidget(self.title)
        right.addWidget(self.where)
        right.addWidget(self.instr)
        right.addSpacing(10)
        self.start_btn = QPushButton("Start")
        self.start_btn.setObjectName("primary")
        self.start_btn.clicked.connect(self._start)
        right.addWidget(self.start_btn, 0, Qt.AlignLeft)
        right.addWidget(self.status)
        row = QHBoxLayout()
        self.pass_btn = QPushButton("Works")
        self.fail_btn = QPushButton("Problem")
        self.skip_btn = QPushButton("Skip")
        for b, res in ((self.pass_btn, PASS), (self.fail_btn, FAIL), (self.skip_btn, SKIP)):
            b.clicked.connect(lambda _=False, r=res: self._verdict(r))
            row.addWidget(b)
        row.addStretch(1)
        right.addLayout(row)
        right.addStretch(1)
        bottom = QHBoxLayout()
        self.summary = QLabel()
        self.summary.setObjectName("muted")
        bottom.addWidget(self.summary)
        bottom.addStretch(1)
        self.next_btn = QPushButton("Next test →")
        self.next_btn.clicked.connect(self._next)
        finish = QPushButton("Finish and add to report")
        finish.clicked.connect(self.accept)
        bottom.addWidget(self.next_btn)
        bottom.addWidget(finish)
        right.addLayout(bottom)
        lay.addLayout(right, 1)
        self.list.setCurrentRow(0)
        self._update_summary()

    # ------------------------------------------------------------------ session
    def ensure_session(self) -> bool:
        if self.session:
            return True
        if QMessageBox.question(self, "Open test page on the phone?", CONSENT) != QMessageBox.Yes:
            return False
        try:
            self.session = HardwareSession(self.device, on_result=self.bridge.page_result.emit)
            url = self.session.start()
            log.info("Hardware test page at %s via %s", url, self.session.browser)
            if not self.session.browser:
                self.status.setText("Pick a browser on the phone to open the test page (Chrome, Brave, Edge…).")
        except Exception as e:
            log.exception("could not start test page")
            self.session = None
            QMessageBox.critical(self, "Hardware tests", f"Could not open the test page on the phone:\n{e}")
            return False
        return True

    def done(self, code):  # closing in any way tears the session down
        if self.worker:
            self.worker.cancel.set()
            self.worker.wait(3000)
        if self.session:
            self.session.stop()
            self.session = None
        super().done(code)

    # ------------------------------------------------------------------ UI
    def current(self) -> HwTest:
        return self.tests[max(self.list.currentRow(), 0)]

    def _label(self, t: HwTest) -> str:
        r = self.results.get(t.id)
        return f"{MARK.get(r.result, '?') if r else '  '}  {t.title}"

    def _select(self, row: int) -> None:
        if row < 0:
            return
        t = self.tests[row]
        self.title.setText(t.title)
        self.where.setText({PHONE: "Runs on the phone screen", PC: "Detected automatically over USB",
                            MANUAL: "Check by hand"}[t.where])
        self.instr.setText(t.instructions)
        self.start_btn.setVisible(t.where != MANUAL)
        self.start_btn.setText("Show on phone" if t.where == PHONE else "Start detection")
        self.start_btn.setEnabled(self.worker is None)
        r = self.results.get(t.id)
        self.status.setText(f"Result: {r.result}" + (f" – {r.detail}" if r and r.detail else "") if r else "")

    def _refresh(self) -> None:
        for i, t in enumerate(self.tests):
            self.list.item(i).setText(self._label(t))
        self._select(self.list.currentRow())
        self._update_summary()

    def _update_summary(self) -> None:
        done = sum(1 for t in self.tests if t.id in self.results)
        fails = sum(1 for r in self.results.values() if r.result == FAIL)
        self.summary.setText(f"{done}/{len(self.tests)} done" + (f", {fails} problem(s)" if fails else ""))

    def _next(self) -> None:
        self.list.setCurrentRow(min(self.list.currentRow() + 1, len(self.tests) - 1))

    def _verdict(self, result: str) -> None:
        t = self.current()
        prev = self.results.get(t.id)
        self.results[t.id] = HwResult(t.id, result, "user",
                                      prev.detail if prev and result == prev.result else "",
                                      prev.data if prev else {})
        self._refresh()

    # ------------------------------------------------------------------ running
    def _start(self) -> None:
        t = self.current()
        if t.where == PHONE:
            if not self.ensure_session():
                return
            self.session.set_test(t.id)
            self.status.setText("Shown on the phone. Follow the instructions there; the result appears here "
                                "automatically, or judge it with the buttons below.")
            return
        runners = {
            "buttons": lambda w: buttons_test(self.device, 30, on_key=lambda k: w.status.emit(f"Detected: {k}"),
                                              cancel=w.cancel),
            "fingerprint": lambda w: fingerprint_test(self.device, 60, cancel=w.cancel, on_status=w.status.emit),
            "charging_port": lambda w: charging_port_test(self.adb, self.serial, cancel=w.cancel,
                                                          on_status=w.status.emit),
        }
        fn = runners.get(t.id)
        if not fn:
            return
        if self.session:
            self.session.set_test("idle")
        self.worker = _Worker(fn)
        self.worker.status.connect(self.status.setText)
        self.worker.done.connect(lambda res, tid=t.id: self._worker_done(tid, res))
        self.start_btn.setEnabled(False)
        self.status.setText({"buttons": "Press the buttons now…", "fingerprint": "Lock, then unlock with your "
                             "fingerprint…"}.get(t.id, "Waiting…"))
        self.worker.start()

    def _worker_done(self, test_id: str, res) -> None:
        self.worker = None
        if isinstance(res, HwResult):
            self.results[test_id] = res
        else:
            self.status.setText(f"Test could not run: {res}")
        if test_id == "charging_port" and self.session:
            self.session.reverse()          # the replug drops adb reverse; restore it
        self._refresh()

    def _on_page_result(self, data: dict) -> None:
        r = from_page(data)
        if r is None:
            return
        self.results[r.test] = r
        self._refresh()
