"""Liquid-exposure evidence model and risk assessment.

Design rule: software can neither confirm nor rule out water damage. The
output is a *risk level* (NONE FOUND / POSSIBLE / LIKELY) with the evidence
list, never "no water damage". LIKELY needs at least one strong item: weak
signals alone (sensor, touch, audio, instability) can never produce it.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass

STRONG, MODERATE, WEAK = "strong", "moderate", "weak"
WEIGHTS = {STRONG: 5.0, MODERATE: 2.0, WEAK: 1.0}
WEAK_CAP = 3.0            # weak items together never count for more than this
POSSIBLE_AT = 2.0
LIKELY_AT = 6.0

NONE_FOUND, POSSIBLE, LIKELY = "NONE FOUND", "POSSIBLE", "LIKELY"

LIMITATION = ("Software cannot confirm or rule out liquid damage. This is a risk indication based on what "
              "the phone reports and what you observed; a technician opening the phone is the only "
              "reliable check.")


@dataclass
class Evidence:
    id: str
    label: str
    strength: str              # strong / moderate / weak
    source: str = "automatic"  # automatic / user-reported
    detail: str = ""

    @property
    def weight(self) -> float:
        return WEIGHTS[self.strength]

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> Evidence:
        return cls(**{k: d[k] for k in ("id", "label", "strength", "source", "detail") if k in d})


def assess(evidence: list[Evidence]) -> tuple[str, float]:
    strong = sum(e.weight for e in evidence if e.strength == STRONG)
    moderate = sum(e.weight for e in evidence if e.strength == MODERATE)
    weak = min(sum(e.weight for e in evidence if e.strength == WEAK), WEAK_CAP)
    total = strong + moderate + weak
    if strong > 0 and total >= LIKELY_AT:
        return LIKELY, total
    if total >= POSSIBLE_AT or strong > 0:
        return POSSIBLE, total
    return NONE_FOUND, total


# ---------------------------------------------------------------- manual checklist

LCI_GUIDE = {
    "samsung": "Remove the SIM tray with the eject pin and shine a torch into the empty SIM slot. The "
               "indicator is a small white sticker inside the slot.",
    "google": "Remove the SIM tray and look into the SIM slot with a torch; the indicator sits inside the slot.",
    "xiaomi": "Remove the SIM tray and look into the SIM slot with a torch; a small white sticker is inside.",
    "redmi": "Remove the SIM tray and look into the SIM slot with a torch; a small white sticker is inside.",
    "poco": "Remove the SIM tray and look into the SIM slot with a torch; a small white sticker is inside.",
    "oppo": "Remove the SIM tray and look into the SIM slot with a torch; the indicator is a small sticker "
            "inside the slot.",
    "realme": "Remove the SIM tray and look into the SIM slot with a torch; the indicator is a small sticker "
              "inside the slot.",
    "oneplus": "Remove the SIM tray and look into the SIM slot with a torch; the indicator is a small sticker "
               "inside the slot.",
    "motorola": "Remove the SIM tray and look into the slot with a torch. On older models with a removable "
                "back, the indicator is near the battery.",
    "huawei": "Remove the SIM tray and look into the SIM slot with a torch.",
    "honor": "Remove the SIM tray and look into the SIM slot with a torch.",
}
LCI_GENERIC = ("Most phones have the indicator inside the SIM tray slot. Some have it visible through the "
               "headphone jack or the USB port opening, and older phones with a removable battery have it "
               "on the battery or near its contacts.")
LCI_COLOURS = "White or silver means dry. Red or pink means the sticker has been in contact with liquid."


def lci_guide(brand: str | None) -> str:
    return LCI_GUIDE.get((brand or "").lower(), LCI_GENERIC)


QUESTIONS = [
    ("corrosion", "Is there visible corrosion (green/white crust or rust) in the charging port?",
     STRONG, "Corrosion visible in the charging port"),
    ("fog", "Is there fog or droplets under the camera lens or the screen?",
     MODERATE, "Fog or moisture under the camera lens / screen"),
    ("muffled", "Does the speaker sound muffled or crackly?", WEAK, "Speaker sounds muffled or crackly"),
    ("history", "Has the phone been in contact with liquid (dropped in water, rain, spill, steam)?",
     MODERATE, "Known contact with liquid"),
]


def user_evidence(answers: dict | None) -> list[Evidence]:
    if not answers:
        return []
    ev: list[Evidence] = []
    lci = answers.get("lci")
    if lci == "red":
        ev.append(Evidence("user.lci", "Liquid contact indicator is red / pink", STRONG, "user-reported",
                           "The indicator changes colour permanently after contact with liquid."))
    for key, _q, strength, label in QUESTIONS:
        if answers.get(key) is True:
            ev.append(Evidence(f"user.{key}", label, strength, "user-reported"))
    return ev


def answers_summary(answers: dict | None) -> list[tuple[str, str]]:
    if not answers:
        return []
    out = [("Liquid contact indicator", {"white": "white / silver (dry)", "red": "red / pink",
                                         "not_found": "could not find it"}.get(answers.get("lci"), "not checked"))]
    for key, q, _s, _l in QUESTIONS:
        v = answers.get(key)
        out.append((q, "yes" if v is True else "no" if v is False else "not answered"))
    return out
