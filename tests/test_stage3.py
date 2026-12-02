"""Stage 3: software health, apps, security, root extras."""
from datetime import date

import pytest

from conftest import FakeDevice, by_id
from phonedoctor.core.checks import ScanOptions, checks_for
from phonedoctor.core.checks.apps import AppsCheck
from phonedoctor.core.checks.base import ScanContext
from phonedoctor.core.checks.root_extras import RootExtrasCheck, life_level, parse_flash
from phonedoctor.core.checks.security import SecurityCheck, component_packages, parse_device_admins
from phonedoctor.core.checks.software import SoftwareCheck
from phonedoctor.core.models import Status
from phonedoctor.core.parsers.apps import parse_power_use, uid_from_label
from phonedoctor.core.parsers.software import parse_boot_history, parse_dropbox_list
from phonedoctor.core.runner import run_scan

TODAY = date(2026, 12, 2)


def ctx_for(vendor="oppo_a3x_real", options=None, **extra):
    return ScanContext(device=FakeDevice(vendor, extra=extra), options=options or ScanOptions())


@pytest.mark.parametrize("check", [SoftwareCheck(), AppsCheck(), SecurityCheck(TODAY), RootExtrasCheck()])
def test_empty_device_never_ok(check):
    for r in check.run(ctx_for("nonexistent-vendor")):
        assert not (r.status == Status.OK and r.kind.value != "info"), r.id


# ---------------------------------------------------------------- software

def test_real_oppo_software():
    ctx = ctx_for()
    ctx.cache["uptime_s"] = 2835480
    r = by_id(SoftwareCheck().run(ctx))
    assert r["software.anrs"].status == Status.OK and r["software.anrs"].value == "4 recorded"
    assert r["software.crashes"].value == "None recorded"
    assert r["software.system"].status == Status.OK
    assert r["software.reboots"].status == Status.OK
    assert "No unexpected restarts (4 recorded)" == r["software.reboots"].value
    assert r["software.kernel"].status == Status.SKIPPED


def test_repeated_crashes_and_system_restarts():
    r = by_id(SoftwareCheck().run(ctx_for("samsung")))
    assert r["software.crashes"].status == Status.WARNING
    assert "com.example.flaky" in r["software.crashes"].value
    assert r["software.system"].status == Status.CRITICAL      # 3 SYSTEM_RESTART


def test_unexpected_reboots():
    gp = ("[persist.sys.boot.reason.history]: [kernel_panic,1793411480\nreboot,watchdog,1793400000\n"
          "shutdown,battery,1793300000\nreboot,userrequested,1793200000]\n")
    r = by_id(SoftwareCheck().run(ctx_for("nonexistent-vendor", getprop=gp)))
    rb = r["software.reboots"]
    assert rb.status == Status.WARNING and rb.value == "2 unexpected restart(s)"


def test_boot_reason_classification():
    kinds = [b.kind for b in parse_boot_history(
        "reboot,ota,1\nkernel_panic,2\nshutdown,battery,3\nreboot,,4\nshutdown,thermal,5\ncold,6")]
    assert kinds == ["expected", "unexpected", "battery", "expected", "unexpected", "expected"]


def test_dropbox_parser():
    e = parse_dropbox_list(open("tests/samples/oppo_a3x_real/dropbox_data_app_anr.txt", encoding="utf-8").read())
    assert len(e) == 4 and e[0].process == "com.example.app1" and e[0].subject.startswith("No response")


# ---------------------------------------------------------------- apps

def test_power_use_parser_and_uids():
    assert uid_from_label("u0a375") == 10375 and uid_from_label("1000") == 1000
    assert uid_from_label("u10a5") == 1010005
    pu = parse_power_use(open("tests/samples/oppo_a3x_real/power_use.txt", encoding="utf-8").read())
    assert pu["capacity"] == 4338 or pu["capacity"] > 4000
    top = max(pu["uids"], key=lambda u: u.total)
    assert top.uid == 10375 and top.fg > 300


def test_real_oppo_apps():
    r = by_id(AppsCheck().run(ctx_for()))
    assert r["apps.inventory"].value == "5 installed, 4 system"
    assert r["apps.battery"].status == Status.OK
    assert r["apps.battery"].value == "Top: com.example.browser"
    assert r["apps.sources"].value == "2 app(s)"
    assert r["apps.permissions"].status == Status.OK


def test_background_drain_and_sideloaded_sensitive():
    pu = ("  Estimated power use (mAh):\n    Capacity: 4000, Computed drain: 900\n"
          "    UID u0a390: 300 fg: 100 bg: 150 fgs: 50 ( cpu=300 )\n")
    perms = "  Package [com.example.sideload] (1):\n        android.permission.READ_SMS: granted=true\n"
    r = by_id(AppsCheck().run(ctx_for(**{"dumpsys batterystats | grep -A60": pu,
                                         "dumpsys package packages": perms})))
    assert r["apps.battery"].status == Status.WARNING and "com.example.sideload" in r["apps.battery"].details
    assert r["apps.permissions"].status == Status.WARNING


# ---------------------------------------------------------------- security

def test_real_oppo_security():
    r = by_id(SecurityCheck(TODAY).run(ctx_for()))
    assert r["security.patch"].status == Status.OK
    assert r["security.support"].status == Status.OK            # Android 14
    assert r["security.selinux"].value == "Enforcing"
    assert r["security.encryption"].status == Status.OK
    dev = r["security.developer"]
    assert dev.status == Status.WARNING and dev.kind.value == "info"   # flagged, never scored
    assert r["security.unknown_sources"].status == Status.WARNING
    assert r["security.play_protect"].status in (Status.OK, Status.SKIPPED)
    assert r["security.risky"].status == Status.OK


def test_old_patch_and_eol_android():
    gp = "[ro.build.version.sdk]: [30]\n[ro.build.version.release]: [11]\n[ro.build.version.security_patch]: [2023-05-01]\n"
    r = by_id(SecurityCheck(TODAY).run(ctx_for("nonexistent-vendor", getprop=gp)))
    assert r["security.patch"].status == Status.CRITICAL        # > 2 years
    assert r["security.support"].status == Status.WARNING


def test_permissive_selinux_and_sideloaded_accessibility():
    extra = {"getenforce": "Permissive\n",
             "settings get secure enabled_accessibility_services": "com.example.sideload/.Spy\n"}
    r = by_id(SecurityCheck(TODAY).run(ctx_for(**extra)))
    assert r["security.selinux"].status == Status.CRITICAL
    assert r["security.risky"].status == Status.WARNING and "com.example.sideload" in r["security.risky"].value


def test_known_risky_package():
    extra = {"pm list packages -3 -i -U": "package:ahmyth.mine.king.ahmyth  installer=null uid:10999\n"}
    ctx = ctx_for(**extra)
    AppsCheck().run(ctx)
    r = by_id(SecurityCheck(TODAY).run(ctx))
    assert r["security.risky"].status == Status.CRITICAL


def test_security_helpers():
    assert component_packages("a.b/.X:c.d/e.F") == ["a.b", "c.d"]
    assert parse_device_admins("  Enabled Device Admins (User 0, provisioningState: 0):\n"
                               "    com.example.mdm/com.example.mdm.Admin:\n      uid=10123\n") == ["com.example.mdm"]


def test_security_option_off_removes_checks():
    ids = [c.id for c in checks_for(ScanOptions(security=False))]
    assert "security" not in ids and "root" in ids


# ---------------------------------------------------------------- root extras

def test_flash_parsing():
    assert life_level("0x0a") == 10 and life_level("0x0B") == 11 and life_level("junk") is None
    f = parse_flash("/sys/class/mmc_host/mmc0/mmc0:0001/life_time=0x0a 0x09\n"
                    "/sys/class/mmc_host/mmc0/mmc0:0001/pre_eol_info=0x02\n")
    assert f == {"type": "eMMC", "life": [10, 9], "eol": 2}


def test_root_extras_on_rooted_worn_phone():
    r = by_id(RootExtrasCheck().run(ctx_for("xiaomi", options=ScanOptions(root_extras=True))))
    assert r["root.flash"].status == Status.WARNING and "90–100%" in r["root.flash"].value
    assert r["root.kernel"].status == Status.WARNING
    assert r["root.integrity"].status == Status.CRITICAL        # EXT4-fs error


def test_root_extras_skipped_without_root_or_option():
    scan = run_scan(FakeDevice("oppo_a3x_real"), ScanOptions(root_extras=True))
    root = [r for r in scan.results if r.category == "root"]
    assert root[0].status == Status.SKIPPED and "not detected" in root[0].details
    scan = run_scan(FakeDevice("xiaomi"), ScanOptions(root_extras=False))
    root = [r for r in scan.results if r.category == "root"]
    assert root[0].status == Status.SKIPPED and "Not selected" in root[0].details


def test_root_extras_runs_when_rooted_and_selected():
    scan = run_scan(FakeDevice("xiaomi"), ScanOptions(root_extras=True))
    ids = {r.id for r in scan.results}
    assert {"root.flash", "root.kernel", "root.integrity"} <= ids


def test_root_and_bootloader_reported_under_security():
    scan = run_scan(FakeDevice("xiaomi"), ScanOptions())
    cats = {r.id: r.category for r in scan.results}
    assert cats["device.root"] == "security" and cats["device.bootloader"] == "security"
