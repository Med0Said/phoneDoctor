"""Parsers against saved sample outputs (no phone needed)."""
import pytest

from conftest import VENDORS, sample
from phonedoctor.core.adb import parse_devices
from phonedoctor.core.parsers.battery import (parse_batterystats_capacity, parse_dumpsys_battery,
                                              parse_power_supply_dump, parse_uevent)
from phonedoctor.core.parsers.props import parse_getprop, parse_service_call_string, parse_uptime
from phonedoctor.core.parsers.storage import (find_mount, parse_df, parse_diskstats,
                                              parse_mounts_readonly, parse_sm_volumes)


@pytest.mark.parametrize("vendor", VENDORS)
def test_getprop_all_vendors(vendor):
    props = parse_getprop(sample(vendor, "getprop.txt"))
    assert props["ro.build.version.sdk"].isdigit()
    assert props["ro.product.model"]


def test_getprop_empty_and_garbage():
    assert parse_getprop("") == {}
    assert parse_getprop("error: closed\n") == {}


def test_getprop_crlf():
    assert parse_getprop("[a.b]: [1]\r\n[c]: []\r\n") == {"a.b": "1", "c": ""}


@pytest.mark.parametrize("vendor", VENDORS)
def test_dumpsys_battery_all_vendors(vendor):
    d = parse_dumpsys_battery(sample(vendor, "dumpsys_battery.txt"))
    assert d["level"].isdigit()
    assert d["health_text"] == "Good"


def test_dumpsys_battery_overridden_flag():
    d = parse_dumpsys_battery(sample("samsung", "dumpsys_battery.txt"))
    assert d["updates_stopped"] is True
    assert d["plugged"] == ["AC"]
    assert d["status_text"] == "Charging"
    # vendor duplicates with different case must not override the first value
    assert d["charge counter"] == "2210000"


def test_dumpsys_battery_unplugged():
    d = parse_dumpsys_battery(sample("xiaomi", "dumpsys_battery.txt"))
    assert d["plugged"] == []
    assert d["status_text"] == "Discharging"
    assert d["updates_stopped"] is False


def test_power_supply_drops_empty_values():
    ps = parse_power_supply_dump(sample("pixel", "power_supply.txt"))
    assert ps["battery"]["charge_full"] == "3950000"   # later empty line ignored
    ps = parse_power_supply_dump(sample("oppo", "power_supply.txt"))
    assert "charge_type" not in ps["battery"]
    assert ps["battery"]["battery_soh"] == "76"


def test_power_supply_bms_supply():
    ps = parse_power_supply_dump(sample("xiaomi", "power_supply.txt"))
    assert ps["bms"]["charge_full_design"] == "5000000"


def test_uevent():
    assert parse_uevent("POWER_SUPPLY_NAME=battery\nPOWER_SUPPLY_CYCLE_COUNT=12\nPOWER_SUPPLY_X=\n") == {
        "name": "battery", "cycle_count": "12"}


def test_batterystats_capacity():
    b = parse_batterystats_capacity(sample("pixel", "batterystats.txt"))
    assert b == {"estimated": 4355, "last_learned": 3950, "min_learned": 3900, "max_learned": 4010}
    assert parse_batterystats_capacity("") == {}


def test_df_pixel_data():
    e = find_mount(parse_df(sample("pixel", "df.txt")), "/data")
    assert e.total_kb == 119199880 and e.avail_kb == 20646620


def test_df_wrapped_filesystem_name():
    entries = parse_df(sample("samsung", "df.txt"))
    data = find_mount(entries, "/data")
    assert data is not None and data.filesystem.endswith("userdata")
    assert find_mount(entries, "/mnt/media_rw/3A2B-1C4D") is not None


def test_diskstats_full():
    d = parse_diskstats(sample("pixel", "diskstats.txt"))
    assert d["latency_ms"] == 1
    assert d["write_speed_kbs"] == 41231
    assert d["data_total_kb"] == 119199880
    assert d["sizes"]["Photos"] == 31234567890
    assert d["apps"][1] == ("com.whatsapp", 98765432, 4123456789, 123456789)


def test_diskstats_minimal():
    d = parse_diskstats(sample("xiaomi", "diskstats.txt"))
    assert d["latency_ms"] == 4 and d["apps"] == []


def test_sm_volumes():
    v = parse_sm_volumes(sample("samsung", "sm_volumes.txt"))
    assert {"id": "public:179,65", "state": "mounted", "uuid": "3A2B-1C4D"} in v


def test_mounts_readonly():
    assert parse_mounts_readonly("/dev/x /data ext4 ro,seclabel 0 0", "/data") is True
    assert parse_mounts_readonly("/dev/x /data ext4 rw,seclabel 0 0", "/data") is False
    assert parse_mounts_readonly("", "/data") is None


def test_adb_devices_states():
    devs = {d.serial: d for d in parse_devices(sample("adb", "devices_multi.txt"))}
    assert devs["28131FDH2000AB"].ready and devs["28131FDH2000AB"].model == "Pixel 7"
    assert devs["R5CR1234ABC"].state == "unauthorized"
    assert devs["emulator-5554"].state == "offline"
    assert devs["0123456789ABCDEF"].state == "no permissions"
    assert len(devs) == 4


def test_adb_devices_empty():
    assert parse_devices("List of devices attached\n\n") == []


def test_service_call_imei():
    assert parse_service_call_string(sample("adb", "service_call_imei.txt")) == "352456789012345"


def test_service_call_permission_denied():
    assert parse_service_call_string(sample("adb", "service_call_denied.txt")) is None
    assert parse_service_call_string("") is None


def test_uptime():
    assert parse_uptime("356521.44 1290112.20\n") == 356521.44
    assert parse_uptime("") is None


def test_adb_on_pc_preferred_over_bundled(monkeypatch, tmp_path):
    import phonedoctor.core.adb as adbmod
    monkeypatch.delenv("PHONEDOCTOR_ADB", raising=False)
    monkeypatch.setattr(adbmod.shutil, "which", lambda name: None)
    monkeypatch.setenv("ANDROID_HOME", str(tmp_path / "sdk"))
    monkeypatch.delenv("ANDROID_SDK_ROOT", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "nolocal"))
    monkeypatch.setattr(adbmod.Path, "home", classmethod(lambda cls: tmp_path / "nohome"))
    monkeypatch.setattr(adbmod, "bundled_dir", lambda: tmp_path / "bundle")
    monkeypatch.setattr(adbmod, "app_data_dir", lambda: tmp_path / "data")
    for d in ("sdk", "bundle"):
        p = tmp_path / d / "platform-tools" / adbmod.ADB_EXE
        p.parent.mkdir(parents=True)
        p.write_text("x")
    assert adbmod.find_adb() == tmp_path / "sdk" / "platform-tools" / adbmod.ADB_EXE
    (tmp_path / "sdk" / "platform-tools" / adbmod.ADB_EXE).unlink()
    assert adbmod.find_adb() == tmp_path / "bundle" / "platform-tools" / adbmod.ADB_EXE
