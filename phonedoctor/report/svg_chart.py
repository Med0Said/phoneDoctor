"""Inline SVG graphics for the self-contained report (no external requests)."""
from __future__ import annotations

import math
from html import escape


def score_color(score: int | None) -> str:
    if score is None:
        return "#8a8f98"
    if score >= 85:
        return "#2e9e5b"
    if score >= 65:
        return "#d9a400"
    if score >= 40:
        return "#e07b00"
    return "#d64545"


def gauge(score: int | None, size: int = 180, label: str = "") -> str:
    """Semicircular-ish ring gauge with the score in the middle."""
    r = size * 0.4
    c = size / 2
    stroke = size * 0.09
    circ = 2 * math.pi * r
    frac = 0 if score is None else max(0, min(100, score)) / 100
    color = score_color(score)
    text = "?" if score is None else str(score)
    return (
        f'<svg class="gauge" width="{size}" height="{size}" viewBox="0 0 {size} {size}" '
        f'role="img" aria-label="Health score {escape(text)}">'
        f'<circle cx="{c}" cy="{c}" r="{r}" fill="none" stroke="#e6e8eb" stroke-width="{stroke}"/>'
        f'<circle cx="{c}" cy="{c}" r="{r}" fill="none" stroke="{color}" stroke-width="{stroke}" '
        f'stroke-linecap="round" stroke-dasharray="{circ * frac:.1f} {circ:.1f}" '
        f'transform="rotate(-90 {c} {c})"/>'
        f'<text x="{c}" y="{c + size * 0.06}" text-anchor="middle" font-size="{size * 0.26:.0f}" '
        f'font-weight="700" fill="#1d232b">{escape(text)}</text>'
        f'<text x="{c}" y="{c + size * 0.2}" text-anchor="middle" font-size="{size * 0.08:.0f}" '
        f'fill="#5b6470">{escape(label)}</text>'
        "</svg>"
    )


def bar(score: int | None, width: int = 160) -> str:
    frac = 0 if score is None else max(0, min(100, score)) / 100
    return (
        f'<svg width="{width}" height="10" viewBox="0 0 {width} 10" aria-hidden="true">'
        f'<rect width="{width}" height="10" rx="5" fill="#e6e8eb"/>'
        f'<rect width="{width * frac:.1f}" height="10" rx="5" fill="{score_color(score)}"/></svg>'
    )
