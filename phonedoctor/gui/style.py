"""Visual language: a quiet service-bench instrument.

Warm paper background, near-black header band, one deep teal accent, muted
status colours that also survive printing, tabular monospace numbers.
"""
from __future__ import annotations

from ..core.models import Status

PAPER = "#efede8"
SURFACE = "#ffffff"
INK = "#1b1d1f"
MUTED = "#6c6f73"
LINE = "#d9d6cf"
BAND = "#17191b"
BAND_INK = "#ecebe7"
ACCENT = "#1d5c55"
ACCENT_DARK = "#164742"

STATUS_COLOR = {
    Status.OK: "#2d6a3e",
    Status.WARNING: "#9a5b00",
    Status.CRITICAL: "#a3261f",
    Status.UNKNOWN: "#6c6f73",
    Status.SKIPPED: "#9b9ea2",
}
STATUS_TINT = {
    Status.OK: "#e3efe5",
    Status.WARNING: "#f6ead6",
    Status.CRITICAL: "#f5dedc",
    Status.UNKNOWN: "#e8e8e5",
    Status.SKIPPED: "#efefec",
}
STATUS_TEXT = {
    Status.OK: "OK", Status.WARNING: "Warning", Status.CRITICAL: "Critical",
    Status.UNKNOWN: "Unknown", Status.SKIPPED: "Skipped",
}

MONO = '"Cascadia Mono", "Cascadia Code", Consolas, "SF Mono", Menlo, monospace'
SANS = '"Segoe UI Variable Text", "Segoe UI", system-ui, "Helvetica Neue", Arial, sans-serif'

APP_QSS = f"""
* {{ font-family: {SANS}; font-size: 13px; color: {INK}; }}
QMainWindow, QWidget#page, QDialog {{ background: {PAPER}; }}
QFrame#header {{ background: {BAND}; }}
QFrame#header QLabel {{ color: {BAND_INK}; }}
QLabel#brand {{ font-size: 15px; font-weight: 600; letter-spacing: 0.5px; }}
QLabel#h1 {{ font-size: 20px; font-weight: 600; }}
QLabel#h2 {{ font-size: 14px; font-weight: 600; }}
QLabel#eyebrow {{ font-size: 11px; font-weight: 600; color: {MUTED}; letter-spacing: 1px; }}
QLabel#muted {{ color: {MUTED}; }}
QLabel#bignum {{ font-family: {MONO}; font-size: 46px; font-weight: 600; }}
QLabel#mono {{ font-family: {MONO}; }}
QFrame#panel {{ background: {SURFACE}; border: 1px solid {LINE}; border-radius: 4px; }}
QFrame#rule {{ background: {LINE}; max-height: 1px; min-height: 1px; border: none; }}

QPushButton {{ background: {SURFACE}; border: 1px solid {LINE}; border-radius: 3px; padding: 6px 12px; }}
QPushButton:hover {{ border-color: #b9b5ac; background: #faf9f6; }}
QPushButton:pressed {{ background: #ebe8e1; }}
QPushButton:disabled {{ color: #a9aaa6; background: #f4f2ee; }}
QPushButton#primary {{ background: {ACCENT}; color: #ffffff; border: 1px solid {ACCENT_DARK};
                      font-weight: 600; padding: 9px 22px; }}
QPushButton#primary:hover {{ background: {ACCENT_DARK}; }}
QPushButton#primary:disabled {{ background: #9fb6b2; border-color: #9fb6b2; color: #eef3f2; }}
QPushButton#quiet {{ border: none; background: transparent; color: {ACCENT}; padding: 6px 4px; }}
QPushButton#quiet:hover {{ text-decoration: underline; }}

QCheckBox, QRadioButton {{ spacing: 7px; }}
QCheckBox:disabled, QRadioButton:disabled {{ color: #a9aaa6; }}

QProgressBar {{ border: none; background: #dedbd4; height: 4px; max-height: 4px; border-radius: 2px; }}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 2px; }}

QTabWidget::pane {{ border: 1px solid {LINE}; background: {SURFACE}; top: -1px; }}
QTabBar::tab {{ background: transparent; border: none; padding: 8px 14px; color: {MUTED}; }}
QTabBar::tab:selected {{ color: {INK}; border-bottom: 2px solid {ACCENT}; font-weight: 600; }}

QTreeWidget, QListWidget, QPlainTextEdit, QTextBrowser {{ background: {SURFACE}; border: 1px solid {LINE};
                                                         border-radius: 3px; }}
QTreeWidget::item, QListWidget::item {{ padding: 4px 2px; }}
QTreeWidget::item:selected, QListWidget::item:selected {{ background: #dde8e6; color: {INK}; }}
QHeaderView::section {{ background: #f6f5f1; border: none; border-bottom: 1px solid {LINE};
                        padding: 5px 6px; color: {MUTED}; font-weight: 600; }}
QComboBox {{ background: #26292c; color: {BAND_INK}; border: 1px solid #3a3e42; border-radius: 3px; padding: 4px 8px; }}
QStatusBar {{ background: {PAPER}; color: {MUTED}; }}
QMenuBar {{ background: {BAND}; color: {BAND_INK}; }}
QMenuBar::item:selected {{ background: #2b2f33; }}
QToolTip {{ background: {INK}; color: {BAND_INK}; border: none; padding: 5px; }}
"""


def chip_qss(status: Status) -> str:
    return (f"background: {STATUS_TINT[status]}; color: {STATUS_COLOR[status]}; border-radius: 2px; "
            f"padding: 2px 7px; font-size: 11px; font-weight: 700; letter-spacing: 0.5px;")
