"""Connects the phone to the local test page (adb reverse + open browser).

Only runs after the user approved it. Nothing is installed; `adb reverse`
is removed again in stop().
"""
from __future__ import annotations

import logging
from typing import Callable

from ..adb import Device
from .server import PageServer

log = logging.getLogger(__name__)

# Chromium-based browsers support vibrate() and the camera torch constraint.
PREFERRED_BROWSERS = ("com.android.chrome", "com.brave.browser", "com.microsoft.emmx",
                      "com.sec.android.app.sbrowser", "com.opera.browser", "com.vivaldi.browser",
                      "com.chrome.beta", "org.mozilla.firefox")


def pick_browser(enabled_packages: str) -> str | None:
    pkgs = {ln.split(":", 1)[1].strip() for ln in enabled_packages.splitlines() if ln.startswith("package:")}
    return next((p for p in PREFERRED_BROWSERS if p in pkgs), None)


class HardwareSession:
    def __init__(self, device: Device, on_result: Callable[[dict], None] | None = None):
        self.device = device
        self.server = PageServer(on_result=on_result)
        self.port: int | None = None
        self.browser: str | None = None

    @property
    def url(self) -> str:
        return f"http://localhost:{self.port}{self.server.path()}"

    def start(self) -> str:
        self.port = self.server.start()
        self.reverse()
        self.open_page()
        return self.url

    def reverse(self) -> bool:
        r = self.device.adb.run(["-s", self.device.serial, "reverse", f"tcp:{self.port}", f"tcp:{self.port}"],
                                timeout=15)
        if not r.ok:
            log.warning("adb reverse failed: %s", r.stderr.strip())
        return r.ok

    def open_page(self) -> None:
        self.browser = pick_browser(self.device.shell("pm list packages -e", timeout=30).stdout)
        cmd = f"am start -a android.intent.action.VIEW -d '{self.url}'"
        if self.browser:
            cmd += f" -p {self.browser}"
        r = self.device.shell(cmd, timeout=20)
        log.info("Opened test page with %s: %s", self.browser or "chooser", r.stdout.strip()[:200])

    def set_test(self, test: str) -> None:
        self.server.set_test(test)

    def stop(self) -> None:
        if self.port:
            try:
                self.device.adb.run(["-s", self.device.serial, "reverse", "--remove", f"tcp:{self.port}"],
                                    timeout=10)
            except Exception:
                log.exception("adb reverse --remove failed")
        self.server.stop()
