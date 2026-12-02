"""Per-user folders and logging setup."""
from __future__ import annotations

import logging
import logging.handlers
import os
import sys
from pathlib import Path


def app_data_dir() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
        d = base / "PhoneDoctor"
    elif sys.platform == "darwin":
        d = Path.home() / "Library" / "Application Support" / "PhoneDoctor"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
        d = base / "phonedoctor"
    d.mkdir(parents=True, exist_ok=True)
    # Microsoft Store Python silently redirects AppData writes into its package
    # folder; realpath() returns the location other programs (Explorer) can see.
    return Path(os.path.realpath(d))


def logs_dir() -> Path:
    d = app_data_dir() / "logs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def debug_dir() -> Path:
    d = app_data_dir() / "debug"
    d.mkdir(parents=True, exist_ok=True)
    return d


def bundled_dir() -> Path:
    """Folder holding files shipped with the app (PyInstaller-aware)."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)  # type: ignore[attr-defined]
    return Path(__file__).resolve().parent.parent


def setup_logging(debug: bool = False) -> Path:
    log_file = logs_dir() / "phonedoctor.log"
    root = logging.getLogger()
    root.setLevel(logging.DEBUG if debug else logging.INFO)
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    fh = logging.handlers.RotatingFileHandler(
        log_file, maxBytes=2_000_000, backupCount=3, encoding="utf-8"
    )
    fh.setFormatter(fmt)
    root.addHandler(fh)
    if sys.stderr is not None:          # windowed (PyInstaller) builds have no console
        sh = logging.StreamHandler()
        sh.setFormatter(fmt)
        sh.setLevel(logging.DEBUG if debug else logging.WARNING)
        root.addHandler(sh)
    return log_file
