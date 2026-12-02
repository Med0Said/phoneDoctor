"""Check registry. Add new check classes to ALL_CHECKS (order = run order)."""
from __future__ import annotations

from .base import Check, ScanContext, ScanOptions
from .battery import BatteryCheck
from .device_info import DeviceInfoCheck
from .storage import StorageCheck

ALL_CHECKS: list[type[Check]] = [
    DeviceInfoCheck,
    BatteryCheck,
    StorageCheck,
]


def checks_for(options: ScanOptions) -> list[Check]:
    out = []
    for cls in ALL_CHECKS:
        if cls.full_only and not options.full:
            continue
        out.append(cls())
    return out


__all__ = ["ALL_CHECKS", "Check", "ScanContext", "ScanOptions", "checks_for"]
