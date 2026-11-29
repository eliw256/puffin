"""Text ink extents from kicad-cli's SVG export, for checking lint's text model."""

from __future__ import annotations

import re
from decimal import Decimal

_GROUP = re.compile(r'<g class="stroked-text"><desc>(.*?)</desc>(.*?)</g>', re.S)
_POINT = re.compile(r"[ML]\s*([\-\d.]+)[ ,]([\-\d.]+)")


def _unescape(text: str) -> str:
    return (text.replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"')
            .replace("&apos;", "'").replace("&amp;", "&"))  # fmt: skip


def ink_boxes(svg: str) -> list[tuple[str, tuple[Decimal, Decimal, Decimal, Decimal]]]:
    """(text, ink bounding box in mm) for every stroked text in the SVG."""
    found = []
    for match in _GROUP.finditer(svg):
        points = [(Decimal(x), Decimal(y)) for x, y in _POINT.findall(match[2])]
        if not points:
            continue
        xs, ys = [p[0] for p in points], [p[1] for p in points]
        found.append((_unescape(match[1]), (min(xs), min(ys), max(xs), max(ys))))
    return found
