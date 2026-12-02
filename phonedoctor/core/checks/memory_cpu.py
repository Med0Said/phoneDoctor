"""Memory and CPU: RAM, swap, CPU cores/frequencies, load, thermal state."""
from __future__ import annotations

from ..models import CheckResult, Kind, Metric, Status
from ..parsers.logcat import scan
from ..parsers.system import (THERMAL_STATUS, parse_cpu_loop, parse_loadavg, parse_meminfo,
                              parse_thermal_loop, parse_thermalservice)
from ..units import human_bytes
from .base import Check, ScanContext

CPU_CMD = ("for c in /sys/devices/system/cpu/cpu[0-9]*; do echo \"$c $(cat $c/online 2>/dev/null) "
           "$(cat $c/cpufreq/cpuinfo_min_freq 2>/dev/null) $(cat $c/cpufreq/cpuinfo_max_freq 2>/dev/null) "
           "$(cat $c/cpufreq/scaling_cur_freq 2>/dev/null) $(cat $c/cpufreq/scaling_max_freq 2>/dev/null)\"; done")
THERMAL_CMD = ("for z in /sys/class/thermal/thermal_zone*; do echo \"$z $(cat $z/type 2>/dev/null) "
               "$(cat $z/temp 2>/dev/null)\"; done")

MEM_AVAIL_WARN_PCT = 8.0
HOT_WARN_C, HOT_CRIT_C = 75.0, 90.0
# zones that are not real temperatures or are expected to read high
IGNORE_ZONES = ("pmic", "vbat", "ibat", "soc", "bcl", "socd", "vph", "qfprom", "-lowf", "limits")


class MemoryCpuCheck(Check):
    id = "memory"
    category = "memory"
    title = "Memory & CPU"

    def run(self, ctx: ScanContext) -> list[CheckResult]:
        return [self._ram(ctx), self._cpu(ctx), self._thermal(ctx), self._load(ctx)]

    def _ram(self, ctx: ScanContext) -> CheckResult:
        mi = parse_meminfo(ctx.shell_text("cat /proc/meminfo"))
        title = "RAM"
        total = mi.get("MemTotal")
        if not total:
            return self.unknown("ram", title, "/proc/meminfo not readable.", Kind.SOFTWARE)
        avail = mi.get("MemAvailable")
        metrics = [Metric("Total RAM", human_bytes(total * 1024), source="/proc/meminfo")]
        if avail is not None:
            metrics.append(Metric("Available now", f"{human_bytes(avail * 1024)} ({100 * avail / total:.0f}%)",
                                  normal=f">= {MEM_AVAIL_WARN_PCT:.0f} %"))
        if mi.get("SwapTotal"):
            used = mi["SwapTotal"] - mi.get("SwapFree", 0)
            metrics.append(Metric("Swap (zram) used", f"{human_bytes(used * 1024)} of {human_bytes(mi['SwapTotal'] * 1024)}"))
        lc = ctx.logcat()
        kills = scan(lc, r"^lowmemorykiller: Kill '|^lmkd: Kill '|ActivityManager: Killing .*: (lmk|low memory)",
                     levels="IWE") if lc.available else None
        if kills:
            metrics.append(Metric("Apps closed for low memory (recent log)", kills.count,
                                  source=f"logcat {lc.window()}"))
        value = f"{human_bytes(total * 1024)} total"
        if avail is not None:
            value += f", {human_bytes(avail * 1024)} free"
        if avail is not None and 100 * avail / total < MEM_AVAIL_WARN_PCT:
            return self.result("ram", title, Status.WARNING, value=value, kind=Kind.SOFTWARE, metrics=metrics,
                               details=f"Only {100 * avail / total:.1f}% of RAM is available right now.",
                               recommendation="Memory is nearly full, which makes the phone slow and closes apps. "
                                              "Close unused apps or restart the phone; if it stays like this, "
                                              "look for apps running in the background.")
        return self.result("ram", title, Status.OK, value=value, kind=Kind.SOFTWARE, metrics=metrics)

    def _cpu(self, ctx: ScanContext) -> CheckResult:
        cpus = parse_cpu_loop(ctx.shell_text(CPU_CMD, timeout=15))
        title = "CPU"
        if not cpus:
            return self.unknown("cpu", title, "CPU information not readable.", Kind.INFO)
        clusters: dict[int, list[int]] = {}
        for c in cpus:
            if c["max_khz"]:
                clusters.setdefault(c["max_khz"], []).append(c["cpu"])
        metrics = [Metric("Cores", len(cpus), source="/sys/devices/system/cpu")]
        for fmax, ids in sorted(clusters.items()):
            metrics.append(Metric(f"Cluster cpu{ids[0]}–{ids[-1]}", f"{len(ids)} × up to {fmax / 1e6:.2f} GHz"))
        offline = [c["cpu"] for c in cpus if c["online"] == 0]
        if offline:
            metrics.append(Metric("Cores parked right now", ", ".join(f"cpu{i}" for i in offline),
                                  source="normal power saving"))
        capped = [c for c in cpus if c["max_khz"] and c["scaling_max_khz"] and c["scaling_max_khz"] < c["max_khz"] * 0.8]
        ctx.cache["cpu_capped"] = bool(capped)
        if capped:
            metrics.append(Metric("Cores limited below their maximum speed",
                                  ", ".join(f"cpu{c['cpu']} ({c['scaling_max_khz'] / 1e6:.2f}/{c['max_khz'] / 1e6:.2f} GHz)"
                                            for c in capped),
                                  source="scaling_max_freq < cpuinfo_max_freq"))
        soc = ctx.getprop().get("ro.soc.model") or ctx.getprop().get("ro.board.platform")
        value = f"{len(cpus)} cores" + (f" ({soc})" if soc else "")
        return self.result("cpu", title, Status.OK, value=value, kind=Kind.INFO, metrics=metrics,
                           details=("Some cores are capped below their top speed, usually by thermal or battery "
                                    "saver limits (see Thermal)." if capped else ""))

    def _thermal(self, ctx: ScanContext) -> CheckResult:
        title = "Thermal state"
        ts = parse_thermalservice(ctx.shell_text("dumpsys thermalservice"))
        zones = parse_thermal_loop(ctx.shell_text(THERMAL_CMD, timeout=15))
        real = [(n, t) for n, t in zones if not any(k in n.lower() for k in IGNORE_ZONES)]
        metrics: list[Metric] = []
        status_code = ts.get("status")
        if status_code is not None:
            metrics.append(Metric("System thermal status", THERMAL_STATUS.get(status_code, status_code),
                                  normal="None", source="dumpsys thermalservice"))
        if ts["cooling_active"]:
            metrics.append(Metric("Active cooling (throttling)",
                                  ", ".join(f"{n}={v}" for n, v in ts["cooling_active"])))
        hottest = max(real, key=lambda z: z[1]) if real else None
        if real:
            for n, t in sorted(real, key=lambda z: -z[1])[:6]:
                metrics.append(Metric(f"Sensor {n}", t, "°C", source="/sys/class/thermal"))
        if status_code is None and not real:
            return self.unknown("thermal", title, "No thermal data readable.")
        value = THERMAL_STATUS.get(status_code, "?") if status_code is not None else "?"
        if hottest:
            value += f", hottest {hottest[1]:.0f} °C ({hottest[0]})"
        if (status_code or 0) >= 4 or (hottest and hottest[1] >= HOT_CRIT_C):
            return self.result("thermal", title, Status.CRITICAL, value=value, metrics=metrics,
                               details="The phone reports a critical thermal state.",
                               recommendation="The phone is overheating. Stop using it, unplug it and let it cool. "
                                              "If it overheats when idle, a component may be failing.")
        if (status_code or 0) >= 2 or ts["cooling_active"] or (hottest and hottest[1] >= HOT_WARN_C):
            return self.result("thermal", title, Status.WARNING, value=value, metrics=metrics,
                               details="The phone is warm enough to slow itself down (thermal throttling).",
                               recommendation="The phone is hot and slowing itself down. Avoid heavy games or "
                                              "charging while using it, and remove a thick case.")
        return self.result("thermal", title, Status.OK, value=value, metrics=metrics,
                           details="No throttling active." if status_code is not None else "")

    def _load(self, ctx: ScanContext) -> CheckResult:
        la = parse_loadavg(ctx.shell_text("cat /proc/loadavg"))
        title = "System load"
        if la is None:
            return self.unknown("load", title, "/proc/loadavg not readable.", Kind.INFO)
        return self.result("load", title, Status.OK, value=f"{la[0]:.2f} / {la[1]:.2f} / {la[2]:.2f}",
                           kind=Kind.INFO,
                           metrics=[Metric("Load average 1 / 5 / 15 min", f"{la[0]:.2f} / {la[1]:.2f} / {la[2]:.2f}",
                                           source="/proc/loadavg")],
                           details="Load includes processes waiting for storage, so it is only a rough activity hint.")
