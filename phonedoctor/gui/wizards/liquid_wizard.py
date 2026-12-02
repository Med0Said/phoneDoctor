"""Manual liquid-exposure checklist. Answers are marked 'user-reported' and
feed the same risk score as the automatic evidence."""
from __future__ import annotations

from PySide6.QtWidgets import (QButtonGroup, QGridLayout, QLabel, QRadioButton, QVBoxLayout, QWizard,
                               QWizardPage)

from ...core.liquid import LCI_COLOURS, LIMITATION, QUESTIONS, lci_guide


def _wrap(text: str, muted: bool = False) -> QLabel:
    lbl = QLabel(text)
    lbl.setWordWrap(True)
    if muted:
        lbl.setStyleSheet("color: #5b6470;")
    return lbl


class LciPage(QWizardPage):
    def __init__(self, brand: str | None):
        super().__init__()
        self.setTitle("1. Liquid contact indicator")
        self.setSubTitle("A small sticker inside the phone changes colour permanently when it touches liquid.")
        lay = QVBoxLayout(self)
        lay.addWidget(_wrap(f"<b>Where to look ({brand or 'your phone'}):</b> {lci_guide(brand)}"))
        lay.addWidget(_wrap(f"<b>What it means:</b> {LCI_COLOURS}"))
        lay.addWidget(_wrap("Use a torch. Do not poke the sticker. Put the SIM tray back afterwards.", True))
        self.group = QButtonGroup(self)
        self.options = {}
        for key, text in (("white", "White or silver"), ("red", "Red or pink"),
                          ("not_found", "I could not find it / did not check")):
            rb = QRadioButton(text)
            self.group.addButton(rb)
            self.options[key] = rb
            lay.addWidget(rb)
        self.options["not_found"].setChecked(True)
        lay.addStretch(1)

    def value(self) -> str:
        return next(k for k, rb in self.options.items() if rb.isChecked())


class QuestionsPage(QWizardPage):
    def __init__(self):
        super().__init__()
        self.setTitle("2. What you can see and hear")
        self.setSubTitle("Answer what you know. 'Not sure' does not count either way.")
        grid = QGridLayout(self)
        self.groups: dict[str, dict[str, QRadioButton]] = {}
        for row, (key, question, _s, _l) in enumerate(QUESTIONS):
            grid.addWidget(_wrap(question), row, 0)
            g = QButtonGroup(self)
            buttons = {}
            for col, (val, text) in enumerate((("yes", "Yes"), ("no", "No"), ("unsure", "Not sure")), start=1):
                rb = QRadioButton(text)
                g.addButton(rb)
                grid.addWidget(rb, row, col)
                buttons[val] = rb
            buttons["unsure"].setChecked(True)
            self.groups[key] = buttons
        grid.setColumnStretch(0, 1)

    def values(self) -> dict[str, bool | None]:
        out = {}
        for key, b in self.groups.items():
            out[key] = True if b["yes"].isChecked() else False if b["no"].isChecked() else None
        return out


class DonePage(QWizardPage):
    def __init__(self):
        super().__init__()
        self.setTitle("3. Done")
        lay = QVBoxLayout(self)
        lay.addWidget(_wrap("Your answers are added to the liquid exposure assessment and marked "
                            "<b>user-reported</b> in the report."))
        lay.addWidget(_wrap(LIMITATION, True))


class LiquidWizard(QWizard):
    def __init__(self, brand: str | None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Liquid exposure checklist")
        self.setWizardStyle(QWizard.ModernStyle)
        self.resize(640, 460)
        self.lci = LciPage(brand)
        self.questions = QuestionsPage()
        self.addPage(self.lci)
        self.addPage(self.questions)
        self.addPage(DonePage())

    def answers(self) -> dict:
        return {"lci": self.lci.value(), **self.questions.values()}
