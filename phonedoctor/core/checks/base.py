"""Check base class and the scan context passed to every check."""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Callable

from ..adb import CommandResult, Device
from ..models import CheckResult, Kind, Status
from ..redact import redact

log = logging.getLogger(__name__)

RAW_LIMIT = 200_000  # chars of raw output kept per command in a scan file


@dataclass
class ScanOptions:
    full: bool = False            # Full scan (slower commands) vs Quick
    security: bool = True
    liquid: bool = True
    liquid_answers: dict | None = None   # manual checklist answers (see core/liquid.py)
    root_extras: bool = False
    debug: bool = False

    def to_dict(self) -> dict:
        return {"mode": "full" if self.full else "quick", "security": self.security,
                "liquid": self.liquid, "liquid_answers": self.liquid_answers,
                "root_extras": self.root_extras, "debug": self.debug}


@dataclass
class ScanContext:
    device: Device
    options: ScanOptions = field(default_factory=ScanOptions)
    cache: dict[str, Any] = field(default_factory=dict)
    # raw outputs of the check currently running: {command: stdout}
    current_raw: dict[str, str] = field(default_factory=dict)
    # results produced so far in this scan (later checks may reuse them)
    results: list[CheckResult] = field(default_factory=list)

    def shell(self, cmd: str, timeout: float | None = None, private: bool = False) -> CommandResult:
        """Run a read-only command. private=True strips personal identifiers
        (MAC, IP, SSID, coordinates, cell IDs) from the copy kept as raw data."""
        r = self.device.shell(cmd, timeout=timeout)
        text = r.stdout if not r.timed_out else f"[timed out after {r.duration:.0f}s]\n{r.stdout}"
        if r.returncode not in (0, -1) and r.stderr.strip():
            text += f"\n[stderr rc={r.returncode}] {r.stderr.strip()}"
        if private:
            text = redact(text)
        self.current_raw[cmd] = text[:RAW_LIMIT]
        return r

    def shell_text(self, cmd: str, timeout: float | None = None, private: bool = False) -> str:
        """stdout of a command ('' on failure / timeout)."""
        r = self.shell(cmd, timeout, private)
        return "" if r.timed_out else r.stdout

    def features(self) -> set[str]:
        """Hardware/software features the phone declares (`pm list features`)."""
        def load() -> set[str]:
            out = self.shell_text("pm list features", timeout=30)
            return {ln.split(":", 1)[1].split("=")[0].strip()
                    for ln in out.splitlines() if ln.startswith("feature:")}
        return self.cached("features", load)

    def logcat(self):
        """Recent logcat (main/system/crash), parsed once and shared by all checks.

        The full log is never stored in the scan (it can hold personal data);
        checks keep only the matching evidence lines, redacted.
        """
        from ..parsers.logcat import parse_logcat

        def load():
            n = 100_000 if self.options.full else 30_000
            r = self.device.shell(f"logcat -d -b main,system,crash -v threadtime -t {n}", timeout=90)
            return parse_logcat("" if r.timed_out else r.stdout)
        return self.cached("logcat", load)

    def settings(self, namespace: str, key: str) -> str | None:
        v = self.shell_text(f"settings get {namespace} {key}").strip()
        return None if v in ("", "null") else v

    def cached(self, key: str, fn: Callable[[], Any]) -> Any:
        if key not in self.cache:
            self.cache[key] = fn()
        return self.cache[key]

    def getprop(self) -> dict[str, str]:
        from ..parsers.props import parse_getprop
        return self.cached("getprop", lambda: parse_getprop(self.shell_text("getprop")))

    def sdk_int(self) -> int | None:
        try:
            return int(self.getprop().get("ro.build.version.sdk", ""))
        except ValueError:
            return None


class Check:
    """Subclass and implement run(). Return one or more CheckResults.

    Rules: never raise for vendor differences (return UNKNOWN with an
    explanation), never report OK for values that were not actually read.
    """
    id: str = ""
    category: str = ""
    title: str = ""
    requires_root: bool = False
    full_only: bool = False
    option: str | None = None     # ScanOptions flag that must be on (None = always runs)

    def run(self, ctx: ScanContext) -> list[CheckResult]:
        raise NotImplementedError

    # helpers --------------------------------------------------------------
    def result(self, sub_id: str, title: str, status: Status, **kw) -> CheckResult:
        kw.setdefault("requires_root", self.requires_root)
        return CheckResult(
            id=f"{self.id}.{sub_id}" if sub_id else self.id,
            category=self.category,
            title=title,
            status=status,
            **kw,
        )

    def unknown(self, sub_id: str, title: str, why: str, kind: Kind = Kind.HARDWARE) -> CheckResult:
        return self.result(sub_id, title, Status.UNKNOWN, value=None, kind=kind,
                           details=why or "Not available on this device.")
