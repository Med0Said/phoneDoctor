"""Root extras: flash wear, kernel log, partition integrity.

Runs only when root was detected AND the user ticked "Root extras". All
commands are read-only (`su -c 'cat ...'`, `dmesg`). The phone shows a root
permission prompt that the user must accept.
"""
from __future__ import annotations

import re

from ..models import CheckResult, Kind, Metric, Status
from ..redact import redact
from .base import Check, ScanContext

FLASH_NODES = [
    "/sys/class/mmc_host/mmc0/mmc0:*/life_time",
    "/sys/class/mmc_host/mmc0/mmc0:*/pre_eol_info",
    "/sys/devices/platform/soc/*ufshc*/health_descriptor/life_time_estimation_a",
    "/sys/devices/platform/soc/*ufshc*/health_descriptor/life_time_estimation_b",
    "/sys/devices/platform/soc/*ufshc*/health_descriptor/eol_info",
    "/sys/devices/platform/*ufs*/health_descriptor/life_time_estimation_a",
    "/sys/devices/platform/*ufs*/health_descriptor/life_time_estimation_b",
    "/sys/devices/platform/*ufs*/health_descriptor/eol_info",
]
FLASH_CMD = ("su -c 'for f in " + " ".join(FLASH_NODES) +
             "; do [ -f \"$f\" ] && echo \"$f=$(cat \"$f\")\"; done; true'")

KERNEL_PATTERNS = {
    "storage I/O errors": r"\bI/O error\b|blk_update_request: (I/O|critical)|mmc\d+: .*(timeout|error -110)|ufshcd.*(error|abort)",
    "filesystem errors": r"EXT4-fs error|F2FS-fs.*(error|inconsistent|need fsck)|fsck.*error",
    "kernel crashes": r"Kernel panic|Unable to handle kernel|BUG: |watchdog bite|Internal error: Oops",
    "thermal shutdowns": r"thermal.*(shutdown|critical)|overheat",
    "battery / charger faults": r"(fg|fuel.?gauge|battery|charger|smb\d+).*(fault|error|ocp|ovp|short)",
}


def life_level(raw: str) -> int | None:
    """JEDEC device life estimate 0x01..0x0B (0x01 = 0-10 % used, 0x0B = exceeded)."""
    try:
        v = int(raw.strip().split()[0], 16)
    except (ValueError, IndexError):
        return None
    return v if 1 <= v <= 0x0B else None


def parse_flash(text: str) -> dict:
    out: dict = {"type": None, "life": [], "eol": None}
    for line in (text or "").splitlines():
        if "=" not in line:
            continue
        path, val = line.split("=", 1)
        out["type"] = "eMMC" if "mmc" in path else "UFS"
        name = path.rsplit("/", 1)[-1]
        if name == "life_time":        # eMMC: "0x01 0x02" (type A, type B)
            out["life"] += [x for x in (life_level(v) for v in val.split()) if x]
        elif name.startswith("life_time_estimation"):
            lv = life_level(val)
            if lv:
                out["life"].append(lv)
        elif name in ("pre_eol_info", "eol_info"):
            lv = life_level(val)
            if lv:
                out["eol"] = lv
    return out


class RootExtrasCheck(Check):
    id = "root"
    category = "root"
    title = "Root extras"
    requires_root = True
    option = "root_extras"

    def run(self, ctx: ScanContext) -> list[CheckResult]:
        r = ctx.shell("su -c id", timeout=40)
        if "uid=0" not in r.stdout:
            return [self.result("access", "Root access", Status.SKIPPED, kind=Kind.INFO,
                                details="Root access was refused or timed out. Accept the root prompt on the phone "
                                        "and scan again.")]
        dmesg = ctx.shell_text("su -c 'dmesg | tail -n 4000'", timeout=40)
        return [self._flash(ctx), self._kernel(dmesg), self._integrity(ctx, dmesg)]

    def _flash(self, ctx) -> CheckResult:
        title = "Flash storage wear"
        f = parse_flash(ctx.shell_text(FLASH_CMD, timeout=30))
        if not f["life"] and f["eol"] is None:
            return self.unknown("flash", title, "This phone's storage chip does not expose wear data.")
        worst = max(f["life"]) if f["life"] else None
        m = [Metric("Storage type", f["type"])]
        if worst:
            used = "over 100%" if worst == 0x0B else f"{(worst - 1) * 10}–{worst * 10}%"
            m.append(Metric("Rated life used", used, normal="< 80 %", source="JEDEC life-time estimate"))
        if f["eol"]:
            m.append(Metric("Reserved blocks", {1: "normal", 2: "warning (80% used)", 3: "urgent"}.get(f["eol"], f["eol"])))
        if (worst and worst >= 0x0B) or f["eol"] == 3:
            st, rec = Status.CRITICAL, ("The storage chip is worn out. Back up now: it can fail or become read-only "
                                        "at any time.")
        elif (worst and worst >= 0x09) or f["eol"] == 2:
            st, rec = Status.WARNING, "The storage chip is heavily worn. Keep backups up to date."
        else:
            st, rec = Status.OK, ""
        value = f"{m[1].value} of rated life used" if worst else m[-1].value
        return self.result("flash", title, st, value=value, metrics=m, recommendation=rec)

    def _kernel(self, dmesg: str) -> CheckResult:
        title = "Kernel log errors"
        if not dmesg.strip():
            return self.unknown("kernel", title, "dmesg returned nothing.")
        m, evidence, bad = [], [], 0
        for label, pat in KERNEL_PATTERNS.items():
            hits = [ln for ln in dmesg.splitlines() if re.search(pat, ln, re.I)]
            m.append(Metric(label, len(hits)))
            if hits:
                bad += len(hits)
                evidence += [redact(h)[:200] for h in hits[-3:]]
        if not bad:
            return self.result("kernel", title, Status.OK, value="None found", metrics=m, kind=Kind.HARDWARE,
                               details="No storage, filesystem, crash, thermal or charger errors in the kernel log.")
        return self.result("kernel", title, Status.WARNING, value=f"{bad} error line(s)", metrics=m,
                           details="Hardware-related errors in the kernel log since the last restart.",
                           recommendation="The kernel logged hardware errors (see technical details). Repeated storage "
                                          "or charger errors point to failing parts.",
                           raw_data={"dmesg (matches only)": "\n".join(evidence)})

    def _integrity(self, ctx, dmesg: str) -> CheckResult:
        title = "System partition integrity"
        props = ctx.getprop()
        verity = props.get("ro.boot.veritymode")
        fs_errors = [ln for ln in dmesg.splitlines() if re.search(KERNEL_PATTERNS["filesystem errors"], ln)]
        verity_errors = [ln for ln in dmesg.splitlines() if re.search(r"device-mapper: verity.*(corrupt|error)", ln)]
        m = [Metric("dm-verity mode", verity or "not reported"),
             Metric("Verified boot state", props.get("ro.boot.verifiedbootstate", "?")),
             Metric("Filesystem errors", len(fs_errors)), Metric("Verity corruption reports", len(verity_errors))]
        if verity == "eio" or verity_errors or fs_errors:
            return self.result("integrity", title, Status.CRITICAL, value="Corruption detected", metrics=m,
                               details="dm-verity or the filesystem reported corrupted data.",
                               recommendation="Data on the storage chip is corrupted. Back up and have the phone "
                                              "reflashed or the storage checked.")
        if verity in ("disabled", "logging"):
            return self.result("integrity", title, Status.WARNING, value=f"Verity {verity}", metrics=m,
                               details="System partition verification is switched off (modified software).")
        if not verity and not dmesg:
            return self.unknown("integrity", title, "No integrity information available.")
        return self.result("integrity", title, Status.OK, value="No corruption found", metrics=m)
