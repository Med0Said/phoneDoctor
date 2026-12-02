"""Test helpers: a fake Device that answers shell commands from sample files."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from phonedoctor.core.adb import CommandResult, DeviceDisconnected  # noqa: E402
from phonedoctor.core.checks.base import ScanContext, ScanOptions  # noqa: E402

SAMPLES = Path(__file__).parent / "samples"
VENDORS = ["pixel", "samsung", "xiaomi", "oppo", "oppo_a3x_real"]


def sample(vendor: str, name: str) -> str:
    p = SAMPLES / vendor / name
    return p.read_text(encoding="utf-8") if p.exists() else ""


class FakeDevice:
    """Mimics core.adb.Device.shell() using files in tests/samples/<vendor>/."""

    def __init__(self, vendor: str, disconnect_after: int | None = None, extra: dict | None = None):
        self.vendor = vendor
        self.serial = f"FAKE-{vendor.upper()}"
        self.raw_sink = None
        self.calls: list[str] = []
        self.disconnect_after = disconnect_after
        self.extra = extra or {}

    def _answer(self, cmd: str) -> str:
        for prefix, text in self.extra.items():
            if cmd.startswith(prefix):
                return text
        if not (SAMPLES / self.vendor).is_dir():
            return ""   # a device where every command is blocked / empty
        s = lambda n: sample(self.vendor, n)  # noqa: E731
        if cmd == "getprop":
            return s("getprop.txt")
        if cmd == "dumpsys battery":
            return s("dumpsys_battery.txt")
        if cmd.startswith("for d in battery bms"):
            return s("power_supply.txt")
        if cmd.startswith("dumpsys batterystats | grep -iE"):
            return s("batterystats.txt")
        if cmd.startswith("df -k"):
            return s("df.txt")
        if cmd == "dumpsys diskstats":
            return s("diskstats.txt")
        if cmd.startswith("sm list-volumes"):
            return s("sm_volumes.txt")
        if cmd == "cat /proc/uptime":
            return "356521.44 1290112.20\n"
        if cmd == "cat /proc/mounts":
            return "/dev/block/dm-45 /data f2fs rw,lazytime,seclabel,nosuid,nodev 0 0\n"
        if cmd.startswith("command -v su"):
            return s("root.txt")
        if cmd == "pm list packages":
            pk = "package:com.android.settings\npackage:com.android.chrome\n"
            if self.vendor == "xiaomi":
                pk += "package:com.topjohnwu.magisk\n"
            return pk
        if cmd.startswith("service call iphonesubinfo"):
            return sample("adb", "service_call_imei.txt")
        # ---- stage 2
        if cmd.startswith("settings get "):
            key = cmd[len("settings get "):]
            for line in s("settings.txt").splitlines():
                if line.startswith(key + "="):
                    return line.split("=", 1)[1] + "\n"
            return "null\n"
        stage2 = [
            ("cat /proc/meminfo", "meminfo.txt"), ("for c in /sys/devices/system/cpu", "cpu.txt"),
            ("for z in /sys/class/thermal", "thermal_zones.txt"), ("dumpsys thermalservice", "thermalservice.txt"),
            ("cat /proc/loadavg", "loadavg.txt"), ("dumpsys display", "display.txt"), ("wm size", "wm.txt"),
            ("dumpsys power", "power.txt"), ("dumpsys sensorservice", "sensorservice.txt"),
            ("pm list features", "features.txt"), ("dumpsys wifi", "wifi.txt"),
            ("dumpsys bluetooth_manager", "bluetooth.txt"), ("dumpsys telephony.registry", "telephony.txt"),
            ("dumpsys nfc", "nfc.txt"), ("dumpsys location", "location.txt"), ("dumpsys usb", "usb.txt"),
            ("dumpsys media.camera", "camera.txt"), ("dumpsys media.audio_policy", "audio_policy.txt"),
            ("logcat ", "logcat.txt"),
            # ---- stage 3 (order matters: specific prefixes first)
            ("dumpsys batterystats | grep -A60", "power_use.txt"),
            ("dumpsys dropbox --print data_app_anr", "dropbox_data_app_anr.txt"),
            ("dumpsys dropbox --print data_app_crash", "dropbox_data_app_crash.txt"),
            ("dumpsys dropbox --print SYSTEM_RESTART", "dropbox_SYSTEM_RESTART.txt"),
            ("dumpsys dropbox", "dropbox.txt"),
            ("pm list packages -3 -i -U", "pm_user.txt"), ("pm list packages -s -U", "pm_system.txt"),
            ("pm list packages -d", "pm_disabled.txt"), ("dumpsys package packages", "permissions.txt"),
            ("getenforce", "getenforce.txt"), ("appops query-op", "appops_install.txt"),
            ("dumpsys device_policy", "device_policy.txt"), ("dmesg", "dmesg.txt"),
            ("su -c id", "su_id.txt"), ("su -c 'dmesg", "root_dmesg.txt"), ("su -c 'for f in", "root_flash.txt"),
        ]
        for prefix, name in stage2:
            if cmd.startswith(prefix):
                return s(name)
        return ""

    def shell(self, cmd: str, timeout=None) -> CommandResult:
        self.calls.append(cmd)
        if self.disconnect_after is not None and len(self.calls) > self.disconnect_after:
            raise DeviceDisconnected("device 'FAKE' not found")
        out = self._answer(cmd)
        return CommandResult(["adb", "shell", cmd], out, "", 0, 0.01)

    def is_connected(self) -> bool:
        return True


@pytest.fixture
def make_ctx():
    def _make(vendor: str, **kw) -> ScanContext:
        return ScanContext(device=FakeDevice(vendor, **kw), options=ScanOptions())
    return _make


def by_id(results):
    return {r.id: r for r in results}
