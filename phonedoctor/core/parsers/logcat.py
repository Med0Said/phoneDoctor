"""logcat -v threadtime parsing and pattern scanning."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..redact import redact

_LINE = re.compile(
    r"^(\d\d-\d\d) (\d\d:\d\d:\d\d\.\d+)\s+(\d+)\s+(\d+)\s+([VDIWEF])\s+(.*?)\s*: (.*)$")


@dataclass
class LogEntry:
    date: str      # MM-DD
    time: str      # HH:MM:SS.mmm
    level: str     # V D I W E F
    tag: str
    msg: str
    buffer: str = "main"

    @property
    def stamp(self) -> str:
        return f"{self.date} {self.time[:8]}"

    def line(self) -> str:
        return f"{self.stamp} {self.level} {self.tag}: {self.msg}"


@dataclass
class Logcat:
    entries: list[LogEntry] = field(default_factory=list)
    raw_lines: int = 0

    @property
    def available(self) -> bool:
        return bool(self.entries)

    def _live(self) -> list[LogEntry]:
        """Entries of the rolling buffers (the crash buffer keeps old lines much longer)."""
        live = [e for e in self.entries if e.buffer != "crash"]
        return live or self.entries

    def window(self) -> str:
        """Human description of the period the log covers."""
        live = self._live()
        if not live:
            return "no log data"
        start = min(live, key=lambda e: (e.date, e.time))
        end = max(live, key=lambda e: (e.date, e.time))
        return f"{start.stamp} to {end.stamp}, {len(self.entries)} lines"

    def window_hours(self) -> float | None:
        if len(self.entries) < 2:
            return None
        def secs(e: LogEntry) -> float:
            m, d = (int(x) for x in e.date.split("-"))
            h, mi, s = e.time.split(":")
            return ((m * 31 + d) * 24 + int(h)) * 3600 + int(mi) * 60 + float(s)
        times = sorted(secs(e) for e in self._live())
        return max((times[-1] - times[0]) / 3600, 0.01)


def parse_logcat(text: str) -> Logcat:
    lc = Logcat()
    buffer = "main"
    for line in (text or "").replace("\r", "").splitlines():
        lc.raw_lines += 1
        if line.startswith("--------- beginning of "):
            buffer = line.rsplit(" ", 1)[-1].strip()
            continue
        m = _LINE.match(line)
        if m:
            date, time, _pid, _tid, level, tag, msg = m.groups()
            lc.entries.append(LogEntry(date, time, level, tag.strip(), msg, buffer))
    return lc


@dataclass
class Match:
    count: int
    first: str
    last: str
    examples: list[str]


def scan(lc: Logcat, pattern: str | re.Pattern, levels: str = "VDIWEF",
         tag_pattern: str | None = None, max_examples: int = 5) -> Match | None:
    """Count log entries whose 'tag: msg' matches `pattern`."""
    pat = re.compile(pattern, re.I) if isinstance(pattern, str) else pattern
    tag_re = re.compile(tag_pattern, re.I) if tag_pattern else None
    hits: list[LogEntry] = []
    for e in lc.entries:
        if e.level not in levels:
            continue
        if tag_re and not tag_re.search(e.tag):
            continue
        if pat.search(f"{e.tag}: {e.msg}"):
            hits.append(e)
    if not hits:
        return None
    return Match(len(hits), hits[0].stamp, hits[-1].stamp,
                 [redact(h.line())[:300] for h in hits[-max_examples:]])
