"""Battery: level, health, temperature, voltage, charging state, capacity, cycles."""
from __future__ import annotations

from ..models import CheckResult, Kind, Metric, Status
from ..parsers.battery import (parse_batterystats_capacity, parse_dumpsys_battery,
                               parse_power_supply_dump)
from ..units import (charge_to_mah, current_to_ma, is_micro_scale, temp_to_c, to_float,
                     voltage_to_v)
from .base import Check, ScanContext

# Only whitelisted, well-known nodes are read (never glob unknown driver files).
SUPPLIES = ("battery", "bms")
NODES = (
    "present", "status", "health", "capacity", "technology", "temp",
    "voltage_now", "voltage_max_design", "voltage_min_design", "current_now", "current_avg",
    "charge_full", "charge_full_design", "charge_counter", "charge_now", "cycle_count",
    "charge_type", "time_to_full_now", "energy_full", "energy_full_design",
    # vendor nodes (OPPO/OnePlus/realme, Samsung, others)
    "battery_fcc", "battery_soh", "battery_cc", "battery_rm", "design_capacity",
    "battery_cycle", "state_of_health", "soh",
)

CAP_WARN, CAP_CRIT = 80.0, 70.0
TEMP_WARN, TEMP_CRIT = 40.0, 45.0
CYCLES_WARN = 800
BATTERY_HEALTH_PAGE_HINT = (
    "For the manufacturer's own figure, check the phone's battery health page if it has one "
    "(ColorOS / realme UI: Settings > Battery > Battery health; Samsung: Settings > Battery > "
    "Battery information, or the Samsung Members app).")


def sysfs_read_cmd(supplies=SUPPLIES, nodes=NODES) -> str:
    return (
        f"for d in {' '.join(supplies)}; do for f in {' '.join(nodes)}; do "
        "p=/sys/class/power_supply/$d/$f; "
        "[ -f $p ] && echo \"$d/$f=$(cat $p 2>/dev/null | head -n 1)\"; "
        "done; done; true"
    )


def estimate_capacity(sysfs: dict[str, dict[str, str]], bstats: dict[str, float],
                      dumpsys: dict) -> tuple[float | None, str, list[Metric], str]:
    """Return (health_pct, source, metrics, confidence).

    Sources in order of preference:
      1. vendor state-of-health percentage (sysfs battery_soh / state_of_health)
      2. charge_full / charge_full_design from the fuel gauge (battery or bms)
      3. battery_fcc (OPPO-style full-charge capacity) vs a design figure
      4. batterystats "Last learned" vs "Estimated" capacity (rough)
    """
    metrics: list[Metric] = []
    candidates: list[tuple[float, str, str]] = []

    # 1. direct SOH
    for supply in SUPPLIES:
        node = sysfs.get(supply, {})
        for key in ("battery_soh", "state_of_health", "soh"):
            v = to_float(node.get(key))
            if v is not None and 1 <= v <= 110:
                metrics.append(Metric("State of health (vendor)", v, "%", ">= 80 %",
                                      source=f"/sys/class/power_supply/{supply}/{key}"))
                candidates.append((v, f"vendor state-of-health ({supply}/{key})", "high"))
    for k, v in dumpsys.items():
        if isinstance(v, str) and ("state of health" in k or k in ("soh", "battery health percentage")):
            f = to_float(v.rstrip("%"))
            if f is not None and 1 <= f <= 110:
                metrics.append(Metric("State of health (dumpsys)", f, "%", ">= 80 %", source="dumpsys battery"))
                candidates.append((f, "dumpsys battery state of health", "high"))

    # 2. charge_full vs design
    design_mah = None
    for supply in SUPPLIES:
        node = sysfs.get(supply, {})
        micro = is_micro_scale(node.get("voltage_now") or sysfs.get("battery", {}).get("voltage_now"))
        full = charge_to_mah(node.get("charge_full"), micro)
        design = charge_to_mah(node.get("charge_full_design"), micro)
        if design:
            design_mah = design_mah or design
            metrics.append(Metric("Design capacity", round(design), "mAh",
                                  source=f"/sys/class/power_supply/{supply}/charge_full_design"))
        if full:
            metrics.append(Metric("Full-charge capacity", round(full), "mAh",
                                  source=f"/sys/class/power_supply/{supply}/charge_full"))
        if full and design:
            candidates.append((100 * full / design, f"fuel gauge charge_full/charge_full_design ({supply})", "high"))

    # 3. OPPO-style battery_fcc
    for supply in SUPPLIES:
        node = sysfs.get(supply, {})
        fcc = charge_to_mah(node.get("battery_fcc"))  # mAh on OPPO, auto-detects uAh
        vendor_design = charge_to_mah(node.get("design_capacity"))
        if vendor_design:
            design_mah = design_mah or vendor_design
            metrics.append(Metric("Design capacity (vendor)", round(vendor_design), "mAh",
                                  source=f"/sys/class/power_supply/{supply}/design_capacity"))
        if fcc:
            metrics.append(Metric("Full-charge capacity (vendor)", round(fcc), "mAh",
                                  source=f"/sys/class/power_supply/{supply}/battery_fcc"))
            ref = vendor_design or design_mah or bstats.get("estimated")
            if ref:
                candidates.append((100 * fcc / ref, f"vendor battery_fcc vs design {round(ref)} mAh", "medium"))

    # 4. batterystats learned capacity
    est, learned = bstats.get("estimated"), bstats.get("last_learned")
    if est:
        metrics.append(Metric("Rated capacity (power profile)", round(est), "mAh", source="dumpsys batterystats"))
    if learned:
        metrics.append(Metric("Last learned capacity", round(learned), "mAh", source="dumpsys batterystats"))
    if est and learned and est > 0:
        candidates.append((100 * learned / est, "batterystats learned vs rated capacity", "low"))

    for pct, source, conf in candidates:
        if 30 <= pct <= 110:
            return round(min(pct, 100.0), 1), source, metrics, conf
    if candidates:
        pct, source, _ = candidates[0]
        return None, f"implausible reading {pct:.0f}% from {source}", metrics, "none"
    return None, "", metrics, "none"


def find_cycles(sysfs: dict[str, dict[str, str]], bstats: dict[str, float], dumpsys: dict) -> tuple[int | None, str]:
    for supply in SUPPLIES:
        node = sysfs.get(supply, {})
        for key in ("cycle_count", "battery_cc", "battery_cycle"):
            v = to_float(node.get(key))
            if v is not None and 0 <= v < 10_000:
                return int(v), f"/sys/class/power_supply/{supply}/{key}"
    for k, v in dumpsys.items():
        if isinstance(v, str) and "cycle" in k:
            f = to_float(v)
            if f is not None and 0 <= f < 10_000:
                return int(f), f"dumpsys battery ({k})"
    if "cycles" in bstats:
        return int(bstats["cycles"]), "dumpsys batterystats"
    return None, ""


class BatteryCheck(Check):
    id = "battery"
    category = "battery"
    title = "Battery"

    def run(self, ctx: ScanContext) -> list[CheckResult]:
        ds = parse_dumpsys_battery(ctx.shell_text("dumpsys battery"))
        sysfs = parse_power_supply_dump(ctx.shell_text(sysfs_read_cmd(), timeout=15))
        bstats = parse_batterystats_capacity(
            ctx.shell_text("dumpsys batterystats | grep -iE 'battery capacity|cycle'", timeout=60))
        ctx.cache["battery_dumpsys"] = ds
        ctx.cache["battery_sysfs"] = sysfs

        results: list[CheckResult] = []
        if not ds and not sysfs:
            return [self.unknown("", "Battery", "Neither dumpsys battery nor power_supply could be read.")]
        if ds.get("updates_stopped"):
            results.append(self.result(
                "overridden", "Battery reporting", Status.WARNING, value="Values overridden",
                kind=Kind.SOFTWARE,
                details="dumpsys battery shows 'UPDATES STOPPED': someone ran `dumpsys battery set`, "
                        "so level/charging values may be fake.",
                recommendation="Restart the phone (or run `adb shell dumpsys battery reset`) and scan again."))
        results.append(self._level(ds, sysfs))
        results.append(self._health(ds, sysfs))
        results.append(self._temperature(ds, sysfs))
        results.append(self._voltage(ds, sysfs))
        results.append(self._charging(ds, sysfs))
        results.append(self._capacity(sysfs, bstats, ds))
        results.append(self._cycles(sysfs, bstats, ds))
        return results

    # ------------------------------------------------------------------
    def _level(self, ds, sysfs) -> CheckResult:
        level = to_float(ds.get("level"))
        scale = to_float(ds.get("scale")) or 100
        src = "dumpsys battery"
        if level is None:
            level, src = to_float(sysfs.get("battery", {}).get("capacity")), "sysfs capacity"
            scale = 100
        if level is None:
            return self.unknown("level", "Charge level", "Battery level not readable.", Kind.INFO)
        pct = round(100 * level / scale)
        return self.result("level", "Charge level", Status.OK, value=f"{pct}%", kind=Kind.INFO,
                           metrics=[Metric("Level", pct, "%", source=src)])

    def _health(self, ds, sysfs) -> CheckResult:
        text = ds.get("health_text") or sysfs.get("battery", {}).get("health")
        title = "Battery health status"
        if not text:
            return self.unknown("health", title, "Health flag not reported.")
        t = text.lower().replace("_", " ")
        m = [Metric("Reported health", text, source="dumpsys battery" if ds.get("health_text") else "sysfs health")]
        if t == "good":
            return self.result("health", title, Status.OK, value="Good", metrics=m,
                               details="The battery driver reports no fault. This flag does not measure capacity wear.")
        if t in ("overheat", "dead", "over voltage", "unspecified failure", "overvoltage"):
            return self.result("health", title, Status.CRITICAL, value=text, metrics=m,
                               details=f"Driver reports health = {text}.",
                               recommendation="The battery reports a fault. Stop charging if it is hot or swollen "
                                              "and have the battery checked or replaced by a technician.")
        if t == "cold":
            return self.result("health", title, Status.WARNING, value=text, metrics=m,
                               recommendation="The battery is too cold. Let the phone warm up to room temperature.")
        return self.unknown("health", title, f"Driver reports '{text}', which is not a definite status.")

    def _temperature(self, ds, sysfs) -> CheckResult:
        t = temp_to_c(ds.get("temperature"), deci=True)
        src = "dumpsys battery"
        if t is None:
            t, src = temp_to_c(sysfs.get("battery", {}).get("temp")), "sysfs temp"
        title = "Battery temperature"
        if t is None:
            return self.unknown("temperature", title, "Temperature not readable.")
        m = [Metric("Temperature", t, "°C", "10–40 °C", source=src)]
        if t > TEMP_CRIT:
            return self.result("temperature", title, Status.CRITICAL, value=f"{t} °C", metrics=m,
                               details=f"Above {TEMP_CRIT} °C.",
                               recommendation="The battery is very hot. Unplug the charger, close heavy apps and let "
                                              "the phone cool down. Repeated overheating damages the battery.")
        if t > TEMP_WARN:
            return self.result("temperature", title, Status.WARNING, value=f"{t} °C", metrics=m,
                               details=f"Above {TEMP_WARN} °C.",
                               recommendation="The battery is warm. Avoid charging under heavy use or in the sun.")
        if t < 0:
            return self.result("temperature", title, Status.WARNING, value=f"{t} °C", metrics=m,
                               recommendation="The battery is below freezing. Warm the phone up before charging.")
        return self.result("temperature", title, Status.OK, value=f"{t} °C", metrics=m)

    def _voltage(self, ds, sysfs) -> CheckResult:
        v = voltage_to_v(ds.get("voltage"))
        src = "dumpsys battery"
        if v is None:
            v, src = voltage_to_v(sysfs.get("battery", {}).get("voltage_now")), "sysfs voltage_now"
        title = "Battery voltage"
        if v is None:
            return self.unknown("voltage", title, "Voltage not readable.")
        cells = 2 if v > 6 else 1
        per_cell = v / cells
        level = to_float(ds.get("level"))
        normal = "3.4–4.5 V" if cells == 1 else "6.8–9.0 V (2 cells)"
        m = [Metric("Voltage", v, "V", normal, source=src)]
        note = " Dual-cell pack detected (value is for 2 cells in series)." if cells == 2 else ""
        if per_cell > 4.55:
            return self.result("voltage", title, Status.WARNING, value=f"{v} V", metrics=m,
                               details=f"{per_cell:.2f} V per cell is above the normal maximum.{note}",
                               recommendation="The battery voltage is unusually high. If this repeats, have the "
                                              "charging circuit checked.")
        if per_cell < 3.4 and level is not None and level > 20:
            return self.result("voltage", title, Status.WARNING, value=f"{v} V", metrics=m,
                               details=f"{per_cell:.2f} V per cell at {level:.0f}% charge: voltage sags more than "
                                       f"expected, a common sign of a worn battery.{note}",
                               recommendation="The battery voltage is low for its charge level. The battery may be "
                                              "worn; watch for sudden shutdowns.")
        return self.result("voltage", title, Status.OK, value=f"{v} V", metrics=m, details=note.strip())

    def _charging(self, ds, sysfs) -> CheckResult:
        status = ds.get("status_text") or sysfs.get("battery", {}).get("status")
        plugged = ds.get("plugged") or []
        title = "Charging state"
        if not status and "ac powered" not in ds:
            return self.unknown("charging", title, "Charging state not readable.", Kind.INFO)
        micro = True  # dumpsys reports max charging current/voltage in uA/uV
        max_ma = current_to_ma(ds.get("max charging current"), micro)
        max_v = voltage_to_v(ds.get("max charging voltage"))
        metrics = [Metric("Status", status), Metric("Power source", ", ".join(plugged) or "none")]
        if max_ma:
            metrics.append(Metric("Max charging current (negotiated)", max_ma, "mA", source="dumpsys battery"))
        if max_v:
            metrics.append(Metric("Max charging voltage", max_v, "V", source="dumpsys battery"))
        if max_ma and max_v:
            metrics.append(Metric("Max charging power (negotiated)", round(max_ma * max_v / 1000, 1), "W"))
        ctype = sysfs.get("battery", {}).get("charge_type")
        if ctype:
            metrics.append(Metric("Charge type", ctype, source="sysfs charge_type"))
        # ColorOS / OPLUS extra block in dumpsys battery
        chg_v = voltage_to_v(ds.get("charger voltage"))
        if chg_v:
            metrics.append(Metric("Charger input voltage", chg_v, "V", source="dumpsys battery (OPLUS)"))
        cur = to_float(ds.get("battery current"))
        if cur is not None:
            note = ""
            if status and status.lower() == "charging" and cur < 0:
                note = "negative = charging on this device"
            elif status and status.lower() == "discharging" and cur > 0:
                note = "positive = discharging on this device"
            metrics.append(Metric("Battery current (instant)", round(cur), "mA",
                                  source="dumpsys battery (OPLUS)" + (f"; {note}" if note else "")))
        if "chargefastcharger" in ds:
            metrics.append(Metric("Fast charging active", ds["chargefastcharger"], source="dumpsys battery (OPLUS)"))
        value = f"{status or '?'}" + (f" via {', '.join(plugged)}" if plugged else "")
        if plugged and status and status.lower() == "discharging":
            return self.result("charging", title, Status.WARNING, value=value, kind=Kind.HARDWARE,
                               metrics=metrics,
                               details="A power source is connected but the battery is discharging.",
                               recommendation="The phone is plugged in but not charging. A computer USB port may be too "
                                              "weak; if a wall charger does the same, try another cable and check the "
                                              "port for dirt. The Charging test (later stage) measures this precisely.")
        return self.result("charging", title, Status.OK, value=value, kind=Kind.INFO, metrics=metrics)

    def _capacity(self, sysfs, bstats, ds) -> CheckResult:
        pct, source, metrics, conf = estimate_capacity(sysfs, bstats, ds)
        title = "Battery capacity (wear)"
        if pct is None:
            if source:
                why = f"Capacity data looked unreliable: {source}."
            elif metrics:
                why = ("Some capacity figures are reported (see table) but no reliable pair of design and "
                       "current capacity is available without root, so wear cannot be calculated.")
            else:
                why = "This phone does not expose battery capacity to ADB without root."
            r = self.unknown("capacity", title, why)
            r.metrics = metrics
            r.recommendation = BATTERY_HEALTH_PAGE_HINT
            return r
        metrics.insert(0, Metric("Estimated remaining capacity", pct, "%", ">= 80 %"))
        details = f"Source: {source} (confidence: {conf})."
        if conf == "low":
            details += (" Android's learned capacity is a rough estimate and can be off by several percent. "
                        + BATTERY_HEALTH_PAGE_HINT)
        if pct < CAP_CRIT:
            st, rec = Status.CRITICAL, ("The battery has lost a lot of its capacity. Replacing it will restore "
                                        "battery life and reduce unexpected shutdowns.")
        elif pct < CAP_WARN:
            st, rec = Status.WARNING, ("The battery is worn. Expect shorter battery life; consider a replacement "
                                       "if it does not last a day.")
        else:
            st, rec = Status.OK, ""
        return self.result("capacity", title, st, value=f"{pct:.0f}% of original", metrics=metrics,
                           details=details, recommendation=rec)

    def _cycles(self, sysfs, bstats, ds) -> CheckResult:
        cycles, src = find_cycles(sysfs, bstats, ds)
        title = "Charge cycles"
        if cycles is None:
            why = "Cycle count is not exposed on this device."
            if not sysfs:
                why = ("The phone's security policy (SELinux) blocks the battery files in "
                       "/sys/class/power_supply, where the cycle count is kept. It needs root on this device.")
            return self.unknown("cycles", title, why)
        m = [Metric("Charge cycles", cycles, "", f"< {CYCLES_WARN}", source=src)]
        if cycles >= CYCLES_WARN:
            return self.result("cycles", title, Status.WARNING, value=cycles, metrics=m,
                               details="Most phone batteries are rated for 500–800 full cycles before dropping to about 80%.",
                               recommendation="The battery has been through many charge cycles; plan for a replacement.")
        return self.result("cycles", title, Status.OK, value=cycles, metrics=m)
