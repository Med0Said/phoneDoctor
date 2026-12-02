"""Wi-Fi, Bluetooth, telephony, location and USB dumps."""
from __future__ import annotations

import re

INVALID = 2147483647


def parse_wifi(text: str) -> dict:
    out: dict = {}
    if not text:
        return out
    m = re.search(r"Wi-Fi is (enabled|disabled|enabling|disabling)", text)
    if m:
        out["state"] = m.group(1)
    # first mWifiInfo is the primary connection
    m = re.search(r"mWifiInfo (.*)", text)
    if m:
        info = m.group(1)
        def f(key, cast=str):
            mm = re.search(rf"{re.escape(key)}: ([^,]+)", info)
            if not mm:
                return None
            try:
                return cast(mm.group(1).strip())
            except ValueError:
                return None
        out["supplicant"] = f("Supplicant state")
        out["standard"] = f("Wi-Fi standard")
        rssi = f("RSSI", int)
        out["rssi"] = rssi if rssi is not None and -127 < rssi < 0 else None
        ls = f("Link speed")
        out["link_mbps"] = int(ls.rstrip("Mbps")) if ls and ls.rstrip("Mbps").lstrip("-").isdigit() and not ls.startswith("-") else None
        fr = f("Frequency")
        out["freq_mhz"] = int(fr.rstrip("MHz")) if fr and fr.rstrip("MHz").isdigit() else None
    return out


def wifi_band(freq: int | None) -> str | None:
    if not freq:
        return None
    if 2400 <= freq < 2500:
        return "2.4 GHz"
    if 4900 <= freq < 5900:
        return "5 GHz"
    if 5925 <= freq < 7125:
        return "6 GHz"
    return f"{freq} MHz"


def rssi_quality(rssi: int) -> str:
    if rssi >= -55:
        return "excellent"
    if rssi >= -67:
        return "good"
    if rssi >= -75:
        return "fair"
    return "weak"


def parse_bluetooth(text: str) -> dict:
    out = {}
    m = re.search(r"^\s*enabled:\s*(\w+)", text or "", re.M)
    if m:
        out["enabled"] = m.group(1) == "true"
    m = re.search(r"^\s*state:\s*(\w+)", text or "", re.M)
    if m:
        out["state"] = m.group(1)
    return out


def parse_telephony_registry(text: str) -> list[dict]:
    """One dict per SIM slot from `dumpsys telephony.registry` (current state section)."""
    slots = []
    for m in re.finditer(r"mServiceState=\{(.*?)\}\s*\n(.*?)(?=mServiceState=|\Z)", text or "", re.S):
        ss, rest = m.group(1), m.group(2)
        d: dict = {}
        mm = re.search(r"mVoiceRegState=\d+\((\w+)\)", ss)
        d["voice"] = mm.group(1) if mm else None
        mm = re.search(r"mDataRegState=\d+\((\w+)\)", ss)
        d["data"] = mm.group(1) if mm else None
        mm = re.search(r"mOperatorAlphaLong=([^,]*)", ss)
        d["operator"] = (mm.group(1).strip() or None) if mm else None
        mm = re.search(r"getRilDataRadioTechnology=\d+\((\w+)\)", ss)
        d["rat"] = mm.group(1) if mm else None
        mm = re.search(r"mIsEmergencyOnly=(\w+)", ss)
        d["emergency_only"] = mm.group(1) == "true" if mm else None
        sig = re.search(r"mSignalStrength=SignalStrength:\{(.*?)\n", rest, re.S)
        if sig:
            s = sig.group(1)
            lte = re.search(r"CellSignalStrengthLte: rssi=(-?\d+) rsrp=(-?\d+) rsrq=(-?\d+) rssnr=(-?\d+).*?level=(\d)", s)
            if lte and int(lte.group(2)) != INVALID:
                d["rsrp"], d["level"], d["sig_rat"] = int(lte.group(2)), int(lte.group(5)), "LTE"
            nr = re.search(r"ssRsrp = (-?\d+).*?level = (\d)", s)
            if nr and int(nr.group(1)) != INVALID:
                d["rsrp"], d["level"], d["sig_rat"] = int(nr.group(1)), int(nr.group(2)), "5G NR"
            if "level" not in d:
                gsm = re.search(r"CellSignalStrengthGsm: rssi=(-?\d+).*?mLevel=(\d)", s)
                if gsm and int(gsm.group(1)) != INVALID:
                    d["rssi"], d["level"], d["sig_rat"] = int(gsm.group(1)), int(gsm.group(2)), "GSM"
                wc = re.search(r"CellSignalStrengthWcdma: ss=(-?\d+).*?level=(\d)", s)
                if wc and int(wc.group(1)) != INVALID:
                    d["rssi"], d["level"], d["sig_rat"] = int(wc.group(1)), int(wc.group(2)), "WCDMA"
        slots.append(d)
        if len(slots) >= 4:
            break
    return slots


def parse_location(text: str) -> dict:
    """Providers and whether each has a last fix (coordinates are never kept)."""
    out: dict = {"providers": {}}
    for m in re.finditer(r"^\s{4}(\w+) provider:\s*\n(.*?)(?=^\s{4}\w+ provider:|^\s{2}\S|\Z)",
                         text or "", re.M | re.S):
        name, body = m.group(1), m.group(2)
        en = re.search(r"enabled=(\w+)", body)
        last = re.search(r"last location=(\S+)", body)
        fix_time = None
        if last and last.group(1) != "null":
            tm = re.search(r"et=\+?([\dhmsd]+)", body)
            fix_time = tm.group(1) if tm else "yes"
        out["providers"][name] = {
            "enabled": (en.group(1) == "true") if en else None,
            "has_fix": bool(last and last.group(1) != "null"),
            "fix_age": fix_time,
        }
    # GNSS KPIs kept by Android (aggregate statistics, no positions)
    kpi = {}
    for key, pat in (("fail_pct", r"Percentage location failure:\s*([\d.]+)"),
                     ("ttff_s", r"TTFF mean \(sec\):\s*([\d.]+)"),
                     ("cn0_top4", r"Top 4 Avg CN0 mean \(dB-Hz\):\s*([\d.]+)"),
                     ("accuracy_m", r"Position accuracy mean \(m\):\s*([\d.]+)"),
                     ("fixes", r"Number of location reports:\s*(\d+)")):
        m = re.search(pat, text or "")
        if m:
            kpi[key] = float(m.group(1))
    m = re.search(r"Used-in-fix constellation types:\s*(.*)", text or "")
    if m and m.group(1).strip():
        kpi["constellations"] = m.group(1).split()
    out["gnss_kpi"] = kpi
    return out


def parse_usb(text: str) -> dict:
    """key=value pairs from `dumpsys usb` (first occurrence wins)."""
    out: dict = {}
    for m in re.finditer(r"^\s*([a-z_]+)=([^\s{}\[\]]+)\s*$", text or "", re.M):
        out.setdefault(m.group(1), m.group(2))
    return out


def parse_sim_states(props: dict[str, str]) -> list[str]:
    v = props.get("gsm.sim.state", "")
    return [s.strip() for s in v.split(",") if s.strip()]
