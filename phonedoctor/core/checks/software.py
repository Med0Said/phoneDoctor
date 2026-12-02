"""Software health: app crashes, ANRs, system failures, reboots, log errors."""
from __future__ import annotations

from ..models import CheckResult, Kind, Metric, Status
from ..parsers.logcat import scan
from ..parsers.software import (ANR_TAGS, APP_CRASH_TAGS, SYSTEM_FAILURE_TAGS, dropbox_window,
                                parse_boot_history, parse_dropbox_list, per_process, tag_counts)
from ..units import human_duration
from .base import Check, ScanContext

DROPBOX_DETAIL = ("dumpsys dropbox --print {tag} | grep -E "
                  "'^[0-9]{{4}}-[0-9]{{2}}-[0-9]{{2}} |^(Process|Package|Subject|Cmd line):'")

REPEAT_APP = 3           # same app crashing / freezing this many times = repeated
ANR_TOTAL_WARN = 10


class SoftwareCheck(Check):
    id = "software"
    category = "software"
    title = "Software health"

    def run(self, ctx: ScanContext) -> list[CheckResult]:
        listing_text = ctx.shell_text("dumpsys dropbox", timeout=30)
        listing = parse_dropbox_list(listing_text)
        counts = tag_counts(listing)
        ctx.cache["dropbox_counts"] = counts
        details: dict[str, list] = {}
        for tags in (APP_CRASH_TAGS, ANR_TAGS, SYSTEM_FAILURE_TAGS):
            for tag in tags:
                if counts.get(tag):
                    details[tag] = parse_dropbox_list(
                        ctx.shell_text(DROPBOX_DETAIL.format(tag=tag), timeout=60, private=True))
        window = dropbox_window(listing)
        dropbox_ok = "Drop box contents" in listing_text
        return [
            self._app_events(ctx, details, window, dropbox_ok, APP_CRASH_TAGS, "crashes", "App crashes",
                             r"^AndroidRuntime: FATAL EXCEPTION"),
            self._app_events(ctx, details, window, dropbox_ok, ANR_TAGS, "anrs", "App freezes (ANR)",
                             r"^ActivityManager: ANR in "),
            self._system(ctx, counts, details, window, dropbox_ok),
            self._reboots(ctx),
            self._selinux(ctx),
            self._kernel(ctx),
        ]

    # ------------------------------------------------------------------
    def _app_events(self, ctx, details, window, dropbox_ok, tags, sub, title, log_pattern) -> CheckResult:
        entries = [e for t in tags for e in details.get(t, [])]
        procs = per_process(entries, tags)
        lc = ctx.logcat()
        log_hit = scan(lc, log_pattern, levels="EWI") if lc.available else None
        if not dropbox_ok and not lc.available:
            return self.unknown(sub, title, "Neither the crash history (dropbox) nor the system log could be read.",
                                Kind.SOFTWARE)
        n = len(entries)
        metrics = [Metric("Recorded", n, source=f"dumpsys dropbox ({window or 'empty'})")]
        for p, c in procs.most_common(8):
            metrics.append(Metric(p, c, "times"))
        if log_hit:
            metrics.append(Metric("In recent log", log_hit.count, source=f"logcat {lc.window()}"))
        repeated = [p for p, c in procs.items() if c >= REPEAT_APP and p != "?"]
        what = "crashed" if sub == "crashes" else "stopped responding"
        if repeated:
            return self.result(sub, title, Status.WARNING, value=f"{n} ({', '.join(repeated[:3])} repeatedly)",
                               kind=Kind.SOFTWARE, metrics=metrics,
                               details=f"These apps {what} {REPEAT_APP}+ times: {', '.join(repeated)}.",
                               recommendation=f"Some apps {what} again and again. Update them, clear their cache "
                                              "(Settings > Apps > the app > Storage), or reinstall them.")
        if sub == "anrs" and n >= ANR_TOTAL_WARN:
            return self.result(sub, title, Status.WARNING, value=f"{n} freezes", kind=Kind.SOFTWARE,
                               metrics=metrics, details="Many apps stopped responding recently.",
                               recommendation="Apps often freeze. This usually means the phone is short of memory "
                                              "or storage, or an app is misbehaving. Free some storage and restart.")
        if n:
            value = f"{n} recorded"
        elif log_hit:
            value = f"{log_hit.count} in recent log"
        else:
            value = "None recorded"
        return self.result(sub, title, Status.OK, value=value, kind=Kind.SOFTWARE, metrics=metrics,
                           details=f"Android keeps this history for a few days ({window or 'no entries'}); "
                                   f"no app {what} repeatedly.")

    def _system(self, ctx, counts, details, window, dropbox_ok) -> CheckResult:
        title = "System crashes"
        lc = ctx.logcat()
        if not dropbox_ok:
            return self.unknown("system", title, "Crash history (dropbox) not readable.", Kind.SOFTWARE)
        found = {t: counts[t] for t in SYSTEM_FAILURE_TAGS if counts.get(t)}
        metrics = [Metric(t, c, source="dumpsys dropbox") for t, c in found.items()]
        watchdog = scan(lc, r"^Watchdog: \*\*\* WATCHDOG KILLING SYSTEM PROCESS|system_server.*(crashed|died)",
                        levels="EWF") if lc.available else None
        if watchdog:
            metrics.append(Metric("System restarts in recent log", watchdog.count))
        total = sum(found.values()) + (watchdog.count if watchdog else 0)
        if not total:
            return self.result("system", title, Status.OK, value="None recorded", kind=Kind.SOFTWARE,
                               details=f"No system process crashes, watchdog resets or kernel crash logs "
                                       f"({window or 'history empty'}).")
        status = Status.CRITICAL if total >= 3 else Status.WARNING
        return self.result("system", title, status, value=f"{total} system failure(s)", kind=Kind.SOFTWARE,
                           metrics=metrics,
                           details="Android itself crashed or froze (system restart, watchdog, native crash of a "
                                   "system process, or a kernel crash log).",
                           recommendation="The phone's system crashed recently. Install pending updates; if it keeps "
                                          "happening, back up and consider a factory reset. Repeated kernel crashes "
                                          "can also point to failing hardware (memory, battery, water damage).")

    def _reboots(self, ctx) -> CheckResult:
        title = "Restarts"
        props = ctx.getprop()
        boots = parse_boot_history(props.get("persist.sys.boot.reason.history", ""))
        current = props.get("sys.boot.reason") or props.get("ro.boot.bootreason")
        uptime = ctx.cache.get("uptime_s")
        if not boots and not current:
            return self.unknown("reboots", title, "This phone does not record restart reasons.", Kind.SOFTWARE)
        metrics = []
        if current:
            metrics.append(Metric("Last start reason", current, source="sys.boot.reason"))
        if uptime:
            metrics.append(Metric("Running since last restart", human_duration(uptime)))
        for b in boots[:8]:
            metrics.append(Metric(f"Restart {b.when or '?'}", b.reason or "reboot",
                                  source={"expected": "normal", "battery": "battery empty",
                                          "unexpected": "UNEXPECTED", "unknown": "unclear"}[b.kind]))
        unexpected = [b for b in boots if b.kind == "unexpected"]
        battery = [b for b in boots if b.kind == "battery"]
        ctx.cache["unexpected_reboots"] = len(unexpected)
        if unexpected:
            st = Status.CRITICAL if len(unexpected) >= 3 else Status.WARNING
            return self.result("reboots", title, st, value=f"{len(unexpected)} unexpected restart(s)",
                               kind=Kind.HARDWARE, metrics=metrics,
                               details="Restarts caused by a kernel panic, watchdog, overheating or a hardware reset "
                                       "were recorded: " + "; ".join(f"{b.when}: {b.reason}" for b in unexpected[:5]),
                               recommendation="The phone restarted by itself. Common causes: a worn battery that "
                                              "cannot deliver peak power, overheating, liquid damage or a buggy update.")
        note = f" {len(battery)} shutdown(s) because the battery ran empty." if battery else ""
        return self.result("reboots", title, Status.OK,
                           value=f"No unexpected restarts ({len(boots)} recorded)" if boots else f"Started: {current}",
                           kind=Kind.HARDWARE, metrics=metrics,
                           details=("All recorded restarts were normal (user, update, power button)." + note).strip())

    def _selinux(self, ctx) -> CheckResult:
        title = "SELinux denials"
        lc = ctx.logcat()
        if not lc.available:
            return self.unknown("selinux", title, "System log not readable.", Kind.INFO)
        hit = scan(lc, r"avc:\s+denied")
        n = hit.count if hit else 0
        return self.result("selinux", title, Status.OK, value=f"{n} in recent log", kind=Kind.INFO,
                           metrics=[Metric("Denials", n, source=f"logcat {lc.window()}")],
                           details="Denials are blocked actions logged by Android's security policy. Many builds "
                                   "log some harmlessly; they only matter alongside a specific malfunction.",
                           raw_data={"logcat (matches only, redacted)": "\n".join(hit.examples) if hit else ""})

    def _kernel(self, ctx) -> CheckResult:
        r = ctx.shell("dmesg | tail -1", timeout=10)
        if "denied" in (r.stdout + r.stderr).lower() or not r.stdout.strip():
            return self.result("kernel", "Kernel log", Status.SKIPPED, kind=Kind.INFO, requires_root=True,
                               details="The kernel log needs root on this phone (see Root extras).")
        return self.result("kernel", "Kernel log", Status.OK, value="Readable", kind=Kind.INFO,
                           details="Kernel errors are analysed in Root extras.")
