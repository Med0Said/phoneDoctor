"""Results page: score summary, issues sorted by severity, all checks, raw data."""
from __future__ import annotations

import json

from PySide6.QtCore import QByteArray, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont
from PySide6.QtSvgWidgets import QSvgWidget
from PySide6.QtWidgets import (QFrame, QGridLayout, QHBoxLayout, QLabel, QListWidget,
                               QListWidgetItem, QPlainTextEdit, QPushButton, QSplitter,
                               QTabWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from ..core.categories import category_title
from ..core.models import CheckResult, ScanResult, SEVERITY, Status
from ..core.scoring import issues, score_label
from ..report import svg_chart
from .style import STATUS_COLOR, STATUS_TEXT


def _status_item(item: QTreeWidgetItem, col: int, status: Status) -> None:
    item.setText(col, STATUS_TEXT[status])
    item.setForeground(col, QBrush(QColor(STATUS_COLOR[status])))
    f = QFont()
    f.setBold(True)
    item.setFont(col, f)


def _add_result_children(item: QTreeWidgetItem, r: CheckResult) -> None:
    if r.recommendation:
        QTreeWidgetItem(item, ["", "What to do", r.recommendation])
    if r.details:
        QTreeWidgetItem(item, ["", "Details", r.details])
    if r.requires_root:
        QTreeWidgetItem(item, ["", "Note", "Requires root"])
    for m in r.metrics:
        txt = m.display()
        if m.normal:
            txt += f"   (normal: {m.normal})"
        if m.source:
            txt += f"   [{m.source}]"
        QTreeWidgetItem(item, ["", m.label, txt])


def _make_tree(headers: list[str]) -> QTreeWidget:
    t = QTreeWidget()
    t.setHeaderLabels(headers)
    t.setAlternatingRowColors(False)
    t.setWordWrap(True)
    t.setUniformRowHeights(False)
    return t


class ResultsView(QWidget):
    back = Signal()
    export_html = Signal()
    export_pdf = Signal()
    save_scan = Signal()
    open_scan = Signal()
    compare = Signal()
    liquid_checklist = Signal()
    hardware_tests = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("page")
        self.scan: ScanResult | None = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 14, 20, 14)

        bar = QHBoxLayout()
        self.back_btn = QPushButton("← New scan")
        self.back_btn.clicked.connect(self.back)
        bar.addWidget(self.back_btn)
        bar.addStretch(1)
        for text, sig, enabled, tip in (
            ("Export HTML", self.export_html, True, "Save a self-contained HTML report"),
            ("Export PDF", self.export_pdf, False, "Coming in a later stage"),
            ("Save scan (JSON)", self.save_scan, True, "Save all results and raw data"),
            ("Hardware tests…", self.hardware_tests, True,
             "Touchscreen, display, speaker, microphone, cameras, buttons, fingerprint, charging port"),
            ("Liquid checklist…", self.liquid_checklist, True,
             "Check the liquid indicator sticker and answer a few questions"),
            ("Open scan…", self.open_scan, True, "Open a previously saved scan"),
            ("Compare…", self.compare, False, "Coming in a later stage"),
        ):
            b = QPushButton(text)
            b.setEnabled(enabled)
            b.setToolTip(tip)
            b.clicked.connect(sig)
            bar.addWidget(b)
            if text.startswith("Liquid"):
                self.liquid_btn = b
        lay.addLayout(bar)

        self.tabs = QTabWidget()
        lay.addWidget(self.tabs, 1)

        # --- Summary tab
        summary = QWidget()
        s_lay = QVBoxLayout(summary)
        top = QHBoxLayout()
        self.gauge = QSvgWidget()
        self.gauge.setFixedSize(170, 170)
        top.addWidget(self.gauge)
        info = QVBoxLayout()
        self.device_label = QLabel()
        self.device_label.setObjectName("h1")
        self.score_text = QLabel()
        self.score_text.setObjectName("h2")
        self.meta_label = QLabel()
        self.meta_label.setObjectName("muted")
        self.meta_label.setWordWrap(True)
        info.addWidget(self.device_label)
        info.addWidget(self.score_text)
        info.addWidget(self.meta_label)
        info.addStretch(1)
        top.addLayout(info, 1)
        s_lay.addLayout(top)
        self.cat_grid = QGridLayout()
        s_lay.addLayout(self.cat_grid)
        lbl = QLabel("Issues (most severe first) – click to expand")
        lbl.setObjectName("h2")
        s_lay.addWidget(lbl)
        self.issue_tree = _make_tree(["Status", "Check", "Result"])
        s_lay.addWidget(self.issue_tree, 1)
        self.tabs.addTab(summary, "Summary")

        # --- All checks tab
        self.all_tree = _make_tree(["Status", "Check", "Result"])
        self.tabs.addTab(self.all_tree, "All checks")

        # --- Raw data tab
        raw = QSplitter()
        self.raw_list = QListWidget()
        self.raw_text = QPlainTextEdit()
        self.raw_text.setReadOnly(True)
        self.raw_text.setFont(QFont("Consolas", 9))
        self.raw_list.currentItemChanged.connect(self._show_raw)
        raw.addWidget(self.raw_list)
        raw.addWidget(self.raw_text)
        raw.setSizes([260, 800])
        self.tabs.addTab(raw, "Raw data")

    # ------------------------------------------------------------------
    def show_scan(self, scan: ScanResult) -> None:
        self.scan = scan
        self.liquid_btn.setEnabled(any(r.id == "liquid.risk" for r in scan.results))
        self.gauge.load(QByteArray(svg_chart.gauge(scan.overall_score, 170, score_label(scan.overall_score)).encode()))
        self.device_label.setText(scan.device_name())
        score = "?" if scan.overall_score is None else scan.overall_score
        self.score_text.setText(f"Overall health: {score}/100 – {score_label(scan.overall_score)}")
        meta = [f"Scanned {scan.finished_at or scan.started_at}",
                f"{round(scan.overall_coverage * 100)}% of scored checks could be read"]
        if scan.device.get("android"):
            meta.insert(0, f"Android {scan.device['android']} · patch {scan.device.get('security_patch', '?')}")
        if not scan.complete:
            meta.append("INCOMPLETE: " + "; ".join(scan.errors))
        self.meta_label.setText("\n".join(meta))

        while self.cat_grid.count():
            w = self.cat_grid.takeAt(0).widget()
            if w:
                w.deleteLater()
        for i, cs in enumerate(scan.category_scores):
            card = QFrame()
            card.setObjectName("card")
            card.setStyleSheet(f"QFrame#card {{ background:#fff; border:1px solid #e3e6ea; "
                               f"border-left:6px solid {STATUS_COLOR[cs.worst]}; border-radius:10px; border-top-left-radius:0; border-bottom-left-radius:0; }}")
            cl = QVBoxLayout(card)
            t = QLabel(cs.title)
            t.setObjectName("h2")
            unk = cs.counts.get("UNKNOWN", 0)
            sc = QLabel(("–" if cs.score is None else str(cs.score)) + f"   {STATUS_TEXT[cs.worst]}"
                        + (f"  ({unk} not readable)" if unk and cs.worst != Status.UNKNOWN else ""))
            sc.setStyleSheet(f"font-size: 18px; font-weight: 700; color: {STATUS_COLOR[cs.worst]};")
            cl.addWidget(t)
            cl.addWidget(sc)
            self.cat_grid.addWidget(card, i // 4, i % 4)

        self.issue_tree.clear()
        bad = issues(scan)
        if not bad:
            it = QTreeWidgetItem(self.issue_tree, ["", "No problems found",
                                                   "in the checks that could be read (Unknown checks are not counted as passed)."])
        for r in bad:
            it = QTreeWidgetItem(self.issue_tree, ["", f"{category_title(r.category)} – {r.title}", str(r.value or "")])
            _status_item(it, 0, r.status)
            _add_result_children(it, r)
        for col, w in ((0, 90), (1, 280)):
            self.issue_tree.setColumnWidth(col, w)

        self.all_tree.clear()
        cats: dict[str, QTreeWidgetItem] = {}
        for cs in scan.category_scores:
            ci = QTreeWidgetItem(self.all_tree, ["", cs.title, "" if cs.score is None else f"score {cs.score}/100"])
            _status_item(ci, 0, cs.worst)
            ci.setExpanded(True)
            cats[cs.category] = ci
        for r in sorted(scan.results, key=lambda r: -SEVERITY[r.status]):
            parent = cats.get(r.category)
            if parent is None:
                continue
            it = QTreeWidgetItem(parent, ["", r.title, "not available" if r.value is None else str(r.value)])
            _status_item(it, 0, r.status)
            _add_result_children(it, r)
        for col, w in ((0, 90), (1, 280)):
            self.all_tree.setColumnWidth(col, w)

        self.raw_list.clear()
        seen: set[tuple] = set()
        for r in scan.results:
            key = (r.id.split(".")[0], tuple(r.raw_data))
            if r.raw_data and key not in seen:
                seen.add(key)
                item = QListWidgetItem(f"{category_title(r.category)} ({len(r.raw_data)} commands)")
                item.setData(Qt.UserRole, r)
                self.raw_list.addItem(item)
        meta_item = QListWidgetItem("Scan metadata (JSON)")
        meta_item.setData(Qt.UserRole, None)
        self.raw_list.addItem(meta_item)
        self.raw_text.clear()
        self.tabs.setCurrentIndex(0)

    def _show_raw(self, item: QListWidgetItem | None, _prev=None) -> None:
        if item is None:
            return
        r: CheckResult | None = item.data(Qt.UserRole)
        if r is None and self.scan:
            d = self.scan.to_dict()
            d.pop("results", None)
            self.raw_text.setPlainText(json.dumps(d, indent=2, ensure_ascii=False, default=str))
            return
        parts = [f"$ {cmd}\n{out}" for cmd, out in r.raw_data.items()]
        self.raw_text.setPlainText("\n\n".join(parts))
