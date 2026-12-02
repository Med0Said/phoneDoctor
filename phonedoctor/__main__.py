"""Entry point: `python -m phonedoctor [--debug] [--scan-to FILE]`."""
from __future__ import annotations

import argparse
import logging
import sys

from . import APP_NAME, __version__
from .core.paths import setup_logging


def _cli_scan(out_json: str, html: str | None, full: bool, debug: bool, serial: str | None,
              security: bool = True, root_extras: bool = False) -> int:
    """Headless scan (no GUI) - handy for testing on a real phone."""
    from .core.adb import Adb, find_adb
    from .core.checks import ScanOptions
    from .core.runner import run_scan
    from .report.html_report import write_html

    path = find_adb()
    if not path:
        print("adb not found. Start the GUI once to download it, or set PHONEDOCTOR_ADB.", file=sys.stderr)
        return 2
    adb = Adb(path)
    adb.start_server()
    devs = adb.devices()
    ready = [d for d in devs if d.ready and (serial is None or d.serial == serial)]
    if not ready:
        for d in devs:
            print(d.describe(), file=sys.stderr)
        print("No authorised device.", file=sys.stderr)
        return 3
    if len(ready) > 1 and serial is None:
        print("Several devices connected; pass --serial:", ", ".join(d.serial for d in ready), file=sys.stderr)
        return 4
    dev = adb.device(ready[0].serial)
    scan = run_scan(dev, ScanOptions(full=full, debug=debug, security=security, root_extras=root_extras),
                    on_progress=lambda i, n, name: print(f"[{i}/{n}] {name}"))
    scan.save(out_json)
    print(f"Saved {out_json}; overall score {scan.overall_score}")
    if html:
        write_html(scan, html)
        print(f"Report {html}")
    return 0


def _cli_pdf(scan_json: str, pdf: str) -> int:
    import PySide6.QtWebEngineCore  # noqa: F401  (before QApplication)
    from PySide6.QtWidgets import QApplication

    from .core.models import ScanResult
    from .report.pdf_report import write_pdf
    app = QApplication.instance() or QApplication(sys.argv[:1])  # noqa: F841
    write_pdf(ScanResult.load(scan_json), pdf)
    print(f"PDF {pdf}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="phonedoctor", description=f"{APP_NAME} {__version__}")
    ap.add_argument("--debug", action="store_true", help="verbose log + save raw command outputs")
    ap.add_argument("--scan-to", metavar="JSON", help="run a scan without the GUI and save it")
    ap.add_argument("--html", metavar="FILE", help="with --scan-to: also write an HTML report")
    ap.add_argument("--pdf", metavar="FILE", help="with --scan-to or --report-from: also write a PDF report")
    ap.add_argument("--report-from", metavar="JSON", help="write --html/--pdf from a saved scan (no phone needed)")
    ap.add_argument("--full", action="store_true", help="with --scan-to: full scan")
    ap.add_argument("--serial", help="with --scan-to: device serial when several are connected")
    ap.add_argument("--no-security", action="store_true", help="with --scan-to: skip security checks")
    ap.add_argument("--root-extras", action="store_true", help="with --scan-to: run root-only checks if rooted")
    args = ap.parse_args(argv)

    log_file = setup_logging(args.debug)
    logging.getLogger(__name__).info("%s %s starting, log at %s", APP_NAME, __version__, log_file)

    if args.scan_to:
        rc = _cli_scan(args.scan_to, args.html, args.full, args.debug, args.serial,
                       security=not args.no_security, root_extras=args.root_extras)
        if rc == 0 and args.pdf:
            return _cli_pdf(args.scan_to, args.pdf)
        return rc
    if args.report_from:
        from .core.models import ScanResult
        from .report.html_report import write_html
        if args.html:
            write_html(ScanResult.load(args.report_from), args.html)
            print(f"Report {args.html}")
        return _cli_pdf(args.report_from, args.pdf) if args.pdf else 0

    if sys.platform == "win32":  # own taskbar entry/icon instead of python.exe's
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("PhoneDoctor.App")
        except (AttributeError, OSError):
            pass
    try:  # Qt WebEngine must be imported before the QApplication is created
        import PySide6.QtWebEngineCore  # noqa: F401
    except ImportError:
        pass
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication

    from .gui.main_window import MainWindow
    from .gui.style import APP_QSS

    from PySide6.QtGui import QIcon

    from .core.paths import bundled_dir

    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    for icon in (bundled_dir() / "assets" / "phonedoctor.ico", bundled_dir().parent / "assets" / "phonedoctor.ico"):
        if icon.exists():
            app.setWindowIcon(QIcon(str(icon)))
            break
    app.setStyle("Fusion")
    app.setStyleSheet(APP_QSS)
    win = MainWindow(debug=args.debug)
    win.show()
    QTimer.singleShot(200, win.start)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
