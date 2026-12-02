"""Liquid exposure indicators (see core/liquid.py for the scoring rules).

Automatic evidence (all optional, vendor-dependent):
  1. USB-port contaminant/moisture detection (dumpsys usb) and moisture
     events in logcat / dropbox
  2. charging anomalies linked to moisture, rapid connect/disconnect cycles
  3. sensor anomalies (frozen proximity / light / barometer / humidity)
  4. touch-controller resets and display errors in logs
  5. audio errors / missing speaker or microphone
  6. unexplained instability (unexpected reboots, battery heat, voltage sag)
  7. connector health (USB compliance warnings, data-line errors)
Results of earlier checks in the same scan are reused, not re-measured.
"""
from __future__ import annotations

import re
from datetime import datetime

from ..liquid import (LIKELY, LIMITATION, MODERATE, NONE_FOUND, POSSIBLE, STRONG, WEAK, Evidence,
                      answers_summary, assess, user_evidence)
from ..models import CheckResult, Kind, Metric, Status
from ..parsers.logcat import scan
from .base import Check, ScanContext

MOISTURE = re.compile(
    r"moisture (is )?(detected|detection|found)|liquid (is )?(detected|detection|found)"
    r"|water (is )?(detected|detection|found)|water in (the )?(usb|charging|type-?c) port"
    r"|contaminant (is )?(detected|presence)|contaminant_?presence_?(status)?[=: ]+(detected|1\b)"
    r"|CONTAMINANT_(PRESENCE_)?DETECTED|usb port (has been |is )?(disabled|protected)"
    r"|LiquidDetect|WaterProtect|water_protection|wet[ _]detect",
    re.I)
NEGATED = re.compile(r"not[ _-]?(detected|supported|found)|no (moisture|liquid|water)|=0\b|disabled=false", re.I)
CHARGE_MOISTURE = re.compile(r"charg(ing|er).*(paused|stopped|suspended|disabled|interrupted).*"
                             r"(moisture|liquid|water|contaminant)", re.I)
TOUCH = re.compile(r"\b(touch(screen|panel)?|tp|ts|fts|goodix|synaptics|novatek|focaltech|ilitek|himax|nvt)\b.*"
                   r"\b(esd|reset|recover(y|ed)?|ghost|noise|abnormal)\b", re.I)
USB_DATA_ERR = re.compile(r"\busb\b.*\b(over-?current|overcurrent|data line|cc (fault|error)|"
                          r"vbus (fault|error)|short)\b", re.I)


def parse_port_status(usb_text: str) -> dict:
    out: dict = {}
    m = re.search(r"contaminant_presence_status=([\w-]+)", usb_text or "")
    if m:
        out["contaminant"] = m.group(1).lower().replace("_", "-")
    m = re.search(r"contaminant_detection_status=(\d)", usb_text or "")
    if m and "contaminant" not in out:
        out["contaminant"] = {"0": "not-supported", "1": "disabled", "2": "not-detected",
                              "3": "detected"}.get(m.group(1), m.group(1))
    m = re.search(r"compliance_warning_status=\[([^\]]*)\]", usb_text or "")
    if m:
        out["compliance"] = [w.strip() for w in m.group(1).split(",") if w.strip()]
    out["events"] = re.findall(r"^\s*(\d\d-\d\d \d\d:\d\d:\d\d)\S* USB UEVENT: .*USB_STATE=(\w+)",
                               usb_text or "", re.M)
    return out


def rapid_reconnects(events: list[tuple[str, str]], window_s: int = 60) -> int:
    """Count DISCONNECTED->CONNECTED cycles that happen within `window_s` seconds."""
    def ts(s: str) -> float | None:
        try:
            return datetime.strptime("2000-" + s, "%Y-%m-%d %H:%M:%S").timestamp()
        except ValueError:
            return None
    n, last_disc = 0, None
    for stamp, state in events:
        t = ts(stamp)
        if state == "DISCONNECTED":
            last_disc = t
        elif state == "CONNECTED" and last_disc is not None and t is not None and 0 <= t - last_disc <= window_s:
            n += 1
            last_disc = None
    return n


class LiquidCheck(Check):
    id = "liquid"
    category = "liquid"
    title = "Liquid exposure"
    option = "liquid"

    def run(self, ctx: ScanContext) -> list[CheckResult]:
        usb_text = ctx.shell_text("dumpsys usb", timeout=20, private=True)
        port = parse_port_status(usb_text)
        auto: list[Evidence] = []
        checked: list[str] = []
        results = [self._port(port)]

        # 1. port sensor + moisture events
        if port.get("contaminant") == "detected":
            auto.append(Evidence("usb.contaminant", "USB port reports moisture/contaminant now", STRONG,
                                 detail="dumpsys usb: contaminant_presence_status=detected"))
        if port.get("contaminant") not in (None, "not-supported"):
            checked.append("USB-port moisture sensor")
        lc = ctx.logcat()
        if lc.available:
            checked.append(f"system log ({lc.window()})")
            lines = [e for e in lc.entries if MOISTURE.search(f"{e.tag}: {e.msg}")
                     and not NEGATED.search(e.msg)]
            if lines:
                auto.append(Evidence("log.moisture", f"Moisture / liquid events in the log ({len(lines)})", STRONG,
                                     detail=f"first {lines[0].stamp}, last {lines[-1].stamp}"))
            hit = scan(lc, CHARGE_MOISTURE)
            if hit:
                auto.append(Evidence("log.charge_moisture", f"Charging stopped because of moisture ({hit.count})",
                                     STRONG, detail=f"{hit.first} … {hit.last}"))
            hit = scan(lc, TOUCH, levels="WEF")
            if hit and hit.count >= 3:
                auto.append(Evidence("log.touch", f"Touch controller resets / noise ({hit.count})", WEAK,
                                     detail=f"{hit.first} … {hit.last}"))
            hit = scan(lc, USB_DATA_ERR, levels="WEF")
            if hit:
                auto.append(Evidence("log.usb_fault", f"USB port electrical faults ({hit.count})", MODERATE,
                                     detail=f"{hit.first} … {hit.last}"))
        dropbox = ctx.shell_text("dumpsys dropbox | grep -iE 'moisture|liquid|water|contaminant'", timeout=20)
        drop_hits = [ln for ln in dropbox.splitlines() if MOISTURE.search(ln) and not NEGATED.search(ln)]
        if drop_hits:
            auto.append(Evidence("dropbox.moisture", f"Moisture events in crash history ({len(drop_hits)})", STRONG))

        # 2. charging / connector
        if port.get("compliance"):
            auto.append(Evidence("usb.compliance", "USB port compliance warnings: " + ", ".join(port["compliance"]),
                                 MODERATE, detail="Can be caused by a dirty, damaged or wet connector."))
        reconnects = rapid_reconnects(port.get("events", []))
        if reconnects >= 3:
            auto.append(Evidence("usb.reconnects", f"Cable connection dropped and came back {reconnects} times",
                                 MODERATE, detail="Loose, dirty, corroded or wet connector, or a worn cable."))
        if port.get("events"):
            checked.append("USB connection history")

        # 3-6. reuse earlier results of this scan
        prior = {r.id: r for r in ctx.results}
        if prior:
            checked.append("other checks of this scan")
        for rid, label, strength, statuses in (
            ("sensors.s_proximity", "Proximity sensor readings frozen", WEAK, (Status.WARNING,)),
            ("sensors.s_light", "Light sensor readings frozen", WEAK, (Status.WARNING,)),
            ("sensors.s_pressure", "Barometer readings frozen", WEAK, (Status.WARNING,)),
            ("sensors.s_relative_humidity", "Humidity sensor readings frozen", WEAK, (Status.WARNING,)),
            ("sensors.missing", "A built-in sensor stopped responding", WEAK, (Status.CRITICAL,)),
            ("display.errors", "Display driver errors in the log", WEAK, (Status.WARNING,)),
            ("camera_audio.audio_errors", "Speaker / microphone errors in the log", WEAK, (Status.WARNING,)),
            ("camera_audio.audio", "Speaker, earpiece or microphone not detected", MODERATE,
             (Status.WARNING, Status.CRITICAL)),
            ("software.reboots", "Unexpected restarts", WEAK, (Status.WARNING, Status.CRITICAL)),
            ("battery.temperature", "Battery running hot", WEAK, (Status.WARNING, Status.CRITICAL)),
            ("battery.voltage", "Abnormal battery voltage", WEAK, (Status.WARNING,)),
            ("battery.charging", "Plugged in but not charging", WEAK, (Status.WARNING,)),
        ):
            r = prior.get(rid)
            if r and r.status in statuses:
                auto.append(Evidence(rid, label, strength, detail=f"{r.title}: {r.value}"))

        results.append(self.risk_result(auto, ctx.options.liquid_answers, checked))
        return results

    def _port(self, port: dict) -> CheckResult:
        title = "USB-port moisture sensor"
        c = port.get("contaminant")
        if c is None or c == "not-supported":
            return self.result("port", title, Status.SKIPPED, value="Not available", kind=Kind.INFO,
                               details="This phone does not report USB-port moisture detection to Android.")
        if c == "disabled":
            return self.result("port", title, Status.SKIPPED, value="Disabled", kind=Kind.INFO,
                               details="The port's moisture detection is switched off.")
        if c == "detected":
            return self.result("port", title, Status.CRITICAL, value="Moisture / dirt detected now", kind=Kind.INFO,
                               details="The USB port sensor reports liquid or a contaminant right now.",
                               recommendation="Unplug the cable and let the port dry completely (several hours) "
                                              "before charging. Don't use heat or insert objects.")
        return self.result("port", title, Status.OK, value="Nothing detected now", kind=Kind.INFO)

    def risk_result(self, auto: list[Evidence], answers: dict | None, checked: list[str]) -> CheckResult:
        """Build the scored 'Liquid exposure risk' result (also used to re-assess after the checklist)."""
        evidence = auto + user_evidence(answers)
        level, total = assess(evidence)
        metrics = [Metric(e.label, e.strength, source=e.source + (f": {e.detail}" if e.detail else ""))
                   for e in evidence]
        for q, a in answers_summary(answers):
            metrics.append(Metric(q, a, source="user-reported (checklist)"))
        raw = {"evidence_auto": [e.to_dict() for e in auto], "checked": checked,
               "answers": answers or {}}
        status = {NONE_FOUND: Status.OK, POSSIBLE: Status.WARNING, LIKELY: Status.CRITICAL}[level]
        checked_txt = ", ".join(checked) if checked else "nothing (no data could be read)"
        details = (f"{LIMITATION} Evidence score {total:g}. Sources checked: {checked_txt}."
                   + ("" if answers else " The manual checklist (indicator sticker, corrosion, fog) was not done."))
        rec = {
            NONE_FOUND: "",
            POSSIBLE: "Some signs are consistent with liquid exposure. If the phone got wet, switch it off, don't "
                      "charge it, and have it checked; corrosion keeps spreading over weeks.",
            LIKELY: "Strong signs of liquid exposure. Back up your data now, avoid charging, and have a technician "
                    "open and clean the phone before corrosion causes permanent damage.",
        }[level]
        if not checked and not answers:
            return self.result("risk", "Liquid exposure risk", Status.UNKNOWN, value="Not assessed",
                               details=f"{LIMITATION} No evidence source could be read.", raw_data=raw)
        return self.result("risk", "Liquid exposure risk", status, value=level, metrics=metrics,
                           details=details, recommendation=rec, raw_data=raw)


def reassess(scan, answers: dict) -> None:
    """Re-score a finished scan after the manual checklist (no phone needed)."""
    from ..scoring import score_scan
    for i, r in enumerate(scan.results):
        if r.id == "liquid.risk":
            auto = [Evidence.from_dict(d) for d in r.raw_data.get("evidence_auto", [])]
            new = LiquidCheck().risk_result(auto, answers, r.raw_data.get("checked", []))
            scan.results[i] = new
            scan.options["liquid_answers"] = answers
            score_scan(scan)
            return
    raise ValueError("This scan has no liquid check.")


__all__ = ["LiquidCheck", "reassess", "parse_port_status", "rapid_reconnects", "LIKELY", "POSSIBLE", "NONE_FOUND"]
