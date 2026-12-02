"""Locate adb; if missing, ask the user before downloading platform-tools."""
from __future__ import annotations

import logging
import sys
from pathlib import Path

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import QFileDialog, QMessageBox, QProgressDialog, QWidget

from ..core.adb import ADB_EXE, PLATFORM_TOOLS_URL, download_platform_tools, find_adb
from ..core.paths import app_data_dir

log = logging.getLogger(__name__)


class _DownloadThread(QThread):
    progress = Signal(int, int)
    done = Signal(object)   # Path or Exception

    def run(self) -> None:
        try:
            path = download_platform_tools(progress=lambda d, t: self.progress.emit(d, t))
            self.done.emit(path)
        except Exception as e:  # network, disk, archive errors
            log.exception("platform-tools download failed")
            self.done.emit(e)


def download_with_dialog(parent: QWidget) -> Path | None:
    dlg = QProgressDialog("Downloading Android platform-tools…", "Cancel", 0, 100, parent)
    dlg.setWindowTitle("PhoneDoctor")
    dlg.setMinimumDuration(0)
    dlg.setAutoClose(False)
    th = _DownloadThread(parent)
    holder: dict = {}

    def on_progress(done: int, total: int) -> None:
        if total:
            dlg.setValue(int(100 * done / total))
        dlg.setLabelText(f"Downloading Android platform-tools… {done / 1e6:.1f} MB")

    def on_done(res) -> None:
        holder["res"] = res
        dlg.close()

    th.progress.connect(on_progress)
    th.done.connect(on_done)
    th.start()
    dlg.exec()
    if "res" not in holder:  # user cancelled: let the thread finish in background
        th.wait(100)
        return None
    th.wait()
    res = holder["res"]
    if isinstance(res, Exception):
        QMessageBox.critical(parent, "Download failed",
                             f"Could not download platform-tools:\n{res}\n\n"
                             "Install Android platform-tools manually and use File > Choose adb…")
        return None
    return res


def browse_for_adb(parent: QWidget) -> Path | None:
    path, _ = QFileDialog.getOpenFileName(parent, "Locate adb", "", f"adb ({ADB_EXE});;All files (*)")
    return Path(path) if path else None


def ensure_adb(parent: QWidget) -> Path | None:
    found = find_adb()
    if found:
        return found
    plat = "linux" if sys.platform.startswith("linux") else sys.platform
    url = PLATFORM_TOOLS_URL.get(plat, "dl.google.com")
    box = QMessageBox(parent)
    box.setWindowTitle("ADB not found")
    box.setIcon(QMessageBox.Question)
    box.setText("PhoneDoctor needs Google's Android platform-tools (adb) to talk to the phone, "
                "and it was not found on this computer.")
    box.setInformativeText(
        f"Download the official package now (about 7 MB) from:\n{url}\n\n"
        f"It will be saved to:\n{app_data_dir() / 'platform-tools'}")
    dl = box.addButton("Download", QMessageBox.AcceptRole)
    browse = box.addButton("Browse for adb…", QMessageBox.ActionRole)
    box.addButton("Not now", QMessageBox.RejectRole)
    box.setDefaultButton(dl)
    box.exec()
    if box.clickedButton() is dl:
        return download_with_dialog(parent)
    if box.clickedButton() is browse:
        return browse_for_adb(parent)
    return None
