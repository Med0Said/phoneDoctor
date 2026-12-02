"""Show what changed between an earlier scan and the current one."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QBrush, QColor, QDesktopServices
from PySide6.QtWidgets import (QDialog, QFileDialog, QHBoxLayout, QLabel, QMessageBox, QPushButton,
                               QTreeWidget, QTreeWidgetItem, QVBoxLayout)

from ...core.categories import category_title
from ...core.compare import BETTER, CHANGED, GONE, NEW, WORSE, Comparison
from ...report.html_report import render_compare

KIND_COLOR = {BETTER: "#2d6a3e", WORSE: "#a3261f", NEW: "#9a5b00", CHANGED: "#6c6f73", GONE: "#9b9ea2"}


class CompareDialog(QDialog):
    def __init__(self, cmp: Comparison, parent=None):
        super().__init__(parent)
        self.cmp = cmp
        self.setWindowTitle("Compare scans")
        self.resize(940, 560)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 14)
        eyebrow = QLabel("COMPARISON")
        eyebrow.setObjectName("eyebrow")
        title = QLabel(cmp.new.device_name())
        title.setObjectName("h1")
        lay.addWidget(eyebrow)
        lay.addWidget(title)
        if not cmp.same_device:
            warn = QLabel("These scans come from different phones; differences may not mean anything changed.")
            warn.setStyleSheet("color: #9a5b00;")
            lay.addWidget(warn)

        row = QHBoxLayout()
        row.setSpacing(36)

        def block(caption: str, value: str, color: str = "#1b1d1f") -> None:
            col = QVBoxLayout()
            col.setSpacing(0)
            c = QLabel(caption.upper())
            c.setObjectName("eyebrow")
            v = QLabel(value)
            v.setObjectName("mono")
            v.setStyleSheet(f"font-size: 30px; font-weight: 600; color: {color};")
            col.addWidget(c)
            col.addWidget(v)
            col.addStretch(1)
            row.addLayout(col)

        o, n = cmp.old, cmp.new
        block(f"Earlier · {(o.started_at or o.finished_at)[:10]}", str(o.overall_score if o.overall_score is not None else "–"))
        block(f"Now · {(n.started_at or n.finished_at)[:10]}", str(n.overall_score if n.overall_score is not None else "–"))
        d = cmp.score_delta
        if d is not None:
            block("Change", f"{d:+d}", KIND_COLOR[BETTER if d > 0 else WORSE if d < 0 else CHANGED])
        counts = cmp.counts()
        summary = QLabel("   ".join(f"{counts.get(k, 0)} {k}" for k in (WORSE, NEW, BETTER, CHANGED)))
        summary.setObjectName("muted")
        row.addStretch(1)
        row.addWidget(summary, 0, Qt.AlignBottom)
        lay.addLayout(row)

        tree = QTreeWidget()
        tree.setHeaderLabels(["Change", "Area", "Item", "Earlier", "Now", "Note"])
        tree.setRootIsDecorated(False)
        for c in cmp.changes:
            it = QTreeWidgetItem(tree, [c.kind.upper(), category_title(c.category), c.title, c.before, c.after, c.note])
            it.setForeground(0, QBrush(QColor(KIND_COLOR[c.kind])))
        if not cmp.changes:
            QTreeWidgetItem(tree, ["", "", "Nothing changed between these scans.", "", "", ""])
        for i, w in enumerate((80, 120, 220, 170, 170)):
            tree.setColumnWidth(i, w)
        lay.addWidget(tree, 1)

        bottom = QHBoxLayout()
        bottom.addStretch(1)
        export = QPushButton("Export comparison (HTML)")
        export.clicked.connect(self.export)
        close = QPushButton("Close")
        close.setObjectName("primary")
        close.clicked.connect(self.accept)
        bottom.addWidget(export)
        bottom.addWidget(close)
        lay.addLayout(bottom)

    def export(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Export comparison", str(Path.home() / "PhoneDoctor_comparison.html"),
                                              "HTML (*.html)")
        if not path:
            return
        Path(path).write_text(render_compare(self.cmp), encoding="utf-8")
        if QMessageBox.question(self, "PhoneDoctor", f"Saved to\n{path}\n\nOpen it now?") == QMessageBox.Yes:
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))
