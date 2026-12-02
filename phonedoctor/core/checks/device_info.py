"""Device identity, Android version, uptime, IMEI, root and bootloader state."""
from __future__ import annotations

from ..models import CheckResult, Kind, Metric, Status
from ..parsers.props import first_prop, parse_service_call_string, parse_uptime
from ..units import human_duration
from .base import Check, ScanContext

MARKET_NAME_PROPS = (
    "ro.product.marketname", "ro.vendor.oplus.market.name", "ro.oppo.market.name",
    "ro.vendor.product.marketname", "ro.product.vendor.marketname",
    "ro.config.marketing_name", "ro.product.odm.marketname",
)
VENDOR_UI_PROPS = (
    ("ColorOS", ("ro.build.version.oplusrom.display", "ro.build.version.oplusrom", "ro.build.version.opporom")),
    ("One UI", ("ro.build.version.oneui",)),
    ("MIUI / HyperOS", ("ro.mi.os.version.name", "ro.miui.ui.version.name")),
    ("EMUI / MagicOS", ("ro.build.version.emui", "ro.build.version.magic")),
    ("realme UI", ("ro.build.version.realmeui",)),
    ("Funtouch / OriginOS", ("ro.vivo.os.build.display.id",)),
)
ROOT_MANAGER_PACKAGES = {
    "com.topjohnwu.magisk": "Magisk",
    "io.github.vvb2060.magisk": "Magisk (alpha)",
    "me.weishu.kernelsu": "KernelSU",
    "me.bmax.apatch": "APatch",
    "eu.chainfire.supersu": "SuperSU",
}
SU_PATHS = ("/system/bin/su", "/system/xbin/su", "/sbin/su", "/su/bin/su",
            "/system/sbin/su", "/vendor/bin/su", "/data/adb/magisk")


def display_name(props: dict[str, str], fallback: str = "") -> str:
    brand = first_prop(props, "ro.product.brand", "ro.product.manufacturer") or ""
    name = first_prop(props, *MARKET_NAME_PROPS) or first_prop(props, "ro.product.model") or fallback
    if brand and not name.lower().startswith(brand.lower()):
        return f"{brand.capitalize() if brand.islower() else brand} {name}".strip()
    return name or "Android device"


def vendor_ui(props: dict[str, str]) -> str | None:
    for label, keys in VENDOR_UI_PROPS:
        v = first_prop(props, *keys)
        if v:
            if label == "One UI" and v.isdigit() and len(v) == 5:   # 50100 -> 5.1
                v = f"{int(v[:-4])}.{int(v[-4:-2])}"
            return f"{label} {v}"
    return None


def bootloader_state(props: dict[str, str]) -> tuple[str | None, str]:
    """Return ('locked'|'unlocked'|None, evidence)."""
    evidence = []
    state = None
    vbs = props.get("ro.boot.verifiedbootstate")
    if vbs:
        evidence.append(f"ro.boot.verifiedbootstate={vbs}")
        if vbs == "orange":
            state = "unlocked"
        elif vbs in ("green", "yellow"):
            state = "locked"
    locked = props.get("ro.boot.flash.locked")
    if locked in ("0", "1"):
        evidence.append(f"ro.boot.flash.locked={locked}")
        if locked == "0":
            state = "unlocked"
        elif state is None:
            state = "locked"
    vb = props.get("ro.boot.vbmeta.device_state")
    if vb:
        evidence.append(f"ro.boot.vbmeta.device_state={vb}")
        if vb == "unlocked":
            state = "unlocked"
        elif vb == "locked" and state is None:
            state = "locked"
    return state, ", ".join(evidence)


class DeviceInfoCheck(Check):
    id = "device"
    category = "device"
    title = "Device information"

    def run(self, ctx: ScanContext) -> list[CheckResult]:
        props = ctx.getprop()
        results: list[CheckResult] = []
        if not props:
            results.append(self.unknown("identity", "Device identity",
                                        "getprop returned nothing.", Kind.INFO))
        else:
            results.append(self._identity(ctx, props))
            results.append(self._android(props))
        results.append(self._imei(ctx))
        results.append(self._uptime(ctx))
        results.append(self._root(ctx, props))
        results.append(self._bootloader(props))
        for r in results:
            if r.id in ("device.root", "device.bootloader"):
                r.category = "security"
        return results

    # ---------------------------------------------------------------------
    def _identity(self, ctx: ScanContext, props: dict[str, str]) -> CheckResult:
        name = display_name(props, ctx.device.serial)
        serial = first_prop(props, "ro.serialno", "ro.boot.serialno") or ctx.device.serial
        soc = first_prop(props, "ro.soc.model", "ro.hardware.chipname", "ro.board.platform", "ro.hardware")
        metrics = [
            Metric("Brand", first_prop(props, "ro.product.brand")),
            Metric("Manufacturer", first_prop(props, "ro.product.manufacturer")),
            Metric("Model", first_prop(props, "ro.product.model")),
            Metric("Marketing name", first_prop(props, *MARKET_NAME_PROPS)),
            Metric("Device codename", first_prop(props, "ro.product.device")),
            Metric("Chipset / platform", soc),
            Metric("Serial number", serial),
            Metric("Build number", first_prop(props, "ro.build.display.id", "ro.build.id")),
            Metric("Build fingerprint", first_prop(props, "ro.build.fingerprint")),
            Metric("Vendor UI", vendor_ui(props)),
        ]
        ctx.cache["device_summary"] = {
            "display_name": name,
            "brand": first_prop(props, "ro.product.brand"),
            "manufacturer": first_prop(props, "ro.product.manufacturer"),
            "model": first_prop(props, "ro.product.model"),
            "android": props.get("ro.build.version.release"),
            "sdk": props.get("ro.build.version.sdk"),
            "security_patch": props.get("ro.build.version.security_patch"),
            "serial": serial,
            "build": first_prop(props, "ro.build.display.id", "ro.build.id"),
            "vendor_ui": vendor_ui(props),
        }
        return self.result("identity", "Device identity", Status.OK, value=name,
                           kind=Kind.INFO, metrics=metrics)

    def _android(self, props: dict[str, str]) -> CheckResult:
        rel = props.get("ro.build.version.release")
        sdk_s = props.get("ro.build.version.sdk", "")
        patch = props.get("ro.build.version.security_patch")
        metrics = [Metric("Android version", rel), Metric("API level", sdk_s),
                   Metric("Security patch", patch)]
        try:
            sdk = int(sdk_s)
        except ValueError:
            return self.result("android", "Android version", Status.UNKNOWN, value=rel,
                               kind=Kind.INFO, metrics=metrics,
                               details="API level could not be read.")
        if sdk < 26:
            return self.result("android", "Android version", Status.WARNING,
                               value=f"Android {rel}", kind=Kind.SOFTWARE, metrics=metrics,
                               details=f"API {sdk} is below Android 8 (API 26); many checks are not supported.",
                               recommendation="This phone runs a very old Android version. Results will be incomplete.")
        return self.result("android", "Android version", Status.OK, value=f"Android {rel}",
                           kind=Kind.INFO, metrics=metrics)

    def _imei(self, ctx: ScanContext) -> CheckResult:
        sdk = ctx.sdk_int()
        title = "IMEI"
        if sdk is not None and sdk >= 29:
            return self.result("imei", title, Status.SKIPPED, kind=Kind.INFO,
                               details="Android 10+ does not let ADB read the IMEI without privileged access. "
                                       "Dial *#06# on the phone to see it.")
        # Android 8-9: IPhoneSubInfo.getDeviceId (read-only getter).
        r = ctx.shell("service call iphonesubinfo 1", timeout=10)
        imei = parse_service_call_string(r.stdout)
        if imei and imei.isdigit() and len(imei) in (14, 15):
            return self.result("imei", title, Status.OK, value=imei, kind=Kind.INFO)
        return self.unknown("imei", title, "IMEI not readable over ADB on this device. Dial *#06# on the phone.",
                            Kind.INFO)

    def _uptime(self, ctx: ScanContext) -> CheckResult:
        secs = parse_uptime(ctx.shell_text("cat /proc/uptime"))
        if secs is None:
            return self.unknown("uptime", "Uptime", "/proc/uptime not readable.", Kind.INFO)
        ctx.cache["uptime_s"] = secs
        return self.result("uptime", "Time since last restart", Status.OK,
                           value=human_duration(secs), kind=Kind.INFO,
                           metrics=[Metric("Uptime", round(secs), "s", source="/proc/uptime")])

    def _root(self, ctx: ScanContext, props: dict[str, str]) -> CheckResult:
        evidence: list[str] = []
        which = ctx.shell_text("command -v su 2>/dev/null").strip()
        if which:
            evidence.append(f"su binary on PATH: {which}")
        ls = ctx.shell_text("ls -d " + " ".join(SU_PATHS) + " 2>/dev/null").split()
        for p in ls:
            if p not in which:
                evidence.append(f"present: {p}")
        pkgs = ctx.cached("packages_all", lambda: ctx.shell_text("pm list packages", timeout=30))
        for pkg, label in ROOT_MANAGER_PACKAGES.items():
            if f"package:{pkg}\n" in pkgs + "\n":
                evidence.append(f"root manager app installed: {label} ({pkg})")
        if props.get("ro.debuggable") == "1":
            evidence.append("ro.debuggable=1 (engineering/userdebug build)")
        if "test-keys" in props.get("ro.build.tags", ""):
            evidence.append("build signed with test-keys (custom ROM)")
        rooted = any(e.startswith(("su binary", "present", "root manager")) for e in evidence)
        ctx.cache["root_detected"] = rooted
        if not pkgs and not which and not ls:
            return self.unknown("root", "Root access", "Could not run detection commands.", Kind.SOFTWARE)
        if rooted:
            return self.result("root", "Root access", Status.WARNING, value="Rooted (detected)",
                               kind=Kind.SOFTWARE, details="; ".join(evidence),
                               recommendation="This phone appears to be rooted. Rooting weakens security and "
                                              "can break banking apps and updates. Optional root-only checks are available.")
        note = "No su binary or root manager app found. Hidden root (e.g. renamed Magisk) cannot be ruled out."
        if evidence:
            note += " Other notes: " + "; ".join(evidence)
        return self.result("root", "Root access", Status.OK, value="Not rooted (no signs found)",
                           kind=Kind.SOFTWARE, details=note)

    def _bootloader(self, props: dict[str, str]) -> CheckResult:
        state, evidence = bootloader_state(props)
        if state is None:
            return self.unknown("bootloader", "Bootloader", "Bootloader lock state is not exposed by this device.",
                                Kind.SOFTWARE)
        if state == "unlocked":
            return self.result("bootloader", "Bootloader", Status.WARNING, value="Unlocked",
                               kind=Kind.SOFTWARE, details=evidence,
                               recommendation="The bootloader is unlocked. Anyone with physical access can flash "
                                              "modified software. If you did not do this yourself, the phone may "
                                              "have been modified or refurbished.")
        return self.result("bootloader", "Bootloader", Status.OK, value="Locked",
                           kind=Kind.SOFTWARE, details=evidence)
