"""Apps: inventory, battery-hungry and background-heavy apps, disabled system
apps, apps from outside app stores, sensitive permissions."""
from __future__ import annotations

from ..models import CheckResult, Kind, Metric, Status
from ..parsers.apps import PERM_GREP, parse_permissions, parse_pm_list, parse_power_use
from .base import Check, ScanContext

BG_WARN_PCT = 3.0        # background drain of one app since last charge, % of battery capacity
SENSITIVE_RISKY = {"SMS", "call log", "microphone", "background location", "contacts", "draw over apps"}


class AppsCheck(Check):
    id = "apps"
    category = "apps"
    title = "Apps"

    def run(self, ctx: ScanContext) -> list[CheckResult]:
        user = parse_pm_list(ctx.shell_text("pm list packages -3 -i -U", timeout=30))
        system = parse_pm_list(ctx.shell_text("pm list packages -s -U", timeout=30))
        disabled = parse_pm_list(ctx.shell_text("pm list packages -d", timeout=30))
        ctx.cache["user_apps"] = user
        if not user and not system:
            return [self.unknown("inventory", "Installed apps", "The package list could not be read.", Kind.SOFTWARE)]
        perms = parse_permissions(ctx.shell_text(PERM_GREP, timeout=60))
        for name, p in user.items():
            p.perms = perms.get(name, set())
        names = {p.uid: n for n, p in {**system, **user}.items() if p.uid is not None}
        return [
            self._inventory(user, system, disabled),
            self._battery(ctx, names, user),
            self._sources(user),
            self._permissions(user),
        ]

    def _inventory(self, user, system, disabled) -> CheckResult:
        dis_sys = sorted(n for n in disabled if n in system)
        metrics = [Metric("Apps you installed", len(user)), Metric("System apps", len(system)),
                   Metric("Disabled system apps", len(dis_sys))]
        metrics += [Metric("Disabled", n) for n in dis_sys[:15]]
        return self.result("inventory", "Installed apps", Status.OK,
                           value=f"{len(user)} installed, {len(system)} system", kind=Kind.INFO, metrics=metrics,
                           details="Disabled system apps are normal if you turned them off yourself.")

    def _battery(self, ctx: ScanContext, names: dict[int, str], user) -> CheckResult:
        title = "Battery use by app"
        pu = parse_power_use(ctx.shell_text(
            "dumpsys batterystats | grep -A60 'Estimated power use'", timeout=60))
        if not pu["uids"] or not pu["capacity"]:
            return self.unknown("battery", title, "Per-app battery statistics are not available.", Kind.SOFTWARE)
        cap = pu["capacity"]
        drain = pu["computed_drain"] or sum(u.total for u in pu["uids"])

        def label(uid: int) -> str:
            if uid < 10000:   # shared system UIDs: many packages, one meaningful name
                return {0: "Android kernel (root)", 1000: "Android system", 1001: "Phone / radio",
                        1041: "Audio server", 1046: "Media", 1036: "Logging"}.get(uid, f"system uid {uid}")
            return names.get(uid, f"uid {uid}")

        apps = [u for u in pu["uids"] if u.uid >= 10000]
        top = sorted(pu["uids"], key=lambda u: -u.total)[:8]
        metrics = [Metric("Battery used since last full charge", round(drain), "mAh",
                          source=f"of {cap} mAh capacity")]
        for u in top:
            share = 100 * u.total / drain if drain else 0
            metrics.append(Metric(label(u.uid), f"{u.total:.0f} mAh ({share:.0f}%)",
                                  source=f"background {u.background:.1f} mAh"))
        heavy_bg = [u for u in apps if 100 * u.background / cap >= BG_WARN_PCT]
        if heavy_bg:
            lst = ", ".join(f"{label(u.uid)} ({100 * u.background / cap:.0f}% of battery)" for u in heavy_bg[:4])
            return self.result("battery", title, Status.WARNING, value=f"{len(heavy_bg)} app(s) drain in background",
                               kind=Kind.SOFTWARE, metrics=metrics,
                               details=f"Apps using a lot of battery while not on screen: {lst}.",
                               recommendation="Some apps drain the battery in the background. Restrict their "
                                              "background battery use (Settings > Apps > the app > Battery) or "
                                              "uninstall the ones you don't need.")
        return self.result("battery", title, Status.OK, value=f"Top: {label(top[0].uid)}" if top else "No data",
                           kind=Kind.SOFTWARE, metrics=metrics,
                           details="No app uses an unusual amount of battery in the background. Apps used on screen "
                                   "naturally use the most.")

    def _sources(self, user) -> CheckResult:
        outside = sorted(n for n, p in user.items() if not p.store)
        metrics = [Metric(n, user[n].installer or "unknown (preinstalled, computer or APK file)") for n in outside[:20]]
        return self.result("sources", "Apps from outside app stores", Status.OK,
                           value=f"{len(outside)} app(s)", kind=Kind.INFO, metrics=metrics,
                           details="Apps not installed from a known app store. Many are preinstalled by the maker; "
                                   "check that you recognise the others.")

    def _permissions(self, user) -> CheckResult:
        title = "Sensitive permissions"
        with_perms = {n: p.perms for n, p in user.items() if p.perms}
        if not user:
            return self.unknown("permissions", title, "No app list.", Kind.SOFTWARE)
        metrics = [Metric(n, ", ".join(sorted(ps))) for n, ps in
                   sorted(with_perms.items(), key=lambda kv: -len(kv[1]))[:15]]
        risky = [n for n, p in user.items() if not p.store and p.perms & SENSITIVE_RISKY]
        if risky:
            return self.result("permissions", title, Status.WARNING,
                               value=f"{len(risky)} app(s) from outside stores with sensitive access",
                               kind=Kind.SOFTWARE, metrics=metrics,
                               details="Apps not installed from an app store hold SMS, call log, microphone, contacts "
                                       f"or background-location access: {', '.join(risky)}.",
                               recommendation="Check that you recognise and trust these apps. Remove permissions they "
                                              "don't need (Settings > Privacy > Permission manager).")
        return self.result("permissions", title, Status.OK,
                           value=f"{len(with_perms)} app(s) with sensitive permissions", kind=Kind.INFO,
                           metrics=metrics,
                           details="Granted access to camera, microphone, location, SMS, contacts and similar. "
                                   "Review apps you don't recognise.")
