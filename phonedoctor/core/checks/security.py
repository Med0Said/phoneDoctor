"""Security: patch age, Android support, SELinux, encryption, developer
options, unknown sources, Play Protect, risky apps and abused capabilities.
(Root and bootloader are reported by the device check under this category.)"""
from __future__ import annotations

import json
import re
from datetime import date, datetime
from pathlib import Path

from ..models import CheckResult, Kind, Metric, Status
from ..parsers.apps import parse_pm_list
from .base import Check, ScanContext

PATCH_WARN_DAYS, PATCH_CRIT_DAYS = 365, 730
DATA = Path(__file__).resolve().parent.parent / "data"

# Approximate end of Google's AOSP security bulletins per API level.
# Vendors may patch longer; the patch-level check reflects what the phone really got.
ANDROID_EOL = {
    26: ("8.0", "2021-10"), 27: ("8.1", "2021-10"), 28: ("9", "2022-01"), 29: ("10", "2023-03"),
    30: ("11", "2024-02"), 31: ("12", "2025-03"), 32: ("12L", "2025-03"), 33: ("13", "2026-03"),
}


def load_risky() -> dict[str, str]:
    try:
        return json.loads((DATA / "known_risky.json").read_text(encoding="utf-8"))["packages"]
    except (OSError, ValueError, KeyError):
        return {}


def component_packages(value: str | None) -> list[str]:
    """'pkg/cls:pkg2/cls2' -> ['pkg', 'pkg2']."""
    if not value:
        return []
    return sorted({c.split("/")[0] for c in value.split(":") if c.strip()})


def parse_device_admins(text: str) -> list[str]:
    """Packages listed under 'Enabled Device Admins' (lines '    pkg/receiver:')."""
    return sorted({m.group(1) for m in re.finditer(r"^\s+([\w.]+)/[\w.$]+:\s*$", text or "", re.M)})


class SecurityCheck(Check):
    id = "security"
    category = "security"
    title = "Security"
    option = "security"

    def __init__(self, today: date | None = None):
        self.today = today or date.today()

    def run(self, ctx: ScanContext) -> list[CheckResult]:
        props = ctx.getprop()
        return [self._patch(props), self._support(ctx), self._selinux(ctx), self._encryption(props),
                self._developer(ctx), self._unknown_sources(ctx), self._play_protect(ctx),
                self._risky(ctx)]

    def _patch(self, props) -> CheckResult:
        title = "Security patch level"
        p = props.get("ro.build.version.security_patch")
        try:
            d = datetime.strptime(p or "", "%Y-%m-%d").date()
        except ValueError:
            return self.unknown("patch", title, "Security patch level not reported.", Kind.SOFTWARE)
        age = (self.today - d).days
        m = [Metric("Patch date", p, normal=f"< {PATCH_WARN_DAYS // 30} months old"),
             Metric("Age", f"{max(age, 0) // 30} months")]
        if age > PATCH_CRIT_DAYS:
            st = Status.CRITICAL
        elif age > PATCH_WARN_DAYS:
            st = Status.WARNING
        else:
            return self.result("patch", title, Status.OK, value=p, kind=Kind.SOFTWARE, metrics=m)
        return self.result("patch", title, st, value=f"{p} ({age // 30} months old)", kind=Kind.SOFTWARE,
                           metrics=m, details="Known security holes fixed since then are open on this phone.",
                           recommendation="Install system updates (Settings > Software update). If none are offered, "
                                          "the maker stopped supporting this phone; avoid banking on it or consider "
                                          "replacing it.")

    def _support(self, ctx) -> CheckResult:
        title = "Android version support"
        sdk = ctx.sdk_int()
        if sdk is None:
            return self.unknown("support", title, "API level unknown.", Kind.SOFTWARE)
        rel = ctx.getprop().get("ro.build.version.release", "?")
        if sdk < 26:
            return self.result("support", title, Status.CRITICAL, value=f"Android {rel}", kind=Kind.SOFTWARE,
                               details="This Android version stopped receiving security updates years ago.",
                               recommendation="This Android version is very old and unsafe for banking or payments.")
        eol = ANDROID_EOL.get(sdk)
        if eol and self.today.strftime("%Y-%m") > eol[1]:
            return self.result("support", title, Status.WARNING, value=f"Android {rel}: end of support",
                               kind=Kind.SOFTWARE,
                               metrics=[Metric("Google security support ended (approx.)", eol[1])],
                               details=f"Google stopped publishing security fixes for Android {eol[0]} around "
                                       f"{eol[1]}. Some makers back-port fixes; the patch level shows what this "
                                       "phone actually received.",
                               recommendation="Check for a system update to a newer Android version.")
        return self.result("support", title, Status.OK, value=f"Android {rel}: supported", kind=Kind.SOFTWARE,
                           details="This Android version still receives security fixes (approximate dates).")

    def _selinux(self, ctx) -> CheckResult:
        title = "SELinux (system protection)"
        mode = ctx.shell_text("getenforce").strip()
        if mode not in ("Enforcing", "Permissive", "Disabled"):
            return self.unknown("selinux", title, "SELinux mode not readable.", Kind.SOFTWARE)
        if mode == "Enforcing":
            return self.result("selinux", title, Status.OK, value=mode, kind=Kind.SOFTWARE)
        return self.result("selinux", title, Status.CRITICAL, value=mode, kind=Kind.SOFTWARE,
                           details="SELinux is not enforcing: apps are not isolated from each other as designed. "
                                   "This only happens on modified (custom/rooted) software.",
                           recommendation="The phone's core protection is switched off. Reinstall official software "
                                          "unless you set this up on purpose.")

    def _encryption(self, props) -> CheckResult:
        title = "Storage encryption"
        state, typ = props.get("ro.crypto.state"), props.get("ro.crypto.type")
        if not state:
            return self.unknown("encryption", title, "Encryption state not reported.", Kind.SOFTWARE)
        m = [Metric("State", state), Metric("Type", typ or "?")]
        if state == "encrypted":
            return self.result("encryption", title, Status.OK, value=f"Encrypted ({typ or '?'}-based)",
                               kind=Kind.SOFTWARE, metrics=m)
        return self.result("encryption", title, Status.WARNING, value=state, kind=Kind.SOFTWARE, metrics=m,
                           recommendation="Storage is not encrypted: anyone with the phone could read your data. "
                                          "Set a screen lock; on most phones that enables encryption.")

    def _developer(self, ctx) -> CheckResult:
        title = "Developer options & USB debugging"
        dev = ctx.settings("global", "development_settings_enabled")
        adb = ctx.settings("global", "adb_enabled")
        wifi = ctx.settings("global", "adb_wifi_enabled")
        m = [Metric("Developer options", {"1": "on", "0": "off"}.get(dev or "", "?")),
             Metric("USB debugging", {"1": "on", "0": "off"}.get(adb or "", "?")),
             Metric("Wireless debugging", {"1": "on", "0": "off"}.get(wifi or "", "?"))]
        on = [x for x, v in (("developer options", dev), ("USB debugging", adb), ("wireless debugging", wifi))
              if v == "1"]
        if not on:
            return self.result("developer", title, Status.OK, value="Off", kind=Kind.INFO, metrics=m)
        # Not scored (INFO): USB debugging is necessarily on while PhoneDoctor runs.
        return self.result("developer", title, Status.WARNING, value=", ".join(on) + " on", kind=Kind.INFO,
                           metrics=m,
                           details="USB debugging must be on for this scan, so it does not lower the score.",
                           recommendation="Turn off USB debugging and Developer options after the scan (Settings > "
                                          "System > Developer options). Left on, anyone with a cable and your "
                                          "unlocked phone can read data from it." +
                                          (" Wireless debugging is also on: turn it off." if wifi == "1" else ""))

    def _unknown_sources(self, ctx) -> CheckResult:
        title = "Apps allowed to install apps"
        # Empty output means "no apps", so confirm the command really ran (exit code echoed).
        out = ctx.shell_text("appops query-op REQUEST_INSTALL_PACKAGES allow; echo rc=$?", timeout=20)
        pkgs = [ln.strip() for ln in out.splitlines()
                if ln.strip() and " " not in ln.strip() and not ln.startswith("rc=")]
        if "rc=0" not in out or "Error" in out or "Unknown" in out:
            return self.unknown("unknown_sources", title, "Could not query install permissions.", Kind.SOFTWARE)
        m = [Metric(p, "allowed") for p in pkgs]
        if pkgs:
            return self.result("unknown_sources", title, Status.WARNING, value=f"{len(pkgs)} app(s)",
                               kind=Kind.SOFTWARE, metrics=m,
                               details=f"These apps may install other apps from outside the app store: {', '.join(pkgs)}.",
                               recommendation="Unless you need it, remove this permission (Settings > Apps > Special "
                                              "app access > Install unknown apps). It is how most Android malware "
                                              "gets onto phones.")
        return self.result("unknown_sources", title, Status.OK, value="None", kind=Kind.SOFTWARE,
                           details="No app may install other apps from outside the app store.")

    def _play_protect(self, ctx) -> CheckResult:
        title = "Google Play Protect"
        if "package:com.google.android.gms" not in ctx.cached(
                "packages_all", lambda: ctx.shell_text("pm list packages", timeout=30)):
            return self.result("play_protect", title, Status.SKIPPED, value="No Google services", kind=Kind.INFO,
                               details="This phone has no Google Play services, so Play Protect does not apply.")
        consent = ctx.settings("global", "package_verifier_user_consent")
        enable = ctx.settings("global", "package_verifier_enable")
        m = [Metric("package_verifier_user_consent", consent or "default"),
             Metric("package_verifier_enable", enable or "default")]
        if consent == "-1" or enable == "0":
            return self.result("play_protect", title, Status.WARNING, value="Turned off", kind=Kind.SOFTWARE,
                               metrics=m,
                               recommendation="Turn Play Protect back on (Play Store > profile > Play Protect).")
        if consent == "1" or enable == "1":
            return self.result("play_protect", title, Status.OK, value="On", kind=Kind.SOFTWARE, metrics=m)
        return self.result("play_protect", title, Status.UNKNOWN, value="Not determined", kind=Kind.SOFTWARE,
                           metrics=m, details="The Play Protect setting is at its default and its state cannot be "
                                              "read over ADB. Check it in the Play Store app.")

    def _risky(self, ctx) -> CheckResult:
        title = "Risky apps & sensitive access"
        user = ctx.cache.get("user_apps") or parse_pm_list(ctx.shell_text("pm list packages -3 -i -U", timeout=30))
        if not user:
            return self.unknown("risky", title, "The list of installed apps could not be read.", Kind.SOFTWARE)
        risky_db = load_risky()
        known = [(p, risky_db[p]) for p in user if p in risky_db]
        acc = component_packages(ctx.settings("secure", "enabled_accessibility_services"))
        notif = component_packages(ctx.settings("secure", "enabled_notification_listeners"))
        admins = parse_device_admins(ctx.shell_text(
            "dumpsys device_policy | grep -A20 'Enabled Device Admins'", timeout=20))
        m = [Metric("Accessibility services", ", ".join(acc) or "none",
                    source="can read the screen and act for you"),
             Metric("Notification access", ", ".join(notif) or "none", source="can read all notifications"),
             Metric("Device administrators", ", ".join(admins) or "none", source="hard to uninstall")]
        # Powerful access held by apps that did not come from an app store = stalkerware pattern
        sideloaded = {n for n, p in user.items() if not p.store}
        suspicious = sorted(set(acc + notif + admins) & sideloaded)
        if known:
            return self.result("risky", title, Status.CRITICAL,
                               value=", ".join(f"{p}" for p, _ in known), kind=Kind.SOFTWARE, metrics=m,
                               details="Known risky apps installed: " + "; ".join(f"{p}: {why}" for p, why in known),
                               recommendation="Remove these apps. If you did not install them, someone may be "
                                              "monitoring this phone: change your passwords from another device.")
        if suspicious:
            return self.result("risky", title, Status.WARNING, value=f"Check: {', '.join(suspicious)}",
                               kind=Kind.SOFTWARE, metrics=m,
                               details="Apps installed from outside an app store have powerful access "
                                       "(accessibility, notifications or device admin). Monitoring apps use this.",
                               recommendation="Make sure you know and trust these apps. If not, remove their access "
                                              "and uninstall them.")
        return self.result("risky", title, Status.OK, value="Nothing suspicious found", kind=Kind.SOFTWARE,
                           metrics=m,
                           details=f"Checked against {len(risky_db)} known risky package names and for powerful access "
                                   "held by apps from outside app stores. This is not a full malware scan.")
