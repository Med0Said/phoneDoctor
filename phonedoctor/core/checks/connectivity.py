"""Connectivity: Wi-Fi, Bluetooth, mobile network & SIM, NFC, GPS, USB.

Raw outputs here contain personal identifiers, so every command runs with
private=True (MACs, IPs, SSIDs, coordinates and cell IDs are redacted).
"""
from __future__ import annotations

from ..models import CheckResult, Kind, Metric, Status
from ..parsers.connectivity import (parse_bluetooth, parse_location, parse_sim_states,
                                    parse_telephony_registry, parse_usb, parse_wifi, rssi_quality,
                                    wifi_band)
from .base import Check, ScanContext

SIM_TEXT = {"LOADED": "ready", "READY": "ready", "ABSENT": "no SIM", "PIN_REQUIRED": "PIN locked",
            "PUK_REQUIRED": "PUK locked", "NETWORK_LOCKED": "carrier locked", "NOT_READY": "not ready",
            "CARD_IO_ERROR": "card error", "CARD_RESTRICTED": "restricted", "UNKNOWN": "unknown"}
SIGNAL_LEVEL = {0: "none", 1: "poor", 2: "moderate", 3: "good", 4: "great"}


class ConnectivityCheck(Check):
    id = "connectivity"
    category = "connectivity"
    title = "Connectivity"

    def run(self, ctx: ScanContext) -> list[CheckResult]:
        feats = ctx.features()
        airplane = ctx.settings("global", "airplane_mode_on") == "1"
        ctx.cache["airplane"] = airplane
        return [self._wifi(ctx, feats), self._bluetooth(ctx, feats), self._mobile(ctx, feats, airplane),
                self._nfc(ctx, feats), self._gps(ctx, feats), self._usb(ctx)]

    def _absent(self, sub: str, title: str, what: str) -> CheckResult:
        return self.result(sub, title, Status.SKIPPED, value="Not on this phone", kind=Kind.INFO,
                           details=f"The phone does not declare {what} hardware.")

    def _wifi(self, ctx, feats) -> CheckResult:
        title = "Wi-Fi"
        if feats and "android.hardware.wifi" not in feats:
            return self._absent("wifi", title, "Wi-Fi")
        w = parse_wifi(ctx.shell_text("dumpsys wifi | grep -m2 -E '^Wi-Fi is|mWifiInfo'", timeout=30,
                                      private=True))
        if not w.get("state"):
            return self.unknown("wifi", title, "Wi-Fi state not readable.")
        metrics = [Metric("Wi-Fi", w["state"], source="dumpsys wifi")]
        connected = w.get("supplicant") == "COMPLETED"
        if w.get("standard"):
            metrics.append(Metric("Standard", {"11ax": "Wi-Fi 6 (802.11ax)", "11ac": "Wi-Fi 5 (802.11ac)",
                                               "11n": "Wi-Fi 4 (802.11n)", "11be": "Wi-Fi 7 (802.11be)"}
                                  .get(w["standard"], w["standard"])))
        if connected:
            if w.get("rssi") is not None:
                metrics.append(Metric("Signal", w["rssi"], "dBm", ">= -67 dBm good",
                                      source=rssi_quality(w["rssi"])))
            if w.get("link_mbps"):
                metrics.append(Metric("Link speed", w["link_mbps"], "Mbps"))
            if wifi_band(w.get("freq_mhz")):
                metrics.append(Metric("Band", wifi_band(w["freq_mhz"])))
        if w["state"] != "enabled":
            return self.result("wifi", title, Status.OK, value="Turned off", kind=Kind.INFO, metrics=metrics,
                               details="Wi-Fi is off, so the radio could not be checked. Turn it on and scan again "
                                       "to test it.")
        if connected:
            q = rssi_quality(w["rssi"]) if w.get("rssi") is not None else "?"
            return self.result("wifi", title, Status.OK, value=f"Connected, {q} signal", metrics=metrics,
                               details="Signal strength depends on distance to the router, not only on the phone.")
        return self.result("wifi", title, Status.OK, value="On, not connected", metrics=metrics,
                           details="The Wi-Fi radio is on and working; it is not connected to a network.")

    def _bluetooth(self, ctx, feats) -> CheckResult:
        title = "Bluetooth"
        if feats and "android.hardware.bluetooth" not in feats:
            return self._absent("bluetooth", title, "Bluetooth")
        b = parse_bluetooth(ctx.shell_text("dumpsys bluetooth_manager | head -8", private=True))
        if "state" not in b:
            return self.unknown("bluetooth", title, "Bluetooth state not readable.")
        state = b["state"]
        m = [Metric("State", state, source="dumpsys bluetooth_manager")]
        if state in ("TURNING_ON", "TURNING_OFF", "BLE_TURNING_ON"):
            return self.result("bluetooth", title, Status.UNKNOWN, value=state, metrics=m,
                               details="Bluetooth was changing state during the scan. Scan again.")
        if state == "ON":
            return self.result("bluetooth", title, Status.OK, value="On", metrics=m)
        return self.result("bluetooth", title, Status.OK, value="Turned off", kind=Kind.INFO, metrics=m,
                           details="Bluetooth is off, so the radio could not be checked.")

    def _mobile(self, ctx, feats, airplane) -> CheckResult:
        title = "Mobile network & SIM"
        if feats and "android.hardware.telephony" not in feats:
            return self._absent("mobile", title, "mobile network")
        sims = parse_sim_states(ctx.getprop())
        slots = parse_telephony_registry(ctx.shell_text("dumpsys telephony.registry", timeout=30, private=True))
        metrics: list[Metric] = []
        for i, st in enumerate(sims):
            metrics.append(Metric(f"SIM {i + 1}", SIM_TEXT.get(st, st.lower()), source="gsm.sim.state"))
        for i, s in enumerate(slots[:len(sims) or 2]):
            if s.get("operator") or s.get("voice"):
                txt = f"{s.get('operator') or '?'}: voice {s.get('voice')}, data {s.get('data')}"
                if s.get("rat"):
                    txt += f", {s['rat']}"
                metrics.append(Metric(f"Network {i + 1}", txt))
            if s.get("level") is not None:
                sig = f"{SIGNAL_LEVEL.get(s['level'], s['level'])}"
                if s.get("rsrp") is not None:
                    sig += f" ({s['rsrp']} dBm RSRP, {s['sig_rat']})"
                metrics.append(Metric(f"Signal {i + 1}", sig))
        if airplane:
            metrics.insert(0, Metric("Airplane mode", "on"))
            return self.result("mobile", title, Status.OK, value="Airplane mode on", kind=Kind.INFO,
                               metrics=metrics, details="The mobile radio is off, so it could not be checked.")
        if not sims and not slots:
            return self.unknown("mobile", title, "SIM and network state not readable.")
        ready = [i for i, s in enumerate(sims) if s in ("LOADED", "READY")]
        bad = [i for i, s in enumerate(sims) if s in ("CARD_IO_ERROR", "CARD_RESTRICTED")]
        if bad:
            return self.result("mobile", title, Status.WARNING, value=f"SIM {bad[0] + 1} error", metrics=metrics,
                               details="The phone reports a SIM card error.",
                               recommendation="A SIM card error was reported. Clean the SIM contacts and reinsert "
                                              "it, or try another SIM to tell a bad card from a bad SIM slot.")
        if not ready:
            return self.result("mobile", title, Status.OK, value="No SIM ready", kind=Kind.INFO, metrics=metrics,
                               details="No usable SIM card, so the mobile radio could not be checked.")
        in_service = [i for i in ready if i < len(slots) and slots[i].get("voice") == "IN_SERVICE"
                      or i < len(slots) and slots[i].get("data") == "IN_SERVICE"]
        if not in_service and slots:
            return self.result("mobile", title, Status.WARNING, value="SIM ready but no network", metrics=metrics,
                               details="A SIM is ready but no network registration was reported.",
                               recommendation="The phone cannot find the mobile network. Check coverage where you "
                                              "are; if other phones on the same network work here, the antenna or "
                                              "radio may be faulty.")
        return self.result("mobile", title, Status.OK,
                           value=f"{len(in_service) or len(ready)} SIM(s) in service", metrics=metrics)

    def _nfc(self, ctx, feats) -> CheckResult:
        title = "NFC"
        if not feats:
            return self.unknown("nfc", title, "Feature list not readable.", Kind.INFO)
        if "android.hardware.nfc" not in feats:
            return self._absent("nfc", title, "NFC")
        out = ctx.shell_text("dumpsys nfc | grep -m3 -iE 'mState=|mIsNfcEnabled|mScreenState'", private=True)
        if "Can't find service" in out or not out.strip():
            return self.result("nfc", title, Status.WARNING, value="Service not running",
                               details="The phone declares NFC hardware, but the NFC service is not running.",
                               recommendation="NFC may not be working. Toggle NFC in settings and restart; if it "
                                              "still fails, the NFC chip or antenna may be faulty.")
        state = "on" if "mState=on" in out or "mIsNfcEnabled=true" in out else "off" if "mState=off" in out else "?"
        if state == "?":
            return self.unknown("nfc", title, "NFC state not recognised.")
        return self.result("nfc", title, Status.OK, value=f"Turned {state}",
                           kind=Kind.INFO if state == "off" else Kind.HARDWARE)

    def _gps(self, ctx, feats) -> CheckResult:
        title = "GPS / location"
        if feats and "android.hardware.location.gps" not in feats:
            return self._absent("gps", title, "GPS")
        mode = ctx.settings("secure", "location_mode")
        loc = parse_location(ctx.shell_text("dumpsys location", timeout=30, private=True))
        provs = loc["providers"]
        metrics = [Metric("Location setting", {"0": "off", "1": "device only", "2": "battery saving",
                                               "3": "on"}.get(mode or "", mode or "?"))]
        for name, p in provs.items():
            if name in ("gps", "network", "fused"):
                txt = "enabled" if p["enabled"] else "disabled" if p["enabled"] is False else "?"
                txt += ", last fix available" if p["has_fix"] else ", no last fix"
                metrics.append(Metric(f"{name} provider", txt))
        kpi = loc.get("gnss_kpi", {})
        if kpi.get("fixes"):
            metrics.append(Metric("GPS fixes since restart", int(kpi["fixes"]), source="GNSS statistics"))
            if "ttff_s" in kpi:
                metrics.append(Metric("Average time to first fix", round(kpi["ttff_s"], 1), "s", "< 30 s"))
            if "cn0_top4" in kpi:
                metrics.append(Metric("Satellite signal (top-4 average)", round(kpi["cn0_top4"], 1), "dB-Hz",
                                      ">= 25 dB-Hz"))
            if "accuracy_m" in kpi:
                metrics.append(Metric("Average accuracy", round(kpi["accuracy_m"], 1), "m"))
            if kpi.get("constellations"):
                metrics.append(Metric("Satellite systems used", ", ".join(kpi["constellations"])))
            cn0 = kpi.get("cn0_top4")
            if cn0 is not None and cn0 < 20:
                return self.result("gps", title, Status.WARNING, value=f"Weak satellite signal ({cn0:.0f} dB-Hz)",
                                   metrics=metrics,
                                   details="Average satellite signal since the last restart is low. Indoors this is "
                                           "normal; if it is also weak outdoors, the GPS antenna may be damaged.",
                                   recommendation="GPS reception is weak. Test outdoors with a clear sky; if it stays "
                                                  "weak, the GPS antenna or its connection may need repair.")
            return self.result("gps", title, Status.OK, value=f"Working ({int(kpi['fixes'])} fixes since restart)",
                               metrics=metrics,
                               details="Android's GNSS statistics show the GPS receiver produced fixes with a healthy "
                                       "signal since the last restart. Positions are never stored by PhoneDoctor.")
        if mode == "0" or (provs and not any(p["enabled"] for p in provs.values())):
            return self.result("gps", title, Status.OK, value="Location turned off", kind=Kind.INFO,
                               metrics=metrics,
                               details="Location is off and no GPS statistics are available, so GPS could not be "
                                       "checked. Coordinates are never stored by PhoneDoctor.")
        gps = provs.get("gps")
        if gps and gps["has_fix"]:
            return self.result("gps", title, Status.OK, value="GPS has a recent fix", metrics=metrics,
                               details="A GPS position was obtained recently (the position itself is not stored).")
        if not provs:
            return self.unknown("gps", title, "Location providers not readable.")
        return self.result("gps", title, Status.UNKNOWN, value="On, no recent GPS fix", metrics=metrics,
                           details="Location is on but no GPS fix is stored; this is normal indoors. Open a maps "
                                   "app outdoors for a minute and scan again to verify GPS.")

    def _usb(self, ctx) -> CheckResult:
        title = "USB connection"
        u = parse_usb(ctx.shell_text("dumpsys usb", timeout=20, private=True))
        if not u:
            return self.unknown("usb", title, "USB state not readable.", Kind.INFO)
        metrics = []
        for key, label in (("connected", "Connected"), ("configured", "Configured"),
                           ("current_functions", "USB mode"), ("data_role", "Data role"),
                           ("power_role", "Power role"), ("current_mode", "Port mode"),
                           ("usb_charging", "Charging over USB"), ("kernel_state", "Kernel state")):
            if key in u:
                metrics.append(Metric(label, u[key], source="dumpsys usb"))
        ctx.cache["usb"] = u
        return self.result("usb", title, Status.OK, value=f"{u.get('kernel_state', 'connected').lower()}",
                           kind=Kind.INFO, metrics=metrics,
                           details="The data connection to this computer works (the scan runs over it). "
                                   "Port moisture and connector checks are part of the Liquid check.")
