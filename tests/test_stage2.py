"""Stage 2 checks: memory/CPU, display, sensors, connectivity, camera/audio."""
import pytest

from conftest import FakeDevice, by_id, sample
from phonedoctor.core.checks.base import ScanContext, ScanOptions
from phonedoctor.core.checks.camera_audio import CameraAudioCheck
from phonedoctor.core.checks.connectivity import ConnectivityCheck
from phonedoctor.core.checks.display import DisplayCheck
from phonedoctor.core.checks.memory_cpu import MemoryCpuCheck
from phonedoctor.core.checks.sensors import SensorsCheck
from phonedoctor.core.models import Status
from phonedoctor.core.parsers.connectivity import parse_telephony_registry, parse_wifi
from phonedoctor.core.parsers.logcat import parse_logcat, scan
from phonedoctor.core.parsers.media import parse_audio_devices, parse_camera
from phonedoctor.core.parsers.sensors import is_stuck, parse_sensorservice
from phonedoctor.core.parsers.system import parse_thermalservice, thermal_to_c
from phonedoctor.core.redact import redact

STAGE2 = [MemoryCpuCheck, DisplayCheck, SensorsCheck, ConnectivityCheck, CameraAudioCheck]


def ctx_for(vendor="oppo_a3x_real", **extra):
    return ScanContext(device=FakeDevice(vendor, extra=extra), options=ScanOptions())


# ---------------------------------------------------------------- robustness

@pytest.mark.parametrize("check_cls", STAGE2)
def test_empty_device_never_ok(check_cls):
    results = check_cls().run(ctx_for("nonexistent-vendor"))
    bad = [(r.id, r.status) for r in results if r.status == Status.OK and r.kind.value != "info"]
    assert not bad, bad


@pytest.mark.parametrize("vendor", ["pixel", "samsung", "xiaomi", "oppo"])
@pytest.mark.parametrize("check_cls", STAGE2)
def test_vendors_without_stage2_samples_do_not_crash(vendor, check_cls):
    assert check_cls().run(ctx_for(vendor))


# ---------------------------------------------------------------- real OPPO A3x capture

def test_real_oppo_memory_cpu():
    r = by_id(MemoryCpuCheck().run(ctx_for()))
    assert r["memory.ram"].status == Status.OK and r["memory.ram"].value.startswith("3.5 GB")
    assert r["memory.cpu"].value == "8 cores (SM6115)"
    assert r["memory.thermal"].status == Status.OK
    assert "None" in r["memory.thermal"].value


def test_real_oppo_display():
    r = by_id(DisplayCheck().run(ctx_for()))
    assert r["display.panel"].value == "720 × 1604, 90 Hz"
    m = {x.label: x.value for x in r["display.panel"].metrics}
    assert m["Supported refresh rates"] == "60 Hz, 90 Hz"
    assert m["Approx. diagonal"] == "6.7"
    assert r["display.errors"].status == Status.UNKNOWN      # no logcat sample stored (privacy)


def test_real_oppo_sensors_pseudo_gyro():
    r = by_id(SensorsCheck().run(ctx_for()))
    assert r["sensors.missing"].status == Status.OK
    assert r["sensors.s_gyroscope"].value == "Software-emulated"
    assert r["sensors.s_accelerometer"].status == Status.OK
    assert r["sensors.s_proximity"].status == Status.OK


def test_real_oppo_connectivity():
    r = by_id(ConnectivityCheck().run(ctx_for()))
    assert r["connectivity.wifi"].value == "Connected, excellent signal"
    assert r["connectivity.bluetooth"].value == "Turned off"
    assert r["connectivity.mobile"].value == "2 SIM(s) in service"
    assert r["connectivity.nfc"].status == Status.SKIPPED
    assert r["connectivity.gps"].status == Status.OK          # from GNSS statistics, location off
    assert "4193 fixes" in r["connectivity.gps"].value


def test_real_oppo_camera_audio():
    r = by_id(CameraAudioCheck().run(ctx_for()))
    cams = r["camera_audio.cameras"]
    assert cams.status == Status.OK and cams.value == "2 camera(s)"
    labels = {m.label: m.value for m in cams.metrics}
    assert labels["Camera 0 (Rear)"].startswith("8.0 MP, flash")
    assert labels["Camera 1 (Front)"].startswith("5.0 MP")
    assert r["camera_audio.audio"].status == Status.OK


# ---------------------------------------------------------------- edge cases

SENSORS_FAULTY = """Sensor List:
0x00000001) bmi260 Accelerometer | Bosch | ver: 1 | type: android.sensor.accelerometer(1) | perm: n/a | flags: 0x0
\tcontinuous | minRate=1.00Hz | maxRate=400.00Hz | non-wakeUp |
0x00000002) bmp390 Pressure | Bosch | ver: 1 | type: android.sensor.pressure(6) | perm: n/a | flags: 0x0
\tcontinuous | non-wakeUp |
Fusion States:
Recent Sensor events:
bmi260 Accelerometer: last 6 events
\t 1 (ts=1.0, wall=10:00:00.000) 0.00, 0.00, 9.81,
\t 2 (ts=1.1, wall=10:00:00.100) 0.00, 0.00, 9.81,
\t 3 (ts=1.2, wall=10:00:00.200) 0.00, 0.00, 9.81,
\t 4 (ts=1.3, wall=10:00:00.300) 0.00, 0.00, 9.81,
\t 5 (ts=1.4, wall=10:00:00.400) 0.00, 0.00, 9.81,
\t 6 (ts=1.5, wall=10:00:00.500) 0.00, 0.00, 9.81,
"""
FEATURES = "feature:android.hardware.sensor.accelerometer\nfeature:android.hardware.sensor.proximity\n" \
           "feature:android.hardware.sensor.barometer\n"


def test_sensor_parser_and_stuck():
    sensors = parse_sensorservice(SENSORS_FAULTY)
    acc = next(s for s in sensors if s.short_type == "accelerometer")
    assert len(acc.events) == 6 and is_stuck(acc)


def test_missing_and_stuck_sensors_flagged():
    ctx = ctx_for("nonexistent-vendor", **{"dumpsys sensorservice": SENSORS_FAULTY, "pm list features": FEATURES})
    r = by_id(SensorsCheck().run(ctx))
    assert r["sensors.missing"].status == Status.CRITICAL
    assert "Proximity" in r["sensors.missing"].value
    assert r["sensors.s_accelerometer"].status == Status.WARNING     # frozen readings
    assert r["sensors.s_pressure"].status == Status.UNKNOWN          # listed, no recent data


def test_camera_missing_only_after_retries(monkeypatch):
    import phonedoctor.core.checks.camera_audio as ca
    monkeypatch.setattr(ca.time, "sleep", lambda s: None)
    real = sample("oppo_a3x_real", "camera.txt")
    empty = "Number of camera devices: 0\n== Camera error traces (0): ==\n"
    answers = iter([empty, real, real])

    class Flaky(FakeDevice):
        def _answer(self, cmd):
            if cmd.startswith("dumpsys media.camera"):
                return next(answers)
            return super()._answer(cmd)

    ctx = ScanContext(device=Flaky("oppo_a3x_real"), options=ScanOptions())
    r = by_id(CameraAudioCheck().run(ctx))
    # the provider restart is absorbed: reported OK after the second read, never CRITICAL
    assert r["camera_audio.cameras"].status == Status.OK


def test_camera_parser_blocks_by_order():
    cam = parse_camera(sample("oppo_a3x_real", "camera.txt"))
    assert cam["count"] == 2
    assert cam["cameras"]["0"]["facing"] == "BACK" and cam["cameras"]["0"]["flash"] is True
    assert cam["cameras"]["1"]["facing"] == "FRONT" and cam["cameras"]["1"]["mp"] == 5.0


def test_audio_parser():
    dev = parse_audio_devices(sample("oppo_a3x_real", "audio_policy.txt"))
    assert ("Speaker", "AUDIO_DEVICE_OUT_SPEAKER") in dev["output"]
    assert ("Built-In Mic", "AUDIO_DEVICE_IN_BUILTIN_MIC") in dev["input"]


def test_thermal_throttling_warning():
    ts = ("Thermal Status: 2\nCurrent cooling devices from HAL:\n"
          "\tCoolingDevice{mValue=3, mType=2, mName=cpufreq-cpu4}\n")
    assert parse_thermalservice(ts)["cooling_active"] == [("cpufreq-cpu4", 3)]
    r = by_id(MemoryCpuCheck().run(ctx_for("nonexistent-vendor", **{"dumpsys thermalservice": ts})))
    assert r["memory.thermal"].status == Status.WARNING


def test_thermal_units():
    assert thermal_to_c("37000") == 37.0
    assert thermal_to_c("355") == 35.5
    assert thermal_to_c("41") == 41.0
    assert thermal_to_c("-273000") is None


def test_sim_error_warning():
    gp = "[ro.build.version.sdk]: [33]\n[gsm.sim.state]: [CARD_IO_ERROR]\n"
    ctx = ctx_for("nonexistent-vendor", getprop=gp, **{"pm list features": "feature:android.hardware.telephony\n"})
    r = by_id(ConnectivityCheck().run(ctx))
    assert r["connectivity.mobile"].status == Status.WARNING


def test_nfc_declared_but_dead():
    ctx = ctx_for("nonexistent-vendor", **{"pm list features": "feature:android.hardware.nfc\n",
                                           "dumpsys nfc": "Can't find service: nfc\n"})
    r = by_id(ConnectivityCheck().run(ctx))
    assert r["connectivity.nfc"].status == Status.WARNING


def test_wifi_parser_disconnected():
    w = parse_wifi("Wi-Fi is enabled\nmWifiInfo SSID: <unknown ssid>, Supplicant state: DISCONNECTED, "
                   "Wi-Fi standard: 11ac, RSSI: -127, Link speed: -1Mbps, Frequency: -1MHz, Net ID: -1\n")
    assert w["state"] == "enabled" and w["rssi"] is None and w["link_mbps"] is None


def test_telephony_parser_real():
    slots = parse_telephony_registry(sample("oppo_a3x_real", "telephony.txt"))
    assert slots[0]["voice"] == "IN_SERVICE" and slots[0]["sig_rat"] == "LTE"
    assert slots[0]["rsrp"] < 0


# ---------------------------------------------------------------- logs & privacy

LOGCAT = """--------- beginning of crash
11-22 10:16:05.523   937   937 F libc    : Fatal signal 6 (SIGABRT) in tid 937 (init)
--------- beginning of main
12-02 22:29:52.437  5819  5819 E CHIUSECASE: [ERROR  ] Open dual calibration file error!
12-02 22:30:01.000  1000  1000 E Camera3-Device: Camera 0: Camera in error state
12-02 22:31:00.000  1000  1000 E AudioFlinger: loadHwModule() error -22 loading module a2dp
12-02 22:32:00.000  1000  1000 I wifi   : connected to 192.168.0.12 aa:bb:cc:dd:ee:ff
"""


def test_logcat_window_ignores_old_crash_buffer():
    lc = parse_logcat(LOGCAT)
    assert lc.window().startswith("12-02 22:29:52 to 12-02 22:32:00")
    assert lc.entries[0].buffer == "crash"


def test_camera_log_error_detected_but_calibration_noise_ignored():
    r = by_id(CameraAudioCheck().run(ctx_for("nonexistent-vendor", **{"logcat ": LOGCAT})))
    ce = r["camera_audio.camera_errors"]
    assert ce.status == Status.WARNING and ce.value == "1 error(s)"
    assert r["camera_audio.audio_errors"].status == Status.OK      # a2dp module error is noise


def test_redaction():
    t = redact('mWifiInfo SSID: "Home-5G", BSSID: aa:bb:cc:dd:ee:ff, IP: /192.168.0.4, '
               'Location[fused 36.806495,10.181532 acc=12] mCi=123456 imei 356938035643809 a@b.com')
    for leak in ("Home-5G", "aa:bb", "192.168", "36.806495", "123456", "356938035643809", "a@b.com"):
        assert leak not in t, leak


def test_scan_examples_are_redacted():
    m = scan(parse_logcat(LOGCAT), r"connected to")
    assert "192.168" not in m.examples[0] and "<mac>" in m.examples[0]


def test_redaction_keeps_timestamps_but_removes_ipv6():
    t = redact("12-02 22:25:57:849 USB UEVENT fe80::1c2d:3eff:fe4f:5a6b 2001:db8:0:0:0:0:2:1")
    assert "22:25:57:849" in t
    assert "fe80" not in t and "2001:db8" not in t
