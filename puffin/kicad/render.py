"""Rendered previews: kicad-cli's SVG export of a schematic, cropped to a region, plus a PNG
(rasterized with resvg) that a model can inspect visually."""

from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from puffin.kicad.export import KiCadCliError, find_kicad_cli

Region = tuple[float, float, float, float]  # x0, y0, x1, y1 in mm, schematic coordinates


def export_svg(schematic: Path, text: bytes | None = None) -> str:
    """The whole schematic as SVG (mm units, schematic coordinates), from a temp copy of its
    folder so libraries resolve; `text` replaces the schematic's content in that copy."""
    exe = find_kicad_cli()
    if exe is None:
        raise KiCadCliError("kicad-cli not found; set PUFFIN_KICAD_CLI or install KiCad 8+")
    with tempfile.TemporaryDirectory(prefix="puffin-render-") as tmp:
        folder = Path(tmp) / "sch"
        shutil.copytree(
            schematic.parent,
            folder,
            ignore=shutil.ignore_patterns("*-backups", "*.lck", "_autosave-*"),
        )
        target = folder / schematic.name
        if text is not None:
            target.write_bytes(text)
        out = Path(tmp) / "svg"
        result = subprocess.run(
            [
                str(exe),
                "sch",
                "export",
                "svg",
                "--exclude-drawing-sheet",
                "-o",
                str(out),
                str(target),
            ],
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        files = sorted(out.glob("*.svg"))
        if result.returncode != 0 or not files:
            raise KiCadCliError(f"kicad-cli svg export failed: {result.stderr.strip()[-300:]}")
        return files[0].read_text(encoding="utf-8")


def crop(svg: str, region: Region, pad: float = 5.0) -> str:
    """The same SVG showing only `region` (plus `pad` mm), which may lie outside the page."""
    x0, y0, x1, y1 = region[0] - pad, region[1] - pad, region[2] + pad, region[3] + pad
    w, h = x1 - x0, y1 - y0

    def head(match: re.Match[str]) -> str:
        tag = match.group(0)
        tag = re.sub(r'\swidth="[^"]*"', f' width="{w:.4f}mm"', tag)
        tag = re.sub(r'\sheight="[^"]*"', f' height="{h:.4f}mm"', tag)
        return re.sub(r'viewBox="[^"]*"', f'viewBox="{x0:.4f} {y0:.4f} {w:.4f} {h:.4f}"', tag)

    return re.sub(r"<svg\b[^>]*>", head, svg, count=1)


def to_png(svg: str, px_per_mm: float = 8.0) -> bytes:
    """PNG bytes at `px_per_mm` (8 px/mm makes 1.27 mm text about 10 px tall), white background.

    resvg-py 0.5.0 rejects sizes in mm ("SVG has an invalid size"), so the root size is
    rewritten in pixels from the viewBox before rendering.
    """
    import resvg_py

    match = re.search(r'viewBox="[\d.\-]+ [\d.\-]+ ([\d.]+) ([\d.]+)"', svg)
    if match is None:
        raise ValueError("the SVG has no viewBox")
    w, h = float(match[1]) * px_per_mm, float(match[2]) * px_per_mm

    def head(tag: re.Match[str]) -> str:
        text = re.sub(r'\swidth="[^"]*"', f' width="{w:.0f}"', tag.group(0))
        return re.sub(r'\sheight="[^"]*"', f' height="{h:.0f}"', text)

    sized = re.sub(r"<svg\b[^>]*>", head, svg[svg.index("<svg") :], count=1)
    return bytes(resvg_py.svg_to_bytes(svg_string=sized, background="#ffffff"))


def render(
    schematic: Path, region: Region | None = None, text: bytes | None = None, px_per_mm: float = 8.0
) -> tuple[str, bytes]:
    """(svg, png) of the schematic, cropped to `region` when given."""
    svg = export_svg(schematic, text)
    if region is not None:
        svg = crop(svg, region)
    return svg, to_png(svg, px_per_mm)
