"""Storage: internal space, partitions, per-app usage, SD card, basic health."""
from __future__ import annotations

import re

from ..models import CheckResult, Kind, Metric, Status
from ..parsers.storage import (find_mount, parse_df, parse_diskstats, parse_mounts_readonly,
                               parse_sm_volumes)
from ..units import human_bytes
from .base import Check, ScanContext

FREE_WARN_PCT, FREE_CRIT_PCT = 10.0, 5.0
FREE_CRIT_BYTES = 1 * 1024**3
LATENCY_WARN_MS = 200
SD_MOUNT = re.compile(r"^/storage/[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}$|^/mnt/media_rw/")
INTERESTING_MOUNTS = ("/", "/system", "/vendor", "/product", "/cache", "/data", "/metadata",
                      "/odm", "/my_product", "/my_heytap", "/my_stock")


class StorageCheck(Check):
    id = "storage"
    category = "storage"
    title = "Storage"

    def run(self, ctx: ScanContext) -> list[CheckResult]:
        df = parse_df(ctx.shell_text("df -k 2>/dev/null"))
        # Ask for /data explicitly: some devices hide it from the full listing.
        if not find_mount(df, "/data"):
            df += [e for e in parse_df(ctx.shell_text("df -k /data 2>/dev/null")) if e.mount == "/data"]
        diskstats = parse_diskstats(ctx.shell_text("dumpsys diskstats", timeout=60))
        results = [
            self._internal(df, diskstats),
            self._partitions(df),
            self._apps(diskstats),
            self._sdcard(ctx, df),
            self._health(ctx, diskstats),
        ]
        return results

    def _internal(self, df, ds) -> CheckResult:
        title = "Internal storage space"
        data = find_mount(df, "/data")
        if data and data.total_kb:
            total, avail, used = data.total_kb * 1024, data.avail_kb * 1024, data.used_kb * 1024
            src = "df /data"
        elif ds.get("data_total_kb"):
            total, avail = ds["data_total_kb"] * 1024, ds["data_free_kb"] * 1024
            used, src = total - avail, "dumpsys diskstats"
        else:
            return self.unknown("internal", title, "Neither df nor diskstats reported /data.", Kind.HARDWARE)
        free_pct = 100 * avail / total
        metrics = [
            Metric("Total (user data partition)", human_bytes(total), source=src),
            Metric("Used", human_bytes(used)),
            Metric("Free", f"{human_bytes(avail)} ({free_pct:.0f}%)", normal=f">= {FREE_WARN_PCT:.0f} % free"),
        ]
        cats = ds.get("sizes", {})
        for name in ("App", "App Data", "App Cache", "Photos", "Videos", "Audio", "Downloads", "System", "Other"):
            # Some builds report a "System" figure larger than the whole partition
            # (it counts the full chip); values that cannot fit are dropped.
            if name in cats and 0 <= cats[name] <= total:
                metrics.append(Metric(f"{name}", human_bytes(cats[name]), source="dumpsys diskstats"))
        value = f"{human_bytes(avail)} free of {human_bytes(total)}"
        if free_pct < FREE_CRIT_PCT or avail < FREE_CRIT_BYTES:
            return self.result("internal", title, Status.CRITICAL, value=value, kind=Kind.SOFTWARE, metrics=metrics,
                               details=f"Only {free_pct:.1f}% free.",
                               recommendation="Storage is almost full. This makes the phone slow and can stop "
                                              "updates and apps from working. Delete large videos, old downloads "
                                              "and unused apps, or move photos to a computer or cloud.")
        if free_pct < FREE_WARN_PCT:
            return self.result("internal", title, Status.WARNING, value=value, kind=Kind.SOFTWARE, metrics=metrics,
                               details=f"{free_pct:.1f}% free.",
                               recommendation="Storage is getting full. Free some space to keep the phone fast.")
        return self.result("internal", title, Status.OK, value=value, kind=Kind.SOFTWARE, metrics=metrics)

    def _partitions(self, df) -> CheckResult:
        title = "Partitions"
        rows = [e for e in df if e.mount in INTERESTING_MOUNTS or SD_MOUNT.match(e.mount)]
        if not rows:
            return self.unknown("partitions", title, "df returned no usable partitions.", Kind.INFO)
        metrics = [
            Metric(e.mount, f"{human_bytes(e.used_kb * 1024)} used of {human_bytes(e.total_kb * 1024)} "
                            f"({e.used_pct:.0f}%)", source=e.filesystem)
            for e in rows
        ]
        return self.result("partitions", title, Status.OK, value=f"{len(rows)} partitions",
                           kind=Kind.INFO, metrics=metrics,
                           details="System partitions are normally ~100% full; that is expected.")

    def _apps(self, ds) -> CheckResult:
        title = "Largest apps"
        apps = ds.get("apps") or []
        if not apps:
            return self.unknown("apps", title, "Per-app sizes are not reported by this device.", Kind.INFO)
        top = sorted(apps, key=lambda a: a[1] + a[2] + a[3], reverse=True)[:10]
        metrics = [
            Metric(pkg, human_bytes(a + d + c),
                   source=f"app {human_bytes(a)}, data {human_bytes(d)}, cache {human_bytes(c)}")
            for pkg, a, d, c in top
        ]
        total_cache = sum(a[3] for a in apps)
        return self.result("apps", title, Status.OK, value=f"{len(apps)} apps measured", kind=Kind.INFO,
                           metrics=metrics,
                           details=f"Total app cache: {human_bytes(total_cache)}.")

    def _sdcard(self, ctx: ScanContext, df) -> CheckResult:
        title = "SD card"
        vols = parse_sm_volumes(ctx.shell_text("sm list-volumes all 2>/dev/null"))
        public = [v for v in vols if v["id"].startswith("public:")]
        sd_df = [e for e in df if SD_MOUNT.match(e.mount)]
        if not public and not sd_df:
            if vols:
                return self.result("sdcard", title, Status.SKIPPED, value="No SD card", kind=Kind.INFO,
                                   details="No removable volume reported.")
            return self.result("sdcard", title, Status.SKIPPED, value="Not detected", kind=Kind.INFO,
                               details="Could not list volumes; no SD card mount seen in df.")
        metrics = [Metric("Volume", v["id"], source=f"state {v['state']}, uuid {v['uuid']}") for v in public]
        metrics += [Metric(e.mount, f"{human_bytes(e.avail_kb * 1024)} free of {human_bytes(e.total_kb * 1024)}")
                    for e in sd_df]
        bad = [v for v in public if v["state"] in ("unmountable", "bad_removal", "checking")]
        if bad:
            return self.result("sdcard", title, Status.WARNING, value=f"SD card {bad[0]['state']}",
                               metrics=metrics, details=f"Volume state: {bad[0]['state']}.",
                               recommendation="The SD card could not be mounted. Back it up on a computer and "
                                              "check it for errors, or replace it.")
        return self.result("sdcard", title, Status.OK, value="SD card present", metrics=metrics)

    def _health(self, ctx: ScanContext, ds) -> CheckResult:
        title = "Storage health (basic)"
        metrics = []
        ro = parse_mounts_readonly(ctx.shell_text("cat /proc/mounts"), "/data")
        if ro is not None:
            metrics.append(Metric("/data mount", "read-only" if ro else "read-write", normal="read-write",
                                  source="/proc/mounts"))
        lat = ds.get("latency_ms")
        if lat is not None:
            metrics.append(Metric("Small write latency", lat, "ms", f"< {LATENCY_WARN_MS} ms",
                                  source="dumpsys diskstats"))
        if ds.get("write_speed_kbs"):
            metrics.append(Metric("Recent write speed", round(ds["write_speed_kbs"] / 1024, 1), "MB/s",
                                  source="dumpsys diskstats"))
        if ro:
            return self.result("health", title, Status.CRITICAL, value="/data is read-only", metrics=metrics,
                               details="The user data partition is mounted read-only, usually after the "
                                       "filesystem or flash chip reported errors.",
                               recommendation="Back up your data now. A read-only data partition often means the "
                                              "storage chip is failing.")
        if ro is None and lat is None:
            return self.unknown("health", title, "No storage health indicators readable without root.")
        if lat is not None and lat > LATENCY_WARN_MS:
            return self.result("health", title, Status.WARNING, value=f"Slow writes ({lat} ms)", metrics=metrics,
                               details="A 512-byte test write took unusually long. This can be a one-off when the "
                                       "phone is busy; repeated slow results suggest worn storage.",
                               recommendation="Storage responded slowly. Scan again when the phone is idle; if it "
                                              "stays slow, the storage may be wearing out.")
        return self.result("health", title, Status.OK, value="No problems seen", metrics=metrics,
                           details="Basic checks only. Flash wear levels need root (Root extras option).")
