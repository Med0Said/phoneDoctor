"""Display: panel properties, refresh rate, brightness, screen state, log errors."""
from __future__ import annotations

from ..models import CheckResult, Kind, Metric, Status
from ..parsers.display import parse_display_device, parse_wakefulness, parse_wm
from ..parsers.logcat import scan
from .base import Check, ScanContext

DISPLAY_ERRORS = (
    r"\b(panel|lcd|lcm|dsi|mdss|oled)\b.*\b(fail(ed|ure)?|error|timed? ?out|dead|esd)\b"
    r"|\besd\b.*\b(check|recover|detect)"
    r"|\bHWC\b.*\b(fatal|failed to present)\b"
    r"|SurfaceFlinger.*\b(watchdog|hung)\b"
    r"|\bdisplay\b.*\b(underrun|timed out)\b"
)


def log_errors_result(check: Check, ctx: ScanContext, sub_id: str, title: str, pattern: str,
                      what: str, advice: str) -> CheckResult:
    """Shared helper: scan recent logcat for strong error patterns."""
    lc = ctx.logcat()
    if not lc.available:
        return check.unknown(sub_id, title, "The system log could not be read.")
    hit = scan(lc, pattern, levels="WEF")
    window = lc.window()
    if not hit:
        return check.result(sub_id, title, Status.OK, value="None found",
                            details=f"No {what} errors in the recent system log ({window}). Older events "
                                    "are not covered: the log only keeps recent history.",
                            raw_data={"logcat (matches only)": "(no matching lines)"})
    status = Status.WARNING
    return check.result(sub_id, title, status, value=f"{hit.count} error(s)",
                        metrics=[Metric("Error lines", hit.count, source=f"logcat {window}"),
                                 Metric("First / last", f"{hit.first} / {hit.last}")],
                        details=f"{what.capitalize()} errors found in the recent log.",
                        recommendation=advice,
                        raw_data={"logcat (matches only, redacted)": "\n".join(hit.examples)})


class DisplayCheck(Check):
    id = "display"
    category = "display"
    title = "Display"

    def run(self, ctx: ScanContext) -> list[CheckResult]:
        return [self._panel(ctx),
                log_errors_result(self, ctx, "errors", "Display errors in logs", DISPLAY_ERRORS, "display",
                                  "Display driver errors were logged. If you see flicker, lines, ghost touches or "
                                  "a black screen, the screen or its connector may be damaged.")]

    def _panel(self, ctx: ScanContext) -> CheckResult:
        title = "Screen"
        info = parse_display_device(ctx.shell_text("dumpsys display | grep -m1 'DisplayDeviceInfo{'"))
        wm = parse_wm(ctx.shell_text("wm size; wm density"))
        wake = parse_wakefulness(ctx.shell_text("dumpsys power | grep -m1 mWakefulness="))
        bright = ctx.settings("system", "screen_brightness")
        bmode = ctx.settings("system", "screen_brightness_mode")
        timeout = ctx.settings("system", "screen_off_timeout")
        w = info.get("width") or wm.get("width")
        h = info.get("height") or wm.get("height")
        if not w:
            return self.unknown("panel", title, "Display information not readable.", Kind.INFO)
        metrics = [Metric("Resolution", f"{w} × {h}", source="dumpsys display" if info else "wm size")]
        if wm.get("override"):
            metrics.append(Metric("Resolution override", wm["override"], source="wm size"))
        dens = info.get("density") or wm.get("density")
        if dens:
            metrics.append(Metric("Density", dens, "dpi"))
        if info.get("xdpi"):
            # physical diagonal from pixels and real dpi
            diag = ((w / info["xdpi"]) ** 2 + (h / info["ydpi"]) ** 2) ** 0.5
            metrics.append(Metric("Approx. diagonal", f"{diag:.1f}", "in", source="from panel dpi"))
        if info.get("refresh_hz"):
            metrics.append(Metric("Current refresh rate", info["refresh_hz"], "Hz"))
        if info.get("supported_hz"):
            metrics.append(Metric("Supported refresh rates", ", ".join(f"{r} Hz" for r in info["supported_hz"])))
        if "hdr_types" in info:
            metrics.append(Metric("HDR", ", ".join(info["hdr_types"]) or "not supported"))
        if info.get("max_nits"):
            metrics.append(Metric("Max luminance (declared)", round(info["max_nits"]), "nits"))
        if info.get("state"):
            metrics.append(Metric("Panel state", info["state"]))
        if wake:
            metrics.append(Metric("Phone state", wake))
        if bright is not None:
            metrics.append(Metric("Brightness setting", bright,
                                  source="auto" if bmode == "1" else "manual" if bmode == "0" else ""))
        if timeout and timeout.isdigit():
            metrics.append(Metric("Screen timeout", int(timeout) // 1000, "s"))
        value = f"{w} × {h}" + (f", {info['refresh_hz']} Hz" if info.get("refresh_hz") else "")
        ctx.cache["screen_on"] = info.get("state") == "ON" or wake == "Awake"
        return self.result("panel", title, Status.OK, value=value, kind=Kind.INFO, metrics=metrics,
                           details="Dead pixels, burn-in and touch problems are checked in the interactive "
                                   "Hardware tests.")
