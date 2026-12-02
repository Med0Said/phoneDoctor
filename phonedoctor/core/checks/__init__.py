"""Check registry. Add new check classes to ALL_CHECKS (order = run order)."""
from __future__ import annotations

from .base import Check, ScanContext, ScanOptions
from .battery import BatteryCheck
from .camera_audio import CameraAudioCheck
from .connectivity import ConnectivityCheck
from .device_info import DeviceInfoCheck
from .liquid import LiquidCheck
from .display import DisplayCheck
from .memory_cpu import MemoryCpuCheck
from .sensors import SensorsCheck
from .apps import AppsCheck
from .root_extras import RootExtrasCheck
from .security import SecurityCheck
from .software import SoftwareCheck
from .storage import StorageCheck

ALL_CHECKS: list[type[Check]] = [
    DeviceInfoCheck,
    BatteryCheck,
    StorageCheck,
    MemoryCpuCheck,
    DisplayCheck,
    SensorsCheck,
    ConnectivityCheck,
    CameraAudioCheck,
    SoftwareCheck,
    AppsCheck,
    SecurityCheck,
    LiquidCheck,        # after the checks whose results it reuses
    RootExtrasCheck,
]


def checks_for(options: ScanOptions) -> list[Check]:
    out = []
    for cls in ALL_CHECKS:
        if cls.full_only and not options.full:
            continue
        # Optional groups: security is left out when unticked; root extras always
        # appears (as Skipped with the reason) so its absence is explained.
        if cls.option in ("security", "liquid") and not getattr(options, cls.option):
            continue
        out.append(cls())
    return out


__all__ = ["ALL_CHECKS", "Check", "ScanContext", "ScanOptions", "checks_for"]
