"""Checks end-to-end on fake devices built from sample outputs."""
import pytest

from conftest import VENDORS, by_id
from phonedoctor.core.checks.battery import BatteryCheck
from phonedoctor.core.checks.device_info import DeviceInfoCheck, display_name
from phonedoctor.core.checks.storage import StorageCheck
from phonedoctor.core.models import Status


@pytest.mark.parametrize("vendor", VENDORS)
@pytest.mark.parametrize("check_cls", [DeviceInfoCheck, BatteryCheck, StorageCheck])
def test_checks_never_crash_and_use_valid_statuses(make_ctx, vendor, check_cls):
    results = check_cls().run(make_ctx(vendor))
    assert results
    for r in results:
        assert isinstance(r.status, Status)
        # anything reported OK must carry a value: no "pass" without data
        if r.status == Status.OK:
            assert r.value not in (None, ""), r.id


@pytest.mark.parametrize("check_cls", [DeviceInfoCheck, BatteryCheck, StorageCheck])
def test_checks_with_empty_device_report_unknown(make_ctx, check_cls):
    """A device that answers nothing (all commands blocked) -> UNKNOWN, never OK."""
    ctx = make_ctx("nonexistent-vendor")
    results = check_cls().run(ctx)
    assert all(r.status in (Status.UNKNOWN, Status.SKIPPED) for r in results), \
        [(r.id, r.status) for r in results if r.status not in (Status.UNKNOWN, Status.SKIPPED)]


# ---------------------------------------------------------------- device info

def test_device_names():
    assert display_name({"ro.product.brand": "OPPO", "ro.vendor.oplus.market.name": "OPPO Reno7",
                         "ro.product.model": "CPH2363"}) == "OPPO Reno7"
    assert display_name({"ro.product.brand": "google", "ro.product.model": "Pixel 7"}) == "Google Pixel 7"
    assert display_name({"ro.product.brand": "Redmi", "ro.product.marketname": "Redmi Note 10"}) == "Redmi Note 10"


def test_oppo_identity(make_ctx):
    ctx = make_ctx("oppo")
    r = by_id(DeviceInfoCheck().run(ctx))
    assert r["device.identity"].value == "OPPO Reno7"
    assert ctx.cache["device_summary"]["vendor_ui"] == "ColorOS V13.1.0"
    assert r["device.bootloader"].status == Status.OK
    assert r["device.root"].status == Status.OK
    assert r["device.imei"].status == Status.SKIPPED  # Android 13


def test_samsung_one_ui_version(make_ctx):
    ctx = make_ctx("samsung")
    DeviceInfoCheck().run(ctx)
    assert ctx.cache["device_summary"]["vendor_ui"] == "One UI 5.1"


def test_xiaomi_unlocked_and_rooted(make_ctx):
    r = by_id(DeviceInfoCheck().run(make_ctx("xiaomi")))
    assert r["device.bootloader"].status == Status.WARNING
    assert r["device.root"].status == Status.WARNING
    assert "Magisk" in r["device.root"].details


def test_imei_android9(make_ctx):
    ctx = make_ctx("pixel", extra={"getprop": "[ro.build.version.sdk]: [28]\n[ro.product.model]: [X]\n"})
    r = by_id(DeviceInfoCheck().run(ctx))
    assert r["device.imei"].status == Status.OK
    assert r["device.imei"].value == "352456789012345"


# ---------------------------------------------------------------- battery

def test_pixel_battery(make_ctx):
    r = by_id(BatteryCheck().run(make_ctx("pixel")))
    assert r["battery.capacity"].status == Status.OK
    assert r["battery.capacity"].value == "91% of original"     # 3950 / 4355
    assert "charge_full" in r["battery.capacity"].details
    assert r["battery.cycles"].value == 212
    assert r["battery.temperature"].status == Status.OK
    assert r["battery.health"].status == Status.OK
    assert "battery.overridden" not in r


def test_samsung_battery_overridden_hot_and_no_capacity(make_ctx):
    r = by_id(BatteryCheck().run(make_ctx("samsung")))
    assert r["battery.overridden"].status == Status.WARNING
    assert r["battery.temperature"].status == Status.WARNING      # 41.2 C
    # charge_full without a design value and no learned capacity -> must be UNKNOWN
    assert r["battery.capacity"].status == Status.UNKNOWN
    assert r["battery.cycles"].status == Status.WARNING           # 870 cycles


def test_xiaomi_battery_worn(make_ctx):
    r = by_id(BatteryCheck().run(make_ctx("xiaomi")))
    assert r["battery.capacity"].status == Status.CRITICAL        # 3380/5000 = 67.6 %
    assert r["battery.voltage"].status == Status.WARNING          # 3.31 V at 31 %
    assert r["battery.charging"].kind.value == "info"


def test_oppo_battery_vendor_soh_preferred(make_ctx):
    r = by_id(BatteryCheck().run(make_ctx("oppo")))
    cap = r["battery.capacity"]
    assert cap.status == Status.WARNING                           # battery_soh = 76
    assert cap.value == "76% of original"
    assert "vendor state-of-health" in cap.details
    assert r["battery.cycles"].value == 455                       # battery_cc
    assert r["battery.charging"].status == Status.OK


def test_battery_implausible_capacity_is_unknown(make_ctx):
    ctx = make_ctx("pixel", extra={
        "for d in battery bms": "battery/charge_full=9000000\nbattery/charge_full_design=3000000\n"
                                "battery/voltage_now=4000000\n",
        "dumpsys batterystats": "",
    })
    r = by_id(BatteryCheck().run(ctx))
    assert r["battery.capacity"].status == Status.UNKNOWN
    assert "implausible" in r["battery.capacity"].details


def test_battery_dead_health_is_critical(make_ctx):
    ctx = make_ctx("pixel", extra={"dumpsys battery": "Current Battery Service state:\n  health: 4\n  level: 50\n"})
    r = by_id(BatteryCheck().run(ctx))
    assert r["battery.health"].status == Status.CRITICAL


# ---------------------------------------------------------------- storage

def test_pixel_storage(make_ctx):
    r = by_id(StorageCheck().run(make_ctx("pixel")))
    assert r["storage.internal"].status == Status.OK
    assert r["storage.health"].status == Status.OK
    assert r["storage.apps"].status == Status.OK
    assert r["storage.sdcard"].status == Status.SKIPPED


def test_samsung_storage_full_slow_with_sd(make_ctx):
    r = by_id(StorageCheck().run(make_ctx("samsung")))
    assert r["storage.internal"].status == Status.CRITICAL        # 3.8 % free
    assert r["storage.health"].status == Status.WARNING           # 312 ms latency
    assert r["storage.sdcard"].status == Status.OK


def test_readonly_data_is_critical(make_ctx):
    ctx = make_ctx("oppo", extra={"cat /proc/mounts": "/dev/block/dm-45 /data f2fs ro,seclabel 0 0\n"})
    r = by_id(StorageCheck().run(ctx))
    assert r["storage.health"].status == Status.CRITICAL


# ---------------------------------------------------------------- real capture: OPPO A3x (ColorOS 14)
# Captured from a real phone. power_supply is empty because SELinux blocks every node.

def test_real_oppo_a3x_identity(make_ctx):
    ctx = make_ctx("oppo_a3x_real")
    r = by_id(DeviceInfoCheck().run(ctx))
    assert r["device.identity"].value == "OPPO A3x"
    assert ctx.cache["device_summary"]["vendor_ui"] == "ColorOS 14.0"
    assert r["device.bootloader"].value == "Locked"


def test_real_oppo_a3x_battery(make_ctx):
    r = by_id(BatteryCheck().run(make_ctx("oppo_a3x_real")))
    cap = r["battery.capacity"]
    assert cap.status == Status.OK and cap.value == "85% of original"   # 4327 / 5100 learned
    assert "confidence: low" in cap.details
    assert r["battery.cycles"].status == Status.UNKNOWN
    assert "SELinux" in r["battery.cycles"].details
    assert r["battery.temperature"].value == "25.5 °C"
    m = {x.label: x for x in r["battery.charging"].metrics}
    # OPLUS block: charging current is reported negative on this phone
    assert m["Battery current (instant)"].value == -424
    assert "negative = charging" in m["Battery current (instant)"].source
    assert m["Charger input voltage"].value == 4.77
    assert "battery.overridden" not in r


def test_real_oppo_a3x_storage(make_ctx):
    r = by_id(StorageCheck().run(make_ctx("oppo_a3x_real")))
    assert r["storage.internal"].status == Status.OK
    assert r["storage.sdcard"].value == "No SD card"
    labels = [m.label for m in r["storage.internal"].metrics]
    assert "System" not in labels          # 119 GB "System" > partition size: dropped
    assert r["storage.apps"].status == Status.OK
