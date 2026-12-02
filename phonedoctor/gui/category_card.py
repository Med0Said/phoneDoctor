"""Category row: name, status chip, score and a thin bar. Used live during a
scan and on the results summary."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QProgressBar, QVBoxLayout

from ..core.categories import category_title
from ..core.models import CategoryScore, CheckResult, Status
from ..core.scoring import score_category
from .style import MUTED, STATUS_COLOR, STATUS_TEXT, chip_qss


class CategoryRow(QFrame):
    def __init__(self, cat_id: str, parent=None):
        super().__init__(parent)
        self.cat_id = cat_id
        self.results: list[CheckResult] = []
        self.setObjectName("panel")
        self.setMinimumWidth(300)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 9, 12, 8)
        outer.setSpacing(6)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.name = QLabel(category_title(cat_id))
        self.name.setObjectName("h2")
        self.note = QLabel("")
        self.note.setObjectName("muted")
        self.chip = QLabel("waiting")
        self.chip.setAlignment(Qt.AlignCenter)
        self.score = QLabel("–")
        self.score.setObjectName("mono")
        self.score.setMinimumWidth(30)
        self.score.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.score.setStyleSheet("font-size: 15px; font-weight: 600;")
        row.addWidget(self.name)
        row.addWidget(self.note, 1)
        row.addWidget(self.chip)
        row.addWidget(self.score)
        outer.addLayout(row)
        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.bar.setTextVisible(False)
        outer.addWidget(self.bar)
        self._paint(None, "waiting", None, "")

    def _paint(self, status: Status | None, chip: str, score: int | None, note: str) -> None:
        if status is None:
            self.chip.setStyleSheet(f"color: {MUTED}; font-size: 11px;")
        else:
            self.chip.setStyleSheet(chip_qss(status))
        self.chip.setText(chip.upper() if status else chip)
        self.score.setText("–" if score is None else str(score))
        self.bar.setValue(score or 0)
        color = STATUS_COLOR.get(status, "#c9c6bf") if status else "#c9c6bf"
        self.bar.setStyleSheet(f"QProgressBar::chunk {{ background: {color}; }}")
        self.note.setText(note)

    def set_running(self) -> None:
        self._paint(None, "checking…", None, "")

    def add_result(self, r: CheckResult) -> None:
        self.results.append(r)
        self.show_score(score_category(self.cat_id, self.results))

    def show_score(self, cs: CategoryScore) -> None:
        bad = cs.counts.get("WARNING", 0) + cs.counts.get("CRITICAL", 0)
        unk = cs.counts.get("UNKNOWN", 0)
        notes = []
        if bad:
            notes.append(f"{bad} issue{'s' if bad > 1 else ''}")
        if unk and cs.worst != Status.UNKNOWN:
            notes.append(f"{unk} not readable")
        self._paint(cs.worst, STATUS_TEXT[cs.worst], cs.score, " · ".join(notes))


# Backwards-compatible name used elsewhere
CategoryCard = CategoryRow
