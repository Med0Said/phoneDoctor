"""Colours and the application stylesheet."""
from __future__ import annotations

from ..core.models import Status

STATUS_COLOR = {
    Status.OK: "#2e9e5b",
    Status.WARNING: "#e08a00",
    Status.CRITICAL: "#d64545",
    Status.UNKNOWN: "#8a8f98",
    Status.SKIPPED: "#b5bac2",
}
STATUS_TEXT = {
    Status.OK: "OK", Status.WARNING: "Warning", Status.CRITICAL: "Critical",
    Status.UNKNOWN: "Unknown", Status.SKIPPED: "Skipped",
}

APP_QSS = """
QMainWindow, QWidget#page { background: #f6f7f9; }
QLabel#h1 { font-size: 22px; font-weight: 700; color: #1d232b; }
QLabel#h2 { font-size: 16px; font-weight: 600; color: #1d232b; }
QLabel#muted { color: #5b6470; }
QFrame#card { background: #ffffff; border: 1px solid #e3e6ea; border-radius: 10px; }
QFrame#header { background: #ffffff; border-bottom: 1px solid #e3e6ea; }
QPushButton { padding: 6px 14px; border-radius: 6px; border: 1px solid #cfd4da; background: #ffffff; }
QPushButton:hover { background: #f0f2f5; }
QPushButton:disabled { color: #a0a6ae; }
QPushButton#primary { background: #2563eb; color: white; border: none; font-size: 17px;
                      font-weight: 600; padding: 12px 36px; border-radius: 8px; }
QPushButton#primary:hover { background: #1d4fd8; }
QPushButton#primary:disabled { background: #9db5ef; }
QProgressBar { border: 1px solid #d5d9de; border-radius: 6px; background: #fff; height: 16px; text-align: center; }
QProgressBar::chunk { background: #2563eb; border-radius: 5px; }
QTreeWidget, QListWidget, QPlainTextEdit, QTextBrowser { background: #ffffff; border: 1px solid #e3e6ea; border-radius: 6px; }
"""
