"""Scan orchestration. `run_scan` is plain Python (testable without a phone or
event loop); `ScanWorker` wraps it in a QThread-friendly QObject for the GUI."""
from __future__ import annotations

import logging
import threading
from datetime import datetime
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QObject, Signal, Slot

from .. import __version__
from .adb import CommandResult, Device, DeviceDisconnected, DeviceUnauthorized
from .checks import Check, ScanContext, ScanOptions, checks_for
from .models import CheckResult, Kind, ScanResult, Status
from .paths import debug_dir
from .scoring import score_scan

log = logging.getLogger(__name__)

ProgressFn = Callable[[int, int, str], None]
ResultFn = Callable[[CheckResult], None]


def _raw_capture_sink(folder: Path) -> Callable[[str, CommandResult], None]:
    counter = {"n": 0}
    folder.mkdir(parents=True, exist_ok=True)

    def sink(cmd: str, r: CommandResult) -> None:
        counter["n"] += 1
        safe = "".join(c if c.isalnum() else "_" for c in cmd)[:60]
        (folder / f"{counter['n']:03d}_{safe}.txt").write_text(
            f"$ {cmd}\n# rc={r.returncode} time={r.duration:.2f}s timed_out={r.timed_out}\n"
            f"# stderr: {r.stderr.strip()}\n\n{r.stdout}",
            encoding="utf-8",
        )
    return sink


def run_scan(
    device: Device,
    options: ScanOptions,
    checks: list[Check] | None = None,
    on_progress: ProgressFn | None = None,
    on_result: ResultFn | None = None,
    cancel: threading.Event | None = None,
) -> ScanResult:
    checks = checks if checks is not None else checks_for(options)
    scan = ScanResult(tool_version=__version__, started_at=ScanResult.now(),
                      options=options.to_dict())
    ctx = ScanContext(device=device, options=options)
    if options.debug:
        folder = debug_dir() / datetime.now().strftime("%Y%m%d-%H%M%S")
        device.raw_sink = _raw_capture_sink(folder)
        scan.options["debug_folder"] = str(folder)
        log.info("Debug: raw outputs saved to %s", folder)

    total = len(checks)
    aborted_reason: str | None = None
    for i, check in enumerate(checks):
        if cancel and cancel.is_set():
            aborted_reason = "Scan cancelled by user."
        if aborted_reason:
            res = [CheckResult(id=check.id, category=check.category, title=check.title,
                               status=Status.SKIPPED, details=aborted_reason, kind=Kind.INFO)]
        else:
            if on_progress:
                on_progress(i, total, check.title)
            ctx.current_raw = {}
            try:
                if check.requires_root and not ctx.cache.get("root_detected"):
                    res = [CheckResult(id=check.id, category=check.category, title=check.title,
                                       status=Status.SKIPPED, requires_root=True,
                                       details="Requires root; root was not detected on this phone.",
                                       kind=Kind.INFO)]
                elif check.option and not getattr(options, check.option, False):
                    res = [CheckResult(id=check.id, category=check.category, title=check.title,
                                       status=Status.SKIPPED, requires_root=check.requires_root,
                                       details="Not selected in the scan options.", kind=Kind.INFO)]
                else:
                    res = check.run(ctx)
            except (DeviceDisconnected, DeviceUnauthorized) as e:
                log.warning("Device lost during %s: %s", check.id, e)
                aborted_reason = "Device disconnected during the scan; this check did not run."
                scan.errors.append(f"Device disconnected during '{check.title}': {e}")
                res = [CheckResult(id=check.id, category=check.category, title=check.title,
                                   status=Status.UNKNOWN, details=aborted_reason, kind=Kind.INFO)]
            except Exception as e:  # a vendor quirk must never crash the scan
                log.exception("Check %s failed", check.id)
                scan.errors.append(f"{check.title}: {type(e).__name__}: {e}")
                res = [CheckResult(id=check.id, category=check.category, title=check.title,
                                   status=Status.UNKNOWN, kind=Kind.INFO,
                                   details=f"Check could not complete on this device ({type(e).__name__}: {e}).")]
            # Raw outputs are stored once per check (on its first result).
            if res and not res[0].raw_data:
                res[0].raw_data = dict(ctx.current_raw)
        for r in res:
            scan.results.append(r)
            ctx.results.append(r)
            if on_result:
                on_result(r)
    if on_progress:
        on_progress(total, total, "Done")

    device.raw_sink = None
    scan.complete = aborted_reason is None
    scan.device = {"serial": device.serial, **ctx.cache.get("device_summary", {})}
    scan.finished_at = ScanResult.now()
    score_scan(scan)
    return scan


class ScanWorker(QObject):
    """Run in a QThread: worker.moveToThread(thread); thread.started -> worker.run."""
    progress = Signal(int, int, str)
    result = Signal(object)        # CheckResult
    finished = Signal(object)      # ScanResult
    failed = Signal(str)

    def __init__(self, device: Device, options: ScanOptions):
        super().__init__()
        self.device = device
        self.options = options
        self._cancel = threading.Event()

    def cancel(self) -> None:
        self._cancel.set()

    @Slot()
    def run(self) -> None:
        try:
            scan = run_scan(self.device, self.options,
                            on_progress=self.progress.emit,
                            on_result=self.result.emit,
                            cancel=self._cancel)
            self.finished.emit(scan)
        except Exception as e:
            log.exception("Scan failed")
            self.failed.emit(f"{type(e).__name__}: {e}")
