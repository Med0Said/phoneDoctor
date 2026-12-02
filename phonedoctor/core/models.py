"""Standard data types shared by checks, scoring, GUI and reports."""
from __future__ import annotations

import enum
import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class Status(str, enum.Enum):
    OK = "OK"
    WARNING = "WARNING"
    CRITICAL = "CRITICAL"
    UNKNOWN = "UNKNOWN"   # data could not be read: never treated as a pass
    SKIPPED = "SKIPPED"   # not run (option off, root missing, device gone...)


# Higher = more severe. Used to sort issue lists.
SEVERITY = {
    Status.CRITICAL: 4,
    Status.WARNING: 3,
    Status.UNKNOWN: 2,
    Status.OK: 1,
    Status.SKIPPED: 0,
}


class Kind(str, enum.Enum):
    HARDWARE = "hardware"
    SOFTWARE = "software"
    INFO = "info"          # descriptive only, never scored


@dataclass
class Metric:
    """One measured value shown in the report next to its normal range."""
    label: str
    value: Any
    unit: str = ""
    normal: str = ""            # human readable normal range, "" if none
    status: Status | None = None
    source: str = ""            # where the value came from (command / file)

    def display(self) -> str:
        if self.value is None or self.value == "":
            return "not available"
        return f"{self.value} {self.unit}".strip()


@dataclass
class CheckResult:
    id: str
    category: str
    title: str
    status: Status
    value: Any = None
    details: str = ""            # technical explanation
    recommendation: str = ""     # plain-language advice
    raw_data: dict[str, Any] = field(default_factory=dict)
    kind: Kind = Kind.HARDWARE
    metrics: list[Metric] = field(default_factory=list)
    requires_root: bool = False

    def to_dict(self) -> dict:
        d = asdict(self)
        d["status"] = self.status.value
        d["kind"] = self.kind.value
        for m in d["metrics"]:
            if m["status"] is not None:
                m["status"] = Status(m["status"]).value
        return d

    @classmethod
    def from_dict(cls, d: dict) -> CheckResult:
        d = dict(d)
        d["status"] = Status(d["status"])
        d["kind"] = Kind(d.get("kind", "hardware"))
        metrics = []
        for m in d.get("metrics", []):
            m = dict(m)
            if m.get("status") is not None:
                m["status"] = Status(m["status"])
            metrics.append(Metric(**m))
        d["metrics"] = metrics
        return cls(**d)


@dataclass
class CategoryScore:
    category: str
    title: str
    score: int | None           # None when nothing in the category could be read
    worst: Status
    counts: dict[str, int] = field(default_factory=dict)
    coverage: float = 0.0       # share of scored checks with a known status


@dataclass
class ScanResult:
    tool_version: str
    started_at: str
    finished_at: str = ""
    device: dict[str, Any] = field(default_factory=dict)
    options: dict[str, Any] = field(default_factory=dict)
    results: list[CheckResult] = field(default_factory=list)
    category_scores: list[CategoryScore] = field(default_factory=list)
    overall_score: int | None = None
    overall_coverage: float = 0.0
    complete: bool = True
    errors: list[str] = field(default_factory=list)

    @staticmethod
    def now() -> str:
        return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")

    def to_dict(self) -> dict:
        return {
            "format": "phonedoctor-scan/1",
            "tool_version": self.tool_version,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "device": self.device,
            "options": self.options,
            "results": [r.to_dict() for r in self.results],
            "category_scores": [
                {**asdict(c), "worst": c.worst.value} for c in self.category_scores
            ],
            "overall_score": self.overall_score,
            "overall_coverage": self.overall_coverage,
            "complete": self.complete,
            "errors": self.errors,
        }

    @classmethod
    def from_dict(cls, d: dict) -> ScanResult:
        if d.get("format", "").split("/")[0] != "phonedoctor-scan":
            raise ValueError("Not a PhoneDoctor scan file")
        return cls(
            tool_version=d.get("tool_version", "?"),
            started_at=d.get("started_at", ""),
            finished_at=d.get("finished_at", ""),
            device=d.get("device", {}),
            options=d.get("options", {}),
            results=[CheckResult.from_dict(r) for r in d.get("results", [])],
            category_scores=[
                CategoryScore(**{**c, "worst": Status(c["worst"])})
                for c in d.get("category_scores", [])
            ],
            overall_score=d.get("overall_score"),
            overall_coverage=d.get("overall_coverage", 0.0),
            complete=d.get("complete", True),
            errors=d.get("errors", []),
        )

    def save(self, path: str | Path) -> None:
        Path(path).write_text(
            json.dumps(self.to_dict(), indent=2, ensure_ascii=False, default=str),
            encoding="utf-8",
        )

    @classmethod
    def load(cls, path: str | Path) -> ScanResult:
        return cls.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))

    def device_name(self) -> str:
        return self.device.get("display_name") or self.device.get("model") or "Android device"
