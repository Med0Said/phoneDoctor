"""Background polling of `adb devices` so the UI never blocks."""
from __future__ import annotations

import logging

from PySide6.QtCore import QThread, Signal

from ..core.adb import Adb, AdbError

log = logging.getLogger(__name__)


class DeviceMonitor(QThread):
    devices_changed = Signal(list)   # list[DeviceEntry]
    adb_error = Signal(str)

    def __init__(self, adb: Adb, interval_ms: int = 2000):
        super().__init__()
        self.adb = adb
        self.interval_ms = interval_ms
        self._running = True
        self._last: tuple | None = None
        self._last_error: str | None = None

    def stop(self) -> None:
        self._running = False
        self.wait(5000)

    def poll_now(self) -> None:
        self._last = None  # force re-emit on next poll

    def run(self) -> None:
        try:
            self.adb.start_server()
        except AdbError as e:
            self.adb_error.emit(str(e))
        while self._running:
            try:
                devs = self.adb.devices()
                key = tuple((d.serial, d.state, d.model) for d in devs)
                if key != self._last:
                    self._last = key
                    self.devices_changed.emit(devs)
                self._last_error = None
            except AdbError as e:
                if str(e) != self._last_error:
                    self._last_error = str(e)
                    log.warning("adb devices failed: %s", e)
                    self.adb_error.emit(str(e))
            for _ in range(self.interval_ms // 100):
                if not self._running:
                    return
                self.msleep(100)
