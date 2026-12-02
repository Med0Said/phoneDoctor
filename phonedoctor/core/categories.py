"""Category definitions: display title and weight in the overall score."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Category:
    id: str
    title: str
    weight: float
    description: str


CATEGORIES: dict[str, Category] = {c.id: c for c in [
    Category("device", "Device", 0.5, "Model, Android version, root and bootloader state"),
    Category("battery", "Battery", 3.0, "Health, capacity, temperature and voltage"),
    Category("storage", "Storage", 2.0, "Internal storage space and health"),
    Category("memory", "Memory & CPU", 1.5, "RAM, CPU and thermal state"),
    Category("display", "Display", 1.5, "Screen properties and display errors"),
    Category("sensors", "Sensors", 1.5, "Motion, light, proximity and other sensors"),
    Category("connectivity", "Connectivity", 1.5, "Wi-Fi, Bluetooth, mobile network, GPS, NFC"),
    Category("camera_audio", "Camera & Audio", 1.5, "Cameras, speakers and microphones"),
    Category("software", "Software health", 2.0, "Crashes, ANRs, reboots and kernel errors"),
    Category("apps", "Apps", 1.0, "Installed apps and resource usage"),
    Category("security", "Security", 2.0, "Patch level, bootloader, root, risky settings"),
    Category("liquid", "Liquid exposure", 1.0, "Indicators of liquid exposure"),
    Category("charging", "Charging", 2.0, "Measured charging performance"),
    Category("hardware_tests", "Hardware tests", 2.0, "Interactive hardware tests"),
    Category("root", "Root extras", 1.5, "Flash wear, kernel log and partition integrity (requires root)"),
]}


def category_title(cat_id: str) -> str:
    c = CATEGORIES.get(cat_id)
    return c.title if c else cat_id.replace("_", " ").title()
