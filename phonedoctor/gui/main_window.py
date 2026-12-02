"""Main window: device indicator, connect guide, scan page, results page."""
from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, QThread, QUrl
from PySide6.QtGui import QAction, QDesktopServices
from PySide6.QtWidgets import (QApplication, QButtonGroup, QCheckBox, QComboBox, QFileDialog, QFrame,
                               QGridLayout, QHBoxLayout, QLabel, QMainWindow, QMessageBox,
                               QProgressBar, QPushButton, QRadioButton, QScrollArea,
                               QStackedWidget, QVBoxLayout, QWidget)

from .. import APP_NAME, __version__
from ..core.adb import Adb, DeviceEntry
from ..core.checks import ScanOptions, checks_for
from ..core.models import CheckResult, ScanResult
from ..core.paths import app_data_dir, logs_dir
from ..core.runner import ScanWorker
from ..report.html_report import write_html
from .adb_setup import browse_for_adb, ensure_adb
from .category_card import CategoryCard
from .connect_guide import ConnectGuide
from .device_monitor import DeviceMonitor
from .results_view import ResultsView

log = logging.getLogger(__name__)

PAGE_CONNECT, PAGE_SCAN, PAGE_RESULTS = 0, 1, 2


class MainWindow(QMainWindow):
    def __init__(self, debug: bool = False):
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} {__version__}")
        self.resize(1100, 760)
        self.debug = debug
        self.adb: Adb | None = None
        self.monitor: DeviceMonitor | None = None
        self.devices: list[DeviceEntry] = []
        self.scan_thread: QThread | None = None
        self.worker: ScanWorker | None = None
        self.last_scan: ScanResult | None = None
        self.cards: dict[str, CategoryCard] = {}

        root = QWidget()
        root.setObjectName("page")
        v = QVBoxLayout(root)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        v.addWidget(self._build_header())
        self.stack = QStackedWidget()
        self.connect_page = ConnectGuide()
        self.connect_page.retry.connect(self._retry)
        self.connect_page.open_scan.connect(self.open_scan)
        self.scan_page = self._build_scan_page()
        self.results_page = ResultsView()
        self.results_page.back.connect(self._back_to_scan)
        self.results_page.export_html.connect(self.export_html)
        self.results_page.export_pdf.connect(self.export_pdf)
        self.results_page.compare.connect(self.compare_scans)
        self.results_page.save_scan.connect(self.save_scan)
        self.results_page.open_scan.connect(self.open_scan)
        self.results_page.liquid_checklist.connect(self.liquid_checklist)
        self.results_page.hardware_tests.connect(self.hardware_tests)
        for p in (self.connect_page, self.scan_page, self.results_page):
            self.stack.addWidget(p)
        v.addWidget(self.stack, 1)
        self.setCentralWidget(root)
        self._build_menu()
        self.statusBar().showMessage("Starting…")

    # ------------------------------------------------------------------ UI
    def _build_header(self) -> QWidget:
        h = QFrame()
        h.setObjectName("header")
        lay = QHBoxLayout(h)
        lay.setContentsMargins(18, 9, 18, 9)
        title = QLabel(APP_NAME)
        title.setObjectName("brand")
        ver = QLabel(__version__)
        ver.setStyleSheet("color: #8b8f93; font-size: 11px;")
        lay.addWidget(title)
        lay.addWidget(ver)
        lay.addStretch(1)
        self.dot = QLabel("■")
        self.dot.setStyleSheet("color: #6c6f73; font-size: 11px;")
        self.device_label = QLabel("No device")
        self.device_combo = QComboBox()
        self.device_combo.setMinimumWidth(260)
        self.device_combo.setVisible(False)
        self.device_combo.currentIndexChanged.connect(self._on_device_selected)
        lay.addWidget(self.dot)
        lay.addWidget(self.device_label)
        lay.addWidget(self.device_combo)
        return h

    def _build_scan_page(self) -> QWidget:
        page = QWidget()
        page.setObjectName("page")
        lay = QVBoxLayout(page)
        lay.setContentsMargins(28, 22, 28, 18)
        lay.setSpacing(10)
        eyebrow = QLabel("SCAN")
        eyebrow.setObjectName("eyebrow")
        lay.addWidget(eyebrow)
        self.scan_title = QLabel("Ready to scan")
        self.scan_title.setObjectName("h1")
        lay.addWidget(self.scan_title)
        sub = QLabel("Read-only: nothing on the phone is changed. Keep it connected and unlocked.")
        sub.setObjectName("muted")
        lay.addWidget(sub)

        opts = QFrame()
        opts.setObjectName("panel")
        ol = QGridLayout(opts)
        ol.setContentsMargins(16, 12, 16, 12)
        ol.setHorizontalSpacing(22)
        ol.setVerticalSpacing(8)
        self.quick_rb = QRadioButton("Quick scan")
        self.full_rb = QRadioButton("Full scan")
        self.quick_rb.setChecked(True)
        grp = QButtonGroup(self)
        grp.addButton(self.quick_rb)
        grp.addButton(self.full_rb)
        for r, text in ((0, "TYPE"), (1, "INCLUDE")):
            lbl = QLabel(text)
            lbl.setObjectName("eyebrow")
            ol.addWidget(lbl, r, 0)
        ol.addWidget(self.quick_rb, 0, 1)
        ol.addWidget(self.full_rb, 0, 2)
        self.extra_boxes = {}
        for i, (key, label) in enumerate((
            ("hardware", "Hardware tests"), ("security", "Security checks"),
            ("charging", "Charging test"), ("liquid", "Liquid check"),
            ("root", "Root extras (requires root)"),
        )):
            cb = QCheckBox(label)
            if key == "hardware":
                cb.setToolTip("After the scan, guide you through touchscreen, display, speaker, microphone, "
                              "camera, button, fingerprint and charging-port tests")
            elif key == "liquid":
                cb.setChecked(True)
                cb.setToolTip("Look for signs of liquid exposure. A manual checklist is available on the "
                              "results page.")
            elif key == "security":
                cb.setChecked(True)
                cb.setToolTip("Patch level, SELinux, encryption, unknown sources, Play Protect, risky apps")
            elif key == "root":
                cb.setToolTip("Only runs on a rooted phone. Accept the root prompt on the phone. Read-only.")
            else:
                cb.setEnabled(False)
                cb.setToolTip("Not built yet")
            self.extra_boxes[key] = cb
            ol.addWidget(cb, 1 + i // 3, 1 + i % 3)
        self.debug_cb = QCheckBox("Debug: save raw command outputs")
        self.debug_cb.setChecked(self.debug)
        ol.addWidget(self.debug_cb, 3, 1, 1, 2)
        ol.setColumnStretch(4, 1)
        lay.addWidget(opts)

        row = QHBoxLayout()
        self.scan_btn = QPushButton("Scan phone")
        self.scan_btn.setObjectName("primary")
        self.scan_btn.clicked.connect(self.start_scan)
        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.setVisible(False)
        self.cancel_btn.clicked.connect(self.cancel_scan)
        self.view_btn = QPushButton("View results")
        self.view_btn.setVisible(False)
        self.view_btn.clicked.connect(lambda: self.stack.setCurrentIndex(PAGE_RESULTS))
        row.addWidget(self.scan_btn)
        row.addWidget(self.cancel_btn)
        row.addWidget(self.view_btn)
        row.addStretch(1)
        lay.addLayout(row)

        self.progress = QProgressBar()
        self.progress.setVisible(False)
        self.progress_label = QLabel("")
        self.progress_label.setObjectName("muted")
        lay.addWidget(self.progress)
        lay.addWidget(self.progress_label)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        holder = QWidget()
        holder.setObjectName("page")
        self.card_grid = QGridLayout(holder)
        self.card_grid.setHorizontalSpacing(10)
        self.card_grid.setVerticalSpacing(8)
        self.card_grid.setAlignment(Qt.AlignTop)
        self.card_grid.setColumnStretch(0, 1)
        self.card_grid.setColumnStretch(1, 1)
        scroll.setWidget(holder)
        lay.addWidget(scroll, 1)
        return page

    def _build_menu(self) -> None:
        m = self.menuBar().addMenu("&File")
        for text, fn in (("Open scan…", self.open_scan), ("Save scan…", self.save_scan),
                         ("Export HTML report…", self.export_html), ("Export PDF report…", self.export_pdf),
                         ("Compare with a saved scan…", self.compare_scans), (None, None),
                         ("Choose adb…", self.choose_adb), (None, None), ("Quit", self.close)):
            if text is None:
                m.addSeparator()
                continue
            a = QAction(text, self)
            a.triggered.connect(fn)
            m.addAction(a)
        h = self.menuBar().addMenu("&Help")
        a = QAction("How to connect a phone", self)
        a.triggered.connect(lambda: self.stack.setCurrentIndex(PAGE_CONNECT))
        h.addAction(a)
        a = QAction("Open log folder", self)
        a.triggered.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(logs_dir()))))
        h.addAction(a)
        a = QAction("Open data folder", self)
        a.triggered.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(app_data_dir()))))
        h.addAction(a)

    # ------------------------------------------------------------------ ADB / devices
    def start(self) -> None:
        """Called after the window is shown: locate adb (may ask) and begin polling."""
        path = ensure_adb(self)
        if not path:
            self.connect_page.set_status(
                "ADB (Android platform-tools) is not available. Use File > Choose adb…, "
                "or restart PhoneDoctor to download it.", "#a3261f")
            self.statusBar().showMessage("adb not found")
            return
        self._use_adb(path)

    def _use_adb(self, path: Path) -> None:
        if self.monitor:
            self.monitor.stop()
        self.adb = Adb(path)
        self.statusBar().showMessage(f"adb: {path}  ({self.adb.version()})")
        self.monitor = DeviceMonitor(self.adb)
        self.monitor.devices_changed.connect(self._on_devices)
        self.monitor.adb_error.connect(lambda e: self.connect_page.set_status(f"ADB error: {e}", "#a3261f"))
        self.monitor.start()

    def choose_adb(self) -> None:
        p = browse_for_adb(self)
        if p:
            self._use_adb(p)

    def _retry(self) -> None:
        if not self.adb:
            self.start()
        elif self.monitor:
            self.monitor.poll_now()

    def _on_devices(self, devs: list[DeviceEntry]) -> None:
        self.devices = devs
        current = self.device_combo.currentData()
        self.device_combo.blockSignals(True)
        self.device_combo.clear()
        for d in devs:
            self.device_combo.addItem(d.describe(), d.serial)
        idx = self.device_combo.findData(current)
        if idx < 0:
            ready = [i for i, d in enumerate(devs) if d.ready]
            idx = ready[0] if ready else 0
        self.device_combo.setCurrentIndex(idx)
        self.device_combo.blockSignals(False)
        self.device_combo.setVisible(len(devs) > 1)
        self._on_device_selected()

    def selected_device(self) -> DeviceEntry | None:
        serial = self.device_combo.currentData()
        return next((d for d in self.devices if d.serial == serial), None)

    def _on_device_selected(self, *_):
        d = self.selected_device()
        scanning = self.worker is not None
        if d is None:
            self.dot.setStyleSheet("color: #6c6f73; font-size: 11px;")
            self.device_label.setText("No device")
            self.connect_page.set_status("No phone detected. Follow the steps below.")
            if not scanning and self.stack.currentIndex() != PAGE_RESULTS:
                self.stack.setCurrentIndex(PAGE_CONNECT)
            self.scan_btn.setEnabled(False)
            return
        color = "#5fae78" if d.ready else "#d39a3a"
        self.dot.setStyleSheet(f"color: {color}; font-size: 11px;")
        self.device_label.setText(d.describe() if len(self.devices) == 1 else f"{len(self.devices)} devices")
        if d.ready:
            self.scan_title.setText(f"Ready to scan {d.model or d.serial}")
            self.scan_btn.setEnabled(not scanning)
            if self.stack.currentIndex() == PAGE_CONNECT:
                self.stack.setCurrentIndex(PAGE_SCAN)
        else:
            msg = {
                "unauthorized": "Unlock the phone and tap “Allow” on the “Allow USB debugging?” prompt. "
                                "Tick “Always allow from this computer”.",
                "offline": "The phone is offline. Unplug and replug the cable, or restart USB debugging.",
                "no permissions": "This computer has no permission to access the phone (Linux: add a udev rule).",
            }.get(d.state, f"The phone is in '{d.state}' mode. Boot it normally to scan.")
            self.connect_page.set_status(msg, "#9a5b00")
            self.scan_btn.setEnabled(False)
            if not scanning and self.stack.currentIndex() == PAGE_SCAN:
                self.stack.setCurrentIndex(PAGE_CONNECT)

    # ------------------------------------------------------------------ scanning
    def start_scan(self) -> None:
        d = self.selected_device()
        if not (self.adb and d and d.ready):
            QMessageBox.warning(self, APP_NAME, "No authorised phone is connected.")
            return
        options = ScanOptions(full=self.full_rb.isChecked(), debug=self.debug_cb.isChecked(),
                              security=self.extra_boxes["security"].isChecked(),
                              liquid=self.extra_boxes["liquid"].isChecked(),
                              root_extras=self.extra_boxes["root"].isChecked())
        checks = checks_for(options)
        self.scan_checks = checks
        while self.card_grid.count():
            w = self.card_grid.takeAt(0).widget()
            if w:
                w.deleteLater()
        self.cards = {}
        for c in checks:
            if c.category not in self.cards:
                card = CategoryCard(c.category)
                i = len(self.cards)
                self.card_grid.addWidget(card, i // 2, i % 2)
                self.cards[c.category] = card
        self.progress.setRange(0, len(checks))
        self.progress.setValue(0)
        self.progress.setVisible(True)
        self.scan_btn.setEnabled(False)
        self.cancel_btn.setVisible(True)
        self.view_btn.setVisible(False)

        self.worker = ScanWorker(self.adb.device(d.serial), options)
        self.scan_thread = QThread(self)
        self.worker.moveToThread(self.scan_thread)
        self.scan_thread.started.connect(self.worker.run)
        self.worker.progress.connect(self._on_progress)
        self.worker.result.connect(self._on_result)
        self.worker.finished.connect(self._on_finished)
        self.worker.failed.connect(self._on_failed)
        self.scan_thread.start()
        log.info("Scan started on %s (%s)", d.serial, options.to_dict())

    def cancel_scan(self) -> None:
        if self.worker:
            self.worker.cancel()
            self.progress_label.setText("Cancelling after the current check…")

    def _on_progress(self, done: int, total: int, name: str) -> None:
        self.progress.setValue(done)
        self.progress_label.setText(f"Checking: {name}…" if done < total else "Finishing…")
        # mark the category of the running check
        checks = getattr(self, "scan_checks", [])
        if done < len(checks):
            card = self.cards.get(checks[done].category)
            if card and not card.results:
                card.set_running()

    def _on_result(self, r: CheckResult) -> None:
        card = self.cards.get(r.category)
        if card:
            card.add_result(r)

    def _cleanup_thread(self) -> None:
        if self.scan_thread:
            self.scan_thread.quit()
            self.scan_thread.wait(5000)
        self.scan_thread = None
        self.worker = None
        self.cancel_btn.setVisible(False)
        self._on_device_selected()

    def _on_finished(self, scan: ScanResult) -> None:
        self._cleanup_thread()
        self.last_scan = scan
        self.progress_label.setText(
            "Scan complete." if scan.complete else "Scan incomplete: " + "; ".join(scan.errors))
        self.view_btn.setVisible(True)
        self.results_page.show_scan(scan)
        self.stack.setCurrentIndex(PAGE_RESULTS)
        if scan.complete and self.extra_boxes["hardware"].isChecked():
            self.hardware_tests()
        if not scan.complete:
            QMessageBox.warning(self, APP_NAME,
                                "The scan did not finish:\n" + "\n".join(scan.errors) +
                                "\n\nResults collected so far are shown; checks that did not run are marked.")

    def _on_failed(self, msg: str) -> None:
        self._cleanup_thread()
        self.progress_label.setText(f"Scan failed: {msg}")
        QMessageBox.critical(self, APP_NAME, f"The scan failed:\n{msg}\n\nSee the log (Help > Open log folder).")

    def _back_to_scan(self) -> None:
        d = self.selected_device()
        self.stack.setCurrentIndex(PAGE_SCAN if d and d.ready else PAGE_CONNECT)

    def hardware_tests(self) -> None:
        from ..core.hwtest.results import merge_into_scan
        from .wizards.hardware_dialog import HardwareTestDialog
        d = self.selected_device()
        if not (self.adb and d and d.ready):
            QMessageBox.information(self, APP_NAME, "Connect and authorise the phone first.")
            return
        if not self.last_scan:
            QMessageBox.information(self, APP_NAME, "Run a scan first; the test results are added to it.")
            return
        if self.last_scan.device.get("serial") not in (None, d.serial):
            if QMessageBox.question(self, APP_NAME, "The connected phone is not the one in this scan. "
                                    "Add the test results to this scan anyway?") != QMessageBox.Yes:
                return
        features = None
        try:
            out = self.adb.device(d.serial).shell("pm list features", timeout=30).stdout
            features = {ln.split(":", 1)[1].split("=")[0].strip() for ln in out.splitlines()
                        if ln.startswith("feature:")}
        except Exception:
            log.exception("could not read features")
        dlg = HardwareTestDialog(self.adb, d.serial, features, self)
        dlg.exec()
        if dlg.results:
            merge_into_scan(self.last_scan, dlg.results)
            self.results_page.show_scan(self.last_scan)
            self.statusBar().showMessage(f"{len(dlg.results)} hardware test result(s) added", 10000)

    def liquid_checklist(self) -> None:
        from ..core.checks.liquid import reassess
        from .wizards.liquid_wizard import LiquidWizard
        if not self.last_scan:
            return
        wiz = LiquidWizard(self.last_scan.device.get("brand"), self)
        if wiz.exec() != LiquidWizard.Accepted:
            return
        try:
            reassess(self.last_scan, wiz.answers())
        except ValueError as e:
            QMessageBox.information(self, APP_NAME, str(e))
            return
        self.results_page.show_scan(self.last_scan)
        risk = next(r for r in self.last_scan.results if r.id == "liquid.risk")
        self.statusBar().showMessage(f"Liquid exposure risk: {risk.value} (checklist added)", 10000)

    # ------------------------------------------------------------------ files
    def _default_name(self, ext: str) -> str:
        s = self.last_scan
        name = (s.device_name() if s else "phone").replace(" ", "_")
        name = "".join(c for c in name if c.isalnum() or c in "_-")
        return str(Path.home() / f"PhoneDoctor_{name}_{datetime.now():%Y%m%d-%H%M}.{ext}")

    def export_html(self) -> None:
        if not self.last_scan:
            QMessageBox.information(self, APP_NAME, "Run or open a scan first.")
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export HTML report", self._default_name("html"),
                                              "HTML report (*.html)")
        if not path:
            return
        try:
            write_html(self.last_scan, path)
        except Exception as e:
            log.exception("HTML export failed")
            QMessageBox.critical(self, APP_NAME, f"Could not write the report:\n{e}")
            return
        if QMessageBox.question(self, APP_NAME, f"Report saved to\n{path}\n\nOpen it now?") == QMessageBox.Yes:
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    def compare_scans(self) -> None:
        from ..core.compare import compare
        from .wizards.compare_dialog import CompareDialog
        if not self.last_scan:
            QMessageBox.information(self, APP_NAME, "Run or open a scan first, then compare it with a saved one.")
            return
        path, _ = QFileDialog.getOpenFileName(self, "Choose an earlier scan to compare with", str(Path.home()),
                                              "PhoneDoctor scan (*.json)")
        if not path:
            return
        try:
            other = ScanResult.load(path)
        except Exception as e:
            QMessageBox.critical(self, APP_NAME, f"Could not open this file:\n{e}")
            return
        CompareDialog(compare(other, self.last_scan), self).exec()

    def export_pdf(self) -> None:
        from ..report.pdf_report import write_pdf
        if not self.last_scan:
            QMessageBox.information(self, APP_NAME, "Run or open a scan first.")
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export PDF report", self._default_name("pdf"),
                                              "PDF (*.pdf)")
        if not path:
            return
        self.statusBar().showMessage("Writing PDF…")
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            write_pdf(self.last_scan, path)
        except Exception as e:
            log.exception("PDF export failed")
            QMessageBox.critical(self, APP_NAME, f"Could not write the PDF:\n{e}")
            return
        finally:
            QApplication.restoreOverrideCursor()
            self.statusBar().clearMessage()
        if QMessageBox.question(self, APP_NAME, f"PDF saved to\n{path}\n\nOpen it now?") == QMessageBox.Yes:
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    def save_scan(self) -> None:
        if not self.last_scan:
            QMessageBox.information(self, APP_NAME, "Run or open a scan first.")
            return
        path, _ = QFileDialog.getSaveFileName(self, "Save scan", self._default_name("json"),
                                              "PhoneDoctor scan (*.json)")
        if path:
            try:
                self.last_scan.save(path)
                self.statusBar().showMessage(f"Scan saved to {path}", 8000)
            except OSError as e:
                QMessageBox.critical(self, APP_NAME, f"Could not save:\n{e}")

    def open_scan(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Open scan", str(Path.home()), "PhoneDoctor scan (*.json)")
        if not path:
            return
        try:
            scan = ScanResult.load(path)
        except Exception as e:
            QMessageBox.critical(self, APP_NAME, f"Could not open this file:\n{e}")
            return
        self.last_scan = scan
        self.results_page.show_scan(scan)
        self.stack.setCurrentIndex(PAGE_RESULTS)

    # ------------------------------------------------------------------ shutdown
    def closeEvent(self, event) -> None:
        if self.worker:
            self.worker.cancel()
        if self.scan_thread:
            self.scan_thread.quit()
            self.scan_thread.wait(3000)
        if self.monitor:
            self.monitor.stop()
        super().closeEvent(event)

