"""Sensors: list, missing hardware, and recent-reading analysis."""
from __future__ import annotations

from ..models import CheckResult, Kind, Metric, Status
from ..parsers.sensors import Sensor, is_stuck, parse_sensorservice, varies
from .base import Check, ScanContext

# feature flag -> (sensor type suffix, label)
FEATURE_SENSORS = {
    "android.hardware.sensor.accelerometer": ("accelerometer", "Accelerometer"),
    "android.hardware.sensor.gyroscope": ("gyroscope", "Gyroscope"),
    "android.hardware.sensor.compass": ("magnetic_field", "Magnetometer (compass)"),
    "android.hardware.sensor.light": ("light", "Light sensor"),
    "android.hardware.sensor.proximity": ("proximity", "Proximity sensor"),
    "android.hardware.sensor.barometer": ("pressure", "Barometer"),
    "android.hardware.sensor.relative_humidity": ("relative_humidity", "Humidity sensor"),
    "android.hardware.sensor.ambient_temperature": ("ambient_temperature", "Temperature sensor"),
    "android.hardware.sensor.stepcounter": ("step_counter", "Step counter"),
    "android.hardware.sensor.heartrate": ("heart_rate", "Heart-rate sensor"),
}
# Sensors analysed one by one (main scan + reused by the liquid check later)
KEY_SENSORS = [
    ("accelerometer", "Accelerometer", True),
    ("gyroscope", "Gyroscope", True),
    ("magnetic_field", "Magnetometer (compass)", True),
    ("light", "Light sensor", False),
    ("proximity", "Proximity sensor", False),
    ("pressure", "Barometer", True),
    ("relative_humidity", "Humidity sensor", False),
]


def _physical(sensors: list[Sensor], short_type: str) -> list[Sensor]:
    return [s for s in sensors if s.short_type == short_type and "AOSP" not in s.vendor]


class SensorsCheck(Check):
    id = "sensors"
    category = "sensors"
    title = "Sensors"

    def run(self, ctx: ScanContext) -> list[CheckResult]:
        sensors = parse_sensorservice(ctx.shell_text("dumpsys sensorservice", timeout=30))
        ctx.cache["sensors"] = sensors
        if not sensors:
            return [self.unknown("list", "Sensor list", "dumpsys sensorservice returned no sensors.")]
        feats = ctx.features()
        results = [self._list(sensors), self._missing(sensors, feats)]
        for short, label, continuous in KEY_SENSORS:
            r = self._sensor(sensors, short, label, continuous, feats)
            if r:
                results.append(r)
        return results

    def _list(self, sensors: list[Sensor]) -> CheckResult:
        hw = [s for s in sensors if "AOSP" not in s.vendor]
        metrics = [Metric(s.name, s.short_type, source=s.vendor) for s in hw]
        return self.result("list", "Sensor list", Status.OK, value=f"{len(hw)} hardware sensors",
                           kind=Kind.INFO, metrics=metrics,
                           details=f"{len(sensors) - len(hw)} more are software sensors computed by Android.")

    def _missing(self, sensors: list[Sensor], feats: set[str]) -> CheckResult:
        title = "Declared sensors present"
        if not feats:
            return self.unknown("missing", title, "Could not read the phone's feature list.")
        declared = [(f, t, label) for f, (t, label) in FEATURE_SENSORS.items() if f in feats]
        missing = [label for _f, t, label in declared
                   if not any(s.short_type == t for s in sensors)]
        metrics = [Metric(label, "missing" if label in missing else "present") for _f, _t, label in declared]
        if missing:
            return self.result("missing", title, Status.CRITICAL, value=f"Missing: {', '.join(missing)}",
                               metrics=metrics,
                               details="The phone declares these sensors as built in, but the sensor service does "
                                       "not list them. The sensor or its connection has probably failed.",
                               recommendation="One or more sensors are not working at all (for example after a drop "
                                              "or liquid exposure). A repair shop can test or replace the sensor board.")
        return self.result("missing", title, Status.OK, value=f"All {len(declared)} declared sensors found",
                           metrics=metrics)

    def _sensor(self, sensors, short, label, continuous, feats) -> CheckResult | None:
        found = _physical(sensors, short)
        all_of_type = [s for s in sensors if s.short_type == short]
        if not all_of_type:
            return None  # not on this phone (missing ones are reported above)
        sub = f"s_{short}"
        real = [s for s in found if not s.virtual]
        if not real:
            s = (found or all_of_type)[0]
            return self.result(sub, label, Status.OK, value="Software-emulated", kind=Kind.INFO,
                               metrics=[Metric("Name", s.name, source=s.vendor)],
                               details=f"'{s.name}' ({s.vendor}) is computed from other sensors; this phone has "
                                       f"no physical {label.lower()}, so there is nothing to fail. Apps that need "
                                       "a real one (some VR / AR games) may work poorly.")
        s = real[0]
        note = ""
        m = [Metric("Name", s.name, source=s.vendor)]
        if s.events:
            last = s.events[-1]
            m.append(Metric("Recent readings", len(s.events), source=f"last at {s.last_wall}"))
            m.append(Metric("Last value", ", ".join(f"{v:g}" for v in last[:3])))
        if continuous and is_stuck(s):
            return self.result(sub, label, Status.WARNING, value="Readings frozen", metrics=m,
                               details=f"{len(s.events)} recent readings are all identical; a working "
                                       f"{label.lower()} always shows small changes.{note}",
                               recommendation=f"The {label.lower()} seems stuck. Restart the phone; if it persists, "
                                              "test it in the Hardware tests and consider a repair.")
        if s.events and (varies(s) or not continuous):
            return self.result(sub, label, Status.OK, value="Working (recent data)", metrics=m,
                               details=("Recent readings seen from this sensor." + note).strip())
        return self.result(sub, label, Status.UNKNOWN, value="Detected, no recent data", metrics=m,
                           details=("The sensor is listed but no app used it recently, so no readings could be "
                                    "checked. It can be tested live in the Hardware tests." + note).strip())
