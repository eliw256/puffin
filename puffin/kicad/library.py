"""KiCad symbol libraries: find a symbol by lib_id and embed it the way KiCad does.

Libraries resolve through the project's `sym-lib-table`, then the user's global table, then the
stock library folder next to kicad-cli, then Puffin's own `Puffin` library (parts/symbols), which
holds symbols the stock libraries lack. Derived symbols (`extends`) are flattened, as KiCad
does when it embeds a symbol into a schematic's `lib_symbols`.
"""

from __future__ import annotations

import os
import re
import sys
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

from puffin.kicad.export import find_kicad_cli
from puffin.kicad.schematic import LibPin, Node, SchematicError, _lib_pins, num, parse


class LibraryError(Exception):
    """A symbol cannot be found or embedded. The message says why."""


_LIB_ENTRY = re.compile(r'\(lib\s+\(name\s+"([^"]+)"\)\s*\(type\s+"[^"]*"\)\s*\(uri\s+"([^"]+)"\)')


def _stock_dir() -> Path | None:
    configured = os.environ.get("KICAD9_SYMBOL_DIR")
    if configured:
        return Path(configured)
    cli = find_kicad_cli()
    if cli is None:
        return None
    for candidate in (
        cli.resolve().parents[1] / "SharedSupport" / "symbols",  # macOS app bundle
        cli.resolve().parents[1] / "share" / "kicad" / "symbols",  # Linux / Windows installs
    ):
        if candidate.is_dir():
            return candidate
    return None


def _global_table() -> Path | None:
    configured = os.environ.get("KICAD_CONFIG_HOME")
    if configured:
        base = Path(configured)
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Preferences" / "kicad"
    elif sys.platform == "win32":
        base = Path(os.environ.get("APPDATA", "")) / "kicad"
    else:
        base = Path.home() / ".config" / "kicad"
    table = base / "9.0" / "sym-lib-table"
    return table if table.is_file() else None


def library_paths(schematic_dir: Path) -> dict[str, Path]:
    """Library name -> .kicad_sym path; the project table wins over the global one."""
    stock = _stock_dir()
    variables = {"KIPRJMOD": str(schematic_dir)}
    if stock is not None:
        variables["KICAD9_SYMBOL_DIR"] = str(stock)
    found: dict[str, Path] = {}
    tables = [schematic_dir / "sym-lib-table", _global_table()]
    for table in tables:
        if table is None or not table.is_file():
            continue
        for name, uri in _LIB_ENTRY.findall(table.read_text(encoding="utf-8")):
            resolved = re.sub(r"\$\{(\w+)\}", lambda m: variables.get(m[1], m[0]), uri)
            if "${" not in resolved and Path(resolved).is_file():
                found.setdefault(name, Path(resolved))
    if stock is not None:
        for library in stock.glob("*.kicad_sym"):
            found.setdefault(library.stem, library)
    own = puffin_symbol_library()
    if own.is_file():
        found.setdefault("Puffin", own)
    return found


def puffin_symbol_library() -> Path:
    """Puffin's own symbol library: next to the bundled parts."""
    from puffin.library.loader import bundled_parts_dir

    return bundled_parts_dir() / "symbols" / "Puffin.kicad_sym"


@dataclass
class LibSymbol:
    lib_id: str
    text: str  # the embedded form: `(symbol "Lib:Name" ...)`, indented for lib_symbols
    pins: list[LibPin]
    extent: tuple[Decimal, Decimal, Decimal, Decimal]  # min x, min y, max x, max y; y up
    power: bool = False
    pin_numbers: list[str] = field(default_factory=list)


def _block(text: str, node: Node) -> str:
    start = text.rfind("\n", 0, node.start) + 1
    return text[start : node.end]


def _symbols(root: Node) -> dict[str, Node]:
    return {s.atoms()[0]: s for s in root.children("symbol") if s.atoms()}


def _flatten(text: str, symbols: dict[str, Node], name: str) -> str:
    """The symbol's text with inheritance resolved: the parent's body under this name and
    with this symbol's own properties."""
    node = symbols[name]
    parent = node.child("extends")
    if parent is None:
        return _block(text, node)
    base_name = parent.atoms()[0]
    if base_name not in symbols:
        raise LibraryError(f"{name} extends {base_name}, which is not in the library")
    base_text = _flatten(text, symbols, base_name)
    base = parse(f"(kicad_symbol_lib\n{base_text}\n)", "kicad_symbol_lib").children("symbol")[0]
    shifted = f"(kicad_symbol_lib\n{base_text}\n)"
    own = {p.atoms()[0]: _block(text, p) for p in node.children("property") if p.atoms()}
    pieces: list[tuple[int, int, str]] = []
    for prop in base.children("property"):
        key = prop.atoms()[0] if prop.atoms() else ""
        if key in own:
            start = shifted.rfind("\n", 0, prop.start) + 1
            pieces.append((start, prop.end, own.pop(key)))
    out = shifted
    for start, end, replacement in sorted(pieces, reverse=True):
        out = out[:start] + replacement + out[end:]
    out = out[len("(kicad_symbol_lib\n") : -len("\n)")]
    out = out.replace(f'(symbol "{base_name}"', f'(symbol "{name}"', 1)
    out = re.sub(rf'\(symbol "{re.escape(base_name)}_(\d+_\d+)"', rf'(symbol "{name}_\1"', out)
    if own:  # properties the parent lacks go after its last property
        last = max(out.rfind("\n\t\t(property "), 0)
        close = out.find("\n\t\t)", last)
        extra = "\n" + "\n".join(own.values())
        out = out[: close + 4] + extra + out[close + 4 :]
    return out


def load_symbol(lib_id: str, schematic_dir: Path) -> LibSymbol:
    """The symbol `Lib:Name`, ready to embed. LibraryError if it cannot be found."""
    if ":" not in lib_id:
        raise LibraryError(f"'{lib_id}' is not a Lib:Name symbol id")
    lib, name = lib_id.split(":", 1)
    path = library_paths(schematic_dir).get(lib)
    if path is None or not path.is_file():
        raise LibraryError(f"symbol library '{lib}' is not in any sym-lib-table or KiCad's own")
    text = path.read_text(encoding="utf-8")
    try:
        symbols = _symbols(parse(text, "kicad_symbol_lib"))
    except SchematicError as exc:
        raise LibraryError(f"{path}: {exc}") from exc
    if name not in symbols:
        raise LibraryError(f"symbol '{name}' is not in library '{lib}' ({path})")
    flat = _flatten(text, symbols, name)
    embedded = "\n".join("\t" + line if line else line for line in flat.split("\n"))
    embedded = embedded.replace(f'(symbol "{name}"', f'(symbol "{lib_id}"', 1)
    node = parse(f"(kicad_sch\n\t(lib_symbols\n{embedded}\n\t)\n)").children("lib_symbols")[0]
    pins = _lib_pins(node).get(lib_id, [])
    symbol = node.children("symbol")[0]
    return LibSymbol(
        lib_id,
        embedded,
        pins,
        _extent(symbol, pins),
        power=symbol.child("power") is not None,
        pin_numbers=[p.number for p in pins],
    )


def _extent(symbol: Node, pins: list[LibPin]) -> tuple[Decimal, Decimal, Decimal, Decimal]:
    """Bounding box of the body graphics and pin ends, library coordinates (y up)."""
    xs: list[Decimal] = [p.at[0] for p in pins]
    ys: list[Decimal] = [p.at[1] for p in pins]
    for unit in symbol.children("symbol"):
        for shape in unit.items:
            if not isinstance(shape, Node):
                continue
            for key in ("start", "end", "center", "mid"):
                point = shape.child(key)
                if point is not None and len(point.atoms()) >= 2:
                    xs.append(num(point.atoms()[0]))
                    ys.append(num(point.atoms()[1]))
            pts = shape.child("pts")
            for xy in pts.children("xy") if pts is not None else []:
                xs.append(num(xy.atoms()[0]))
                ys.append(num(xy.atoms()[1]))
            if shape.head == "circle":
                center, radius = shape.child("center"), shape.child("radius")
                if center is not None and radius is not None:
                    r = num(radius.atoms()[0])
                    cx, cy = num(center.atoms()[0]), num(center.atoms()[1])
                    xs += [cx - r, cx + r]
                    ys += [cy - r, cy + r]
    if not xs:
        return Decimal(0), Decimal(0), Decimal(0), Decimal(0)
    return min(xs), min(ys), max(xs), max(ys)
