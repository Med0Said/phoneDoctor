"""Live-updating category card shown during a scan."""
from __future__ import annotations

from PySide6.QtWidgets import QFrame, QLabel, QVBoxLayout

from ..core.categories import category_title
from ..core.models import CheckResult, Status
from ..core.scoring import score_category
from .style import STATUS_COLOR, STATUS_TEXT


class CategoryCard(QFrame):
    def __init__(self, cat_id: str, parent=None):
        super().__init__(parent)
        self.cat_id = cat_id
        self.results: list[CheckResult] = []
        self.setObjectName("card")
        self.setMinimumSize(190, 110)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 10, 14, 10)
        self.title = QLabel(category_title(cat_id))
        self.title.setObjectName("h2")
        self.score = QLabel("–")
        self.score.setStyleSheet("font-size: 26px; font-weight: 700;")
        self.state = QLabel("Waiting")
        self.state.setObjectName("muted")
        lay.addWidget(self.title)
        lay.addWidget(self.score)
        lay.addWidget(self.state)
        self._paint(None, "Waiting")

    def _paint(self, status: Status | None, text: str) -> None:
        color = STATUS_COLOR.get(status, "#d5d9de") if status else "#d5d9de"
        self.setStyleSheet(
            f"QFrame#card {{ background: #fff; border: 1px solid #e3e6ea; "
            f"border-left: 6px solid {color}; border-radius: 10px; border-top-left-radius: 0; border-bottom-left-radius: 0; }}")
        self.state.setText(text)

    def set_running(self) -> None:
        self._paint(None, "Checking…")

    def add_result(self, r: CheckResult) -> None:
        self.results.append(r)
        cs = score_category(self.cat_id, self.results)
        self.score.setText("–" if cs.score is None else str(cs.score))
        n_bad = sum(1 for x in self.results if x.status in (Status.WARNING, Status.CRITICAL))
        text = STATUS_TEXT[cs.worst]
        if n_bad:
            text += f" · {n_bad} issue{'s' if n_bad > 1 else ''}"
        n_unknown = sum(1 for x in self.results if x.status == Status.UNKNOWN)
        if n_unknown and cs.worst != Status.UNKNOWN:
            text += f" · {n_unknown} not readable"
        self._paint(cs.worst, text)
