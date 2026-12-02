"""Remove personal identifiers from raw outputs before they are stored in a
scan file or report (reports are meant to be shared with repairers)."""
from __future__ import annotations

import re

_RULES: list[tuple[re.Pattern, str]] = [
    (re.compile(r"\b(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}\b"), "<mac>"),
    (re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b"), "<ip>"),
    # IPv6: a full 8-group address, or a compressed one containing "::". Times like
    # 22:25:57:849 have neither, so they are kept.
    (re.compile(r"\b(?:[0-9a-fA-F]{1,4}:){7}[0-9a-fA-F]{1,4}\b"
                r"|(?<![\w:])(?:[0-9a-fA-F]{1,4}:){1,6}:(?:[0-9a-fA-F]{1,4}(?::[0-9a-fA-F]{1,4})*)?(?![\w:])"),
     "<ipv6>"),
    (re.compile(r"(SSID: )(\"[^\"]*\"|[^,]*)"), r"\1<ssid>"),
    (re.compile(r"\"[^\"\n]{1,64}\"(?=\s*(?:wpa|wep|sae|owe|open|psk|eap|none|MLO))", re.I), "<ssid>"),
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), "<email>"),
    # GPS coordinates in Location[...] dumps and lat/lon fields
    (re.compile(r"(-?\d{1,3}\.\d{3,}),\s*(-?\d{1,3}\.\d{3,})"), "<lat>,<lon>"),
    (re.compile(r"\b(lat(?:itude)?|lon(?:gitude)?|lng)\s*[=:]\s*-?\d+\.\d+", re.I), r"\1=<redacted>"),
    # cell identity (locates the phone to a cell tower)
    (re.compile(r"\b(mCi|mPci|mTac|mLac|mCid|mNci|mBsic|mArfcn|mEarfcn|mNrarfcn|mUarfcn|mPsc)=\d+"), r"\1=<x>"),
    # IMEI / IMSI / ICCID-length digit runs
    (re.compile(r"(?<![\d.])\d{15,20}(?![\d.])"), "<id>"),
]


def redact(text: str) -> str:
    if not text:
        return text
    for pat, repl in _RULES:
        text = pat.sub(repl, text)
    return text
