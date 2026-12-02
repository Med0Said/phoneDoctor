"""Results page: score summary, issues sorted by severity, all checks, raw data."""
from __future__ import annotations

import json

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont
from PySide6.QtWidgets import (QFrame, QGridLayout, QHBoxLayout, QLabel, QListWidget,
                               QListWidgetItem, QPlainTextEdit, QPushButton, QSplitter,
                               QTabWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from ..core.categories import category_title
from ..core.models import CheckResult, ScanResult, SEVERITY, Status
from ..core.scoring import issues, score_label
from .category_card import CategoryRow
from .style import STATUS_COLOR, STATUS_TEXT


def _status_item(item: QTreeWidgetItem, col: int, status: Status) -> None:
    item.setText(col, STATUS_TEXT[status].upper())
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
        bar.setSpacing(6)
        self.back_btn = QPushButton("← New scan")
        self.back_btn.setObjectName("quiet")
        self.back_btn.clicked.connect(self.back)
        bar.addWidget(self.back_btn)
        bar.addSpacing(12)

        def add(text, sig, tip, obj=None):
            btn = QPushButton(text)
            btn.setToolTip(tip)
            if obj:
                btn.setObjectName(obj)
            btn.clicked.connect(sig)
            bar.addWidget(btn)
            return btn

        self.hw_btn = add("Hardware tests…", self.hardware_tests,
                          "Touchscreen, display, speaker, microphone, cameras, buttons, fingerprint, charging port")
        self.liquid_btn = add("Liquid checklist…", self.liquid_checklist,
                              "Check the liquid indicator sticker and answer a few questions")
        bar.addStretch(1)
        add("Compare…", self.compare, "Compare with a previously saved scan of this phone")
        add("Open…", self.open_scan, "Open a previously saved scan")
        add("Save scan", self.save_scan, "Save all results and raw data as JSON")
        add("Export PDF", self.export_pdf, "Print the report to a PDF file")
        add("Export HTML", self.export_html, "Save a self-contained HTML report", "primary")
        lay.addLayout(bar)

        self.tabs = QTabWidget()
        lay.addWidget(self.tabs, 1)

        # --- Summary tab
        summary = QWidget()
        s_lay = QVBoxLayout(summary)
        s_lay.setContentsMargins(16, 14, 16, 12)
        s_lay.setSpacing(12)
        top = QHBoxLayout()
        top.setSpacing(28)
        score_col = QVBoxLayout()
        score_col.setSpacing(0)
        eyebrow = QLabel("OVERALL HEALTH")
        eyebrow.setObjectName("eyebrow")
        num_row = QHBoxLayout()
        num_row.setSpacing(4)
        self.big_score = QLabel("–")
        self.big_score.setObjectName("bignum")
        of = QLabel("/100")
        of.setObjectName("muted")
        of.setAlignment(Qt.AlignBottom)
        of.setStyleSheet("padding-bottom: 10px;")
        num_row.addWidget(self.big_score)
        num_row.addWidget(of)
        num_row.addStretch(1)
        self.score_word = QLabel()
        self.score_word.setObjectName("h2")
        score_col.addWidget(eyebrow)
        score_col.addLayout(num_row)
        score_col.addWidget(self.score_word)
        top.addLayout(score_col)
        rule = QFrame()
        rule.setFrameShape(QFrame.VLine)
        rule.setStyleSheet("color: #d9d6cf;")
        top.addWidget(rule)
        info = QVBoxLayout()
        info.setSpacing(4)
        dev_eyebrow = QLabel("DEVICE")
        dev_eyebrow.setObjectName("eyebrow")
        self.device_label = QLabel()
        self.device_label.setObjectName("h1")
        self.meta_label = QLabel()
        self.meta_label.setObjectName("muted")
        self.meta_label.setWordWrap(True)
        info.addWidget(dev_eyebrow)
        info.addWidget(self.device_label)
        info.addWidget(self.meta_label)
        info.addStretch(1)
        top.addLayout(info, 1)
        counts = QGridLayout()
        counts.setHorizontalSpacing(14)
        counts.setVerticalSpacing(2)
        self.count_labels = {}
        for i, st in enumerate((Status.CRITICAL, Status.WARNING, Status.UNKNOWN)):
            n = QLabel("0")
            n.setObjectName("mono")
            n.setStyleSheet(f"font-size: 22px; font-weight: 600; color: {STATUS_COLOR[st]};")
            n.setAlignment(Qt.AlignRight)
            t = QLabel({Status.CRITICAL: "critical", Status.WARNING: "warning",
                        Status.UNKNOWN: "not readable"}[st])
            t.setObjectName("muted")
            counts.addWidget(n, i, 0)
            counts.addWidget(t, i, 1)
            self.count_labels[st] = n
        top.addLayout(counts)
        s_lay.addLayout(top)
        self.cat_grid = QGridLayout()
        self.cat_grid.setHorizontalSpacing(10)
        self.cat_grid.setVerticalSpacing(8)
        s_lay.addLayout(self.cat_grid)
        lbl = QLabel("ISSUES, MOST SEVERE FIRST")
        lbl.setObjectName("eyebrow")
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
        self.big_score.setText("–" if scan.overall_score is None else str(scan.overall_score))
        self.score_word.setText(score_label(scan.overall_score))
        self.device_label.setText(scan.device_name())
        meta = []
        if scan.device.get("android"):
            meta.append(f"Android {scan.device['android']} · security patch {scan.device.get('security_patch', '?')}")
        meta.append(f"Scanned {(scan.finished_at or scan.started_at).replace('T', ' ')[:16]}")
        meta.append(f"{round(scan.overall_coverage * 100)} % of scored checks could be read")
        if not scan.complete:
            meta.append("INCOMPLETE: " + "; ".join(scan.errors))
        self.meta_label.setText("\n".join(meta))
        listed = issues(scan)   # same items as the issue list below
        self.count_labels[Status.CRITICAL].setText(str(sum(r.status == Status.CRITICAL for r in listed)))
        self.count_labels[Status.WARNING].setText(str(sum(r.status == Status.WARNING for r in listed)))
        self.count_labels[Status.UNKNOWN].setText(
            str(sum(1 for r in scan.results if r.status == Status.UNKNOWN and r.kind.value != "info")))

        while self.cat_grid.count():
            w = self.cat_grid.takeAt(0).widget()
            if w:
                w.deleteLater()
        for i, cs in enumerate(scan.category_scores):
            row = CategoryRow(cs.category)
            row.show_score(cs)
            self.cat_grid.addWidget(row, i // 2, i % 2)

        self.issue_tree.clear()
        bad = issues(scan)
        if not bad:
            it = QTreeWidgetItem(self.issue_tree, ["", "No problems found",
                                                   "in the checks that could be read (Unknown checks are not counted as passed)."])
        for r in bad:
            it = QTreeWidgetItem(self.issue_tree, ["", f"{category_title(r.category)} – {r.title}", str(r.value or "")])
            _status_item(it, 0, r.status)
            _add_result_children(it, r)
        for col, w in ((0, 112), (1, 300)):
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
        for col, w in ((0, 112), (1, 300)):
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
