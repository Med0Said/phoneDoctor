"""PDF export: Qt WebEngine prints the same self-contained HTML report.

Chosen over WeasyPrint because it ships inside PySide6 (no GTK/Pango install
on Windows) and renders exactly what the HTML report shows. Needs a running
QApplication.
"""
from __future__ import annotations

import logging
import tempfile
from pathlib import Path

from .html_report import render_html

log = logging.getLogger(__name__)


class PdfError(Exception):
    pass


def write_pdf(scan, path: str | Path, timeout_ms: int = 60_000) -> Path:
    from PySide6.QtCore import QEventLoop, QMarginsF, QTimer, QUrl
    from PySide6.QtGui import QPageLayout, QPageSize
    from PySide6.QtWebEngineCore import QWebEnginePage
    from PySide6.QtWidgets import QApplication

    if QApplication.instance() is None:
        raise PdfError("PDF export needs the Qt application to be running.")
    path = Path(path).resolve()
    html = render_html(scan)
    with tempfile.TemporaryDirectory(prefix="phonedoctor-pdf-") as tmp:
        src = Path(tmp) / "report.html"
        src.write_text(html, encoding="utf-8")     # setHtml() is limited to 2 MB
        page = QWebEnginePage()
        loop = QEventLoop()
        state: dict = {}

        def loaded(ok: bool) -> None:
            if not ok:
                state["error"] = "the report page failed to load"
                loop.quit()
                return
            layout = QPageLayout(QPageSize(QPageSize.A4), QPageLayout.Portrait, QMarginsF(14, 14, 14, 14),
                                 QPageLayout.Millimeter)
            page.printToPdf(str(path), layout)

        def printed(file_path: str, ok: bool) -> None:
            state["ok"] = ok
            loop.quit()

        def timed_out() -> None:
            state["error"] = "timed out while rendering the PDF"
            loop.quit()

        page.loadFinished.connect(loaded)
        page.pdfPrintingFinished.connect(printed)
        timer = QTimer()
        timer.setSingleShot(True)
        timer.timeout.connect(timed_out)
        timer.start(timeout_ms)
        page.load(QUrl.fromLocalFile(str(src)))
        loop.exec()
        timer.stop()
        page.deleteLater()
    if state.get("error"):
        raise PdfError(state["error"])
    if not state.get("ok") or not path.exists() or path.stat().st_size == 0:
        raise PdfError("Qt could not write the PDF file.")
    log.info("PDF written to %s (%d bytes)", path, path.stat().st_size)
    return path
