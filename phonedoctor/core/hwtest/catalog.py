"""Interactive hardware tests: catalogue and result model."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

PHONE, PC, MANUAL = "phone", "pc", "manual"   # where the test runs

PASS, FAIL, SKIP, UNSUPPORTED = "pass", "fail", "skip", "unsupported"


@dataclass(frozen=True)
class HwTest:
    id: str
    title: str
    where: str
    instructions: str
    needs_feature: str | None = None


TESTS: list[HwTest] = [
    HwTest("touch", "Touchscreen", PHONE,
           "On the phone, slide a finger over every square until the whole grid is green. Squares that "
           "never turn green are dead zones. Tap “Done” (top) when finished.",
           "android.hardware.touchscreen"),
    HwTest("multitouch", "Multi-touch", PHONE,
           "Put two, then three or more fingers on the screen at the same time. The phone shows how many "
           "touches it sees.", "android.hardware.touchscreen.multitouch"),
    HwTest("display", "Display colours", PHONE,
           "Tap the screen to step through red, green, blue, white, black and grey. Look for dead or stuck "
           "pixels, lines, burn-in (ghost images) and uneven tint, then answer on the phone."),
    HwTest("speaker", "Loudspeaker", PHONE,
           "Turn the media volume up and tap “Play tone”. You should hear a clear rising tone without "
           "crackling, then a left/right check.", "android.hardware.audio.output"),
    HwTest("earpiece", "Earpiece", MANUAL,
           "Browsers cannot play through the earpiece. Call someone (or your voicemail), hold the phone to "
           "your ear and check that you hear clearly.", "android.hardware.telephony"),
    HwTest("microphone", "Microphone", PHONE,
           "Tap “Record”, speak for 4 seconds, then listen to the playback. Allow microphone access when the "
           "browser asks.", "android.hardware.microphone"),
    HwTest("vibration", "Vibration motor", PHONE, "Tap “Vibrate” and feel for the buzz."),
    HwTest("flashlight", "Flashlight", PHONE,
           "Tap “Torch on”. The rear flash should light up for 3 seconds. Allow camera access when asked.",
           "android.hardware.camera.flash"),
    HwTest("camera_back", "Rear camera", PHONE,
           "Check the live picture: sharp focus, no spots, cracks or haze. Allow camera access when asked.",
           "android.hardware.camera"),
    HwTest("camera_front", "Front camera", PHONE,
           "Check the selfie camera picture for focus, spots and haze.", "android.hardware.camera.front"),
    HwTest("buttons", "Physical buttons", PC,
           "Press Volume up, Volume down, then press the Power button briefly (the screen turns off, press "
           "it again to wake the phone). PhoneDoctor detects each press."),
    HwTest("fingerprint", "Fingerprint sensor", PC,
           "Lock the phone (press Power), then unlock it with your fingerprint. PhoneDoctor watches the "
           "sensor's success counter; nothing about your fingerprint is read.",
           "android.hardware.fingerprint"),
    HwTest("charging_port", "Charging port", PC,
           "Unplug the USB cable from the phone, wait 3 seconds, then plug it back in. PhoneDoctor checks "
           "that the phone disconnects, reconnects and receives power. (Done last: it interrupts the test page.)"),
]
BY_ID = {t.id: t for t in TESTS}


@dataclass
class HwResult:
    test: str
    result: str                     # pass / fail / skip / unsupported
    judged_by: str = "user"         # user / automatic
    detail: str = ""
    data: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


def available_tests(features: set[str] | None) -> list[HwTest]:
    if not features:
        return list(TESTS)
    return [t for t in TESTS if not t.needs_feature or t.needs_feature in features]
