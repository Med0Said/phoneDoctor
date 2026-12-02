"""Cameras and audio devices, plus camera/audio errors in the recent log."""
from __future__ import annotations

import time

from ..models import CheckResult, Kind, Metric, Status
from ..parsers.media import AUDIO_POLICY_CMD, CAMERA_GREP, parse_audio_devices, parse_camera
from .base import Check, ScanContext
from .display import log_errors_result

CAMERA_ERRORS = (
    r"Camera3-Device.*\b(fatal|in error state|ERROR_CAMERA_DEVICE)\b"
    r"|\bERROR_CAMERA_(DEVICE|SERVICE)\b"
    r"|camera ?(provider|hal|service|server).*\b(died|crash(ed)?)\b"
    r"|failed to (open|connect).*camera|camera.*\bconnect(ion)? failed\b"
    r"|\bCAMERA_DISCONNECTED\b"
)
AUDIO_ERRORS = (
    r"\baudioserver\b.*\b(died|crash(ed)?)\b|AudioFlinger.*\bdied\b"
    r"|\b(speaker|spk|smartpa|smart_pa|amplifier)\b.*\b(fail(ed)?|fault|short|ocp|over-?current|over-?temp)\b"
    r"|\b(mic|microphone)\b.*\b(fail(ed)?|fault|not detected)\b"
    r"|pcm_open.*\bfail"
    r"|cannot (open|start) (pcm|input stream|output stream)"
)
FACING = {"BACK": "Rear", "FRONT": "Front", "EXTERNAL": "External"}


class CameraAudioCheck(Check):
    id = "camera_audio"
    category = "camera_audio"
    title = "Camera & Audio"

    def run(self, ctx: ScanContext) -> list[CheckResult]:
        feats = ctx.features()
        return [
            self._cameras(ctx, feats),
            log_errors_result(self, ctx, "camera_errors", "Camera errors in logs", CAMERA_ERRORS, "camera",
                              "Camera failures were logged. If the camera app shows a black screen or 'camera "
                              "failed', restart the phone; if it continues, the camera module may be faulty."),
            self._audio(ctx, feats),
            log_errors_result(self, ctx, "audio_errors", "Audio errors in logs", AUDIO_ERRORS, "audio",
                              "Audio hardware errors were logged. If sound is distorted, quiet or missing, test "
                              "the speaker and microphone in the Hardware tests."),
        ]

    def _cameras(self, ctx: ScanContext, feats: set[str]) -> CheckResult:
        title = "Cameras"
        # Some vendors (e.g. ColorOS) restart the camera provider when idle; while it
        # restarts the service briefly lists no cameras. Re-read before concluding.
        attempts = []
        cam = None
        for attempt in range(3):
            cam = parse_camera(ctx.shell_text(CAMERA_GREP, timeout=45))
            attempts.append(cam["count"])
            if not self._missing_cameras(cam, feats):
                break
            time.sleep(4)
        assert cam is not None
        if cam["count"] is None:
            return self.unknown("cameras", title, "The camera service did not answer.")
        metrics = []
        facings = []
        for cid, c in sorted(cam["cameras"].items()):
            f = FACING.get(c.get("facing", ""), c.get("facing", "?"))
            facings.append(c.get("facing"))
            desc = [f"{c['mp']} MP" if c.get("mp") else None,
                    "flash" if c.get("flash") else None,
                    f"{c['level']} API level" if c.get("level") else None]
            metrics.append(Metric(f"Camera {cid} ({f})", ", ".join(d for d in desc if d) or "details unavailable",
                                  source=c.get("pixels", "")))
        if cam["error_traces"]:
            metrics.append(Metric("Camera error traces", cam["error_traces"], source="dumpsys media.camera"))
        missing = self._missing_cameras(cam, feats)
        value = f"{cam['count']} camera(s)"
        if missing and len(set(attempts)) > 1:
            return self.result("cameras", title, Status.UNKNOWN, value="Camera service restarting",
                               metrics=metrics,
                               details=f"The number of cameras changed between reads ({attempts}); the camera "
                                       "service was restarting. Scan again in a minute.")
        if missing:
            return self.result("cameras", title, Status.CRITICAL, value=f"Missing: {', '.join(missing)}",
                               metrics=metrics,
                               details="The phone declares these cameras, but the camera service did not list "
                                       f"them in {len(attempts)} reads. The camera module or its connector has "
                                       "probably failed.",
                               recommendation="A camera is not detected at all. Restart the phone and scan again; "
                                              "if it is still missing, the camera module or flex cable needs repair.")
        if cam["error_traces"]:
            return self.result("cameras", title, Status.WARNING, value=value, metrics=metrics,
                               details=f"The camera service recorded {cam['error_traces']} error trace(s).",
                               recommendation="The camera system recorded errors. Test both cameras in the "
                                              "camera app and in the Hardware tests.")
        return self.result("cameras", title, Status.OK, value=value, metrics=metrics,
                           details="All declared cameras are detected. Image quality is checked in the Hardware tests.")

    @staticmethod
    def _missing_cameras(cam: dict, feats: set[str]) -> list[str]:
        if cam["count"] is None:
            return []
        facings = {c.get("facing") for c in cam["cameras"].values()}
        if cam["count"] == 0:
            return ["all"] if "android.hardware.camera.any" in feats else []
        missing = []
        if "android.hardware.camera" in feats and "BACK" not in facings:
            missing.append("rear")
        if "android.hardware.camera.front" in feats and "FRONT" not in facings:
            missing.append("front")
        return missing

    def _audio(self, ctx: ScanContext, feats: set[str]) -> CheckResult:
        title = "Audio devices"
        # audioserver can be restarting (seen on ColorOS): re-read before concluding
        for attempt in range(3):
            text = ctx.shell_text(AUDIO_POLICY_CMD, timeout=30)
            dev = parse_audio_devices(text)
            if (dev["output"] and dev["input"]) or not text.strip():
                break
            time.sleep(3)
        if not dev["output"] and not dev["input"]:
            return self.unknown("audio", title, "Audio device list not readable.")
        outs = {t for _l, t in dev["output"]}
        ins = {t for _l, t in dev["input"]}
        metrics = [Metric("Outputs", ", ".join(l for l, _t in dev["output"]) or "none"),
                   Metric("Inputs", ", ".join(l for l, _t in dev["input"]) or "none")]
        missing = []
        if "android.hardware.audio.output" in feats and "AUDIO_DEVICE_OUT_SPEAKER" not in outs:
            missing.append("loudspeaker")
        if "android.hardware.microphone" in feats and "AUDIO_DEVICE_IN_BUILTIN_MIC" not in ins:
            missing.append("microphone")
        if "android.hardware.telephony" in feats and "AUDIO_DEVICE_OUT_EARPIECE" not in outs:
            missing.append("earpiece")
        if missing:
            return self.result("audio", title, Status.CRITICAL if "earpiece" not in missing or len(missing) > 1
                               else Status.WARNING,
                               value=f"Missing: {', '.join(missing)}", metrics=metrics,
                               details="Expected audio hardware is not registered by the audio system.",
                               recommendation="Part of the audio hardware is not detected. Restart the phone; if it "
                                              "is still missing, the speaker, earpiece or microphone needs repair.")
        return self.result("audio", title, Status.OK,
                           value=f"{len(dev['output'])} outputs, {len(dev['input'])} inputs", metrics=metrics,
                           details="Devices are registered. Sound quality is checked in the Hardware tests.")
