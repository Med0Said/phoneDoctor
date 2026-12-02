"""dumpsys dropbox, boot reasons."""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from datetime import datetime

_ENTRY = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) (\S+) \(")

APP_CRASH_TAGS = ("data_app_crash", "system_app_crash", "data_app_native_crash", "system_app_native_crash")
ANR_TAGS = ("data_app_anr", "system_app_anr")
SYSTEM_FAILURE_TAGS = ("SYSTEM_RESTART", "system_server_crash", "system_server_native_crash",
                       "system_server_watchdog", "SYSTEM_TOMBSTONE", "SYSTEM_LAST_KMSG",
                       "SYSTEM_FSCK", "system_server_anr")


@dataclass
class DropboxEntry:
    time: str
    tag: str
    process: str | None = None
    subject: str | None = None


def parse_dropbox_list(text: str) -> list[DropboxEntry]:
    """`dumpsys dropbox` (or a --print grep) -> entries in order."""
    entries: list[DropboxEntry] = []
    cur: DropboxEntry | None = None
    for line in (text or "").splitlines():
        m = _ENTRY.match(line)
        if m:
            cur = DropboxEntry(m.group(1), m.group(2))
            entries.append(cur)
            continue
        if cur is None:
            continue
        pm = re.match(r"^(Process|Package|Subject|Cmd line|Cmdline):\s*(.*)$", line.strip())
        if pm:
            key, val = pm.group(1), pm.group(2).strip()
            if key in ("Process", "Cmd line", "Cmdline") and not cur.process:
                cur.process = val.split()[0] if val else None
            elif key == "Package" and not cur.process:
                cur.process = val.split()[0] if val else None
            elif key == "Subject" and not cur.subject:
                cur.subject = val[:160]
    return entries


def tag_counts(entries: list[DropboxEntry]) -> Counter:
    return Counter(e.tag for e in entries)


def per_process(entries: list[DropboxEntry], tags: tuple[str, ...]) -> Counter:
    return Counter(e.process or "?" for e in entries if e.tag in tags)


def dropbox_window(entries: list[DropboxEntry]) -> str | None:
    if not entries:
        return None
    return f"{entries[0].time[:10]} to {entries[-1].time[:10]}"


# ---------------------------------------------------------------- boot reasons

# Android canonical boot reasons: https://source.android.com/docs/core/architecture/bootloader/boot-reason
EXPECTED_PREFIXES = ("reboot", "shutdown,userrequested", "shutdown,", "cold", "recovery", "bootloader")
UNEXPECTED_WORDS = ("panic", "watchdog", "wdog", "hw_reset", "hard,", "thermal", "ocp", "undervoltage",
                    "overtemp", "abnormal", "crash", "kernel", "pmic", "brownout", "security_violation")


@dataclass
class Boot:
    reason: str
    when: str | None   # ISO date if known

    @property
    def kind(self) -> str:
        r = self.reason.lower()
        if "battery" in r or "shutdown,battery" in r:
            return "battery"          # phone ran out of battery
        if any(w in r for w in UNEXPECTED_WORDS):
            return "unexpected"
        if r.startswith(EXPECTED_PREFIXES) or r in ("", "reboot,"):
            return "expected"
        return "unknown"


def parse_boot_history(value: str) -> list[Boot]:
    """persist.sys.boot.reason.history: lines 'reason[,sub],epoch' newest first."""
    boots = []
    for line in (value or "").splitlines():
        line = line.strip()
        if not line:
            continue
        parts = line.rsplit(",", 1)
        reason, when = line, None
        if len(parts) == 2 and parts[1].isdigit():
            reason = parts[0]
            try:
                when = datetime.fromtimestamp(int(parts[1])).strftime("%Y-%m-%d")
            except (OverflowError, OSError, ValueError):
                when = None
        boots.append(Boot(reason.rstrip(","), when))
    return boots
