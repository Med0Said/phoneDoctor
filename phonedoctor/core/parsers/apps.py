"""Package lists, battery power use per UID, granted sensitive permissions."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

KNOWN_STORES = {
    "com.android.vending": "Google Play",
    "com.heytap.market": "OPPO App Market", "com.oppo.market": "OPPO App Market",
    "com.sec.android.app.samsungapps": "Galaxy Store",
    "com.xiaomi.market": "Xiaomi GetApps", "com.xiaomi.mipicks": "Xiaomi GetApps",
    "com.huawei.appmarket": "Huawei AppGallery", "com.amazon.venezia": "Amazon Appstore",
    "com.bbk.appstore": "vivo App Store", "com.transsion.phoenix": "Palm Store",
    "org.fdroid.fdroid": "F-Droid", "com.aurora.store": "Aurora Store",
}

SENSITIVE_PERMS = {
    "CAMERA": "camera", "RECORD_AUDIO": "microphone",
    "ACCESS_FINE_LOCATION": "location", "ACCESS_BACKGROUND_LOCATION": "background location",
    "READ_SMS": "SMS", "RECEIVE_SMS": "SMS", "SEND_SMS": "SMS",
    "READ_CALL_LOG": "call log", "READ_CONTACTS": "contacts", "CALL_PHONE": "phone calls",
    "BODY_SENSORS": "body sensors", "MANAGE_EXTERNAL_STORAGE": "all files",
    "SYSTEM_ALERT_WINDOW": "draw over apps",
}
PERM_GREP = ("dumpsys package packages | grep -E '^  Package \\[|android.permission.("
             + "|".join(SENSITIVE_PERMS) + "): granted=true'")


@dataclass
class Package:
    name: str
    installer: str | None = None
    uid: int | None = None
    perms: set[str] = field(default_factory=set)

    @property
    def store(self) -> str | None:
        return KNOWN_STORES.get(self.installer or "")


def parse_pm_list(text: str) -> dict[str, Package]:
    """`pm list packages [-i] [-U]` -> {name: Package}."""
    out: dict[str, Package] = {}
    for line in (text or "").splitlines():
        m = re.match(r"^package:(\S+)(.*)$", line.strip())
        if not m:
            continue
        name, rest = m.group(1), m.group(2)
        p = out.setdefault(name, Package(name))
        im = re.search(r"installer=(\S+)", rest)
        if im and im.group(1) != "null":
            p.installer = im.group(1)
        um = re.search(r"uid:(\d+)", rest)
        if um:
            p.uid = int(um.group(1))
    return out


def parse_permissions(text: str) -> dict[str, set[str]]:
    """Output of PERM_GREP -> {package: {friendly permission names}}."""
    out: dict[str, set[str]] = {}
    cur = None
    for line in (text or "").splitlines():
        m = re.match(r"^\s*Package \[([^\]]+)\]", line)
        if m:
            cur = m.group(1)
            continue
        pm = re.search(r"android\.permission\.(\w+): granted=true", line)
        if cur and pm and pm.group(1) in SENSITIVE_PERMS:
            out.setdefault(cur, set()).add(SENSITIVE_PERMS[pm.group(1)])
    return out


def uid_from_label(label: str) -> int | None:
    """'u0a375' -> 10375, '1000' -> 1000."""
    m = re.match(r"^u(\d+)a(\d+)$", label)
    if m:
        return int(m.group(1)) * 100000 + 10000 + int(m.group(2))
    return int(label) if label.isdigit() else None


@dataclass
class PowerUse:
    uid: int
    total: float
    fg: float = 0.0
    bg: float = 0.0
    fgs: float = 0.0
    cached: float = 0.0

    @property
    def background(self) -> float:
        return self.bg + self.fgs + self.cached


def parse_power_use(text: str) -> dict:
    """'Estimated power use (mAh)' block of dumpsys batterystats."""
    out: dict = {"capacity": None, "computed_drain": None, "uids": []}
    m = re.search(r"Capacity: (\d+), Computed drain: ([\d.]+)", text or "")
    if m:
        out["capacity"], out["computed_drain"] = int(m.group(1)), float(m.group(2))
    for line in (text or "").splitlines():
        um = re.match(r"^\s*UID (\S+): ([\d.]+)(.*)$", line)
        if not um:
            continue
        uid = uid_from_label(um.group(1))
        if uid is None:
            continue
        pu = PowerUse(uid, float(um.group(2)))
        head = um.group(3).split("(", 1)[0]
        for key in ("fg", "bg", "fgs", "cached"):
            km = re.search(rf"\b{key}: ([\d.]+)", head)
            if km:
                setattr(pu, key, float(km.group(1)))
        out["uids"].append(pu)
    return out
