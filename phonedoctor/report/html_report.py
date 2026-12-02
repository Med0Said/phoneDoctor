"""Render a ScanResult to a single self-contained HTML file."""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from .. import APP_NAME, __version__
from ..core.categories import CATEGORIES, category_title
from ..core.liquid import LIMITATION
from ..core.models import Kind, ScanResult, SEVERITY, Status
from ..core.scoring import issues, score_label
from . import svg_chart

TEMPLATES = Path(__file__).parent / "templates"

STATUS_LABEL = {
    Status.OK: "OK", Status.WARNING: "Warning", Status.CRITICAL: "Critical",
    Status.UNKNOWN: "Unknown", Status.SKIPPED: "Skipped",
}


def _env() -> Environment:
    env = Environment(loader=FileSystemLoader(TEMPLATES), autoescape=select_autoescape(["html", "j2"]))
    env.filters["status_label"] = lambda s: STATUS_LABEL.get(Status(s), str(s))
    env.filters["status_class"] = lambda s: Status(s).value.lower()
    env.tests["startswith"] = lambda v, prefix: str(v or "").startswith(prefix)
    env.filters["pretty_json"] = lambda v: json.dumps(v, indent=2, ensure_ascii=False, default=str)
    return env


def _fmt_date(iso: str) -> str:
    try:
        return datetime.fromisoformat(iso).strftime("%d %B %Y, %H:%M")
    except (ValueError, TypeError):
        return iso or "?"


def build_context(scan: ScanResult) -> dict:
    by_cat: dict[str, list] = {}
    for r in scan.results:
        by_cat.setdefault(r.category, []).append(r)
    sections = []
    for cs in scan.category_scores:
        results = sorted(by_cat.get(cs.category, []), key=lambda r: -SEVERITY[r.status])
        raw: dict[str, str] = {}
        for r in by_cat.get(cs.category, []):
            for cmd, out in r.raw_data.items():
                raw.setdefault(cmd, str(out))
        sections.append({
            "raw": raw,
            "id": cs.category,
            "title": cs.title,
            "description": CATEGORIES[cs.category].description if cs.category in CATEGORIES else "",
            "score": cs.score,
            "score_color": svg_chart.score_color(cs.score),
            "worst": cs.worst,
            "coverage": cs.coverage,
            "unknown": cs.counts.get("UNKNOWN", 0),
            "bar": svg_chart.bar(cs.score),
            "results": results,
        })
    top = issues(scan)
    hw = [r for r in top if r.kind == Kind.HARDWARE]
    sw = [r for r in top if r.kind != Kind.HARDWARE]
    unknown = [r for r in scan.results if r.status == Status.UNKNOWN and r.kind != Kind.INFO]
    return {
        "app": APP_NAME,
        "version": __version__,
        "scan": scan,
        "device_name": scan.device_name(),
        "device": scan.device,
        "date": _fmt_date(scan.finished_at or scan.started_at),
        "gauge": svg_chart.gauge(scan.overall_score, 200, score_label(scan.overall_score)),
        "score_label": score_label(scan.overall_score),
        "coverage_pct": round(scan.overall_coverage * 100),
        "top_issues": top[:8],
        "hardware_issues": hw,
        "software_issues": sw,
        "unknown_results": unknown,
        "sections": sections,
        "category_title": category_title,
        "liquid_limitation": LIMITATION,
    }


def render_html(scan: ScanResult) -> str:
    return _env().get_template("report.html.j2").render(**build_context(scan))


def write_html(scan: ScanResult, path: str | Path) -> Path:
    path = Path(path)
    path.write_text(render_html(scan), encoding="utf-8")
    return path


def render_compare(cmp) -> str:
    """HTML page for a core.compare.Comparison."""
    return _env().get_template("compare.html.j2").render(
        app=APP_NAME, version=__version__, cmp=cmp, device_name=cmp.new.device_name(),
        old_date=_fmt_date(cmp.old.started_at or cmp.old.finished_at),
        new_date=_fmt_date(cmp.new.started_at or cmp.new.finished_at), category_title=category_title)
