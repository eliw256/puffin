"""Stored template layouts (docs/M5_AUTHORING.md §c): a small schematic the template's author
draws in KiCad, translated as one block into the incoming area.

How the author draws `layout.kicad_sch`:
- one symbol per template component, its Reference set to the component's local name (`R_CC1`)
  and its lib_id the symbol Puffin places for that part (with the default parameters);
- wires, junctions and no-connect markers as usual;
- a local label on every net that leaves the block or that the author wants named, its text the
  template net name (`DP_CONN`, or a port such as `VBUS`); power symbols are allowed for ports
  bound to power nets (their value is the port name, e.g. a `power:GND` valued `GND`).

On translation every item moves by one grid-aligned offset; refs become the allocated ones,
label text the bound or instance net name, and uuids are deterministic. Symbols of components
left out by `when` are skipped. Connectivity is not trusted: kicad-cli verification and ERC
check the result like any other addition.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

from puffin.core.models import Instance
from puffin.kicad.lint import read_drawing
from puffin.kicad.schematic import Node, Point, Schematic, SchematicError, at_of, read_schematic
from puffin.kicad.writeback import Refusal

D = Decimal
Box = tuple[Decimal, Decimal, Decimal, Decimal]
LAYOUT_GRID = D("1.27")


@dataclass
class FieldPlacement:
    at: Point
    angle: int
    justify: str | None
    hidden: bool


@dataclass
class Layout:
    """A parsed layout file: the schematic, its bounding box, and each symbol's field places."""

    path: Path
    sch: Schematic
    box: Box
    fields: dict[str, dict[str, FieldPlacement]] = field(default_factory=dict)  # ref -> name ->


def read_layout(path: Path) -> Layout:
    """Parse a layout file; Refusal if it is not a usable single-sheet schematic."""
    try:
        text = path.read_text(encoding="utf-8")
        sch = read_schematic(text)
    except (OSError, UnicodeDecodeError, SchematicError) as exc:
        raise Refusal(f"layout {path.name}: {exc}") from exc
    if sch.has_sheets:
        raise Refusal(f"layout {path.name} has sub-sheets; draw the block on one sheet")
    drawing = read_drawing(text, set())
    boxes = [b.box for b in drawing.bodies] + [t.box for t in drawing.texts]
    boxes += [(min(w.a[0], w.b[0]), min(w.a[1], w.b[1]), max(w.a[0], w.b[0]),
               max(w.a[1], w.b[1])) for w in drawing.wires]  # fmt: skip
    if not boxes:
        raise Refusal(f"layout {path.name} is empty")
    box = (
        min(b[0] for b in boxes),
        min(b[1] for b in boxes),
        max(b[2] for b in boxes),
        max(b[3] for b in boxes),
    )
    layout = Layout(path, sch, box)
    for ref, inst in sch.instances.items():
        layout.fields[ref] = {}
        for prop in inst.node.children("property"):
            atoms = prop.atoms()
            if not atoms:
                continue
            at, angle, _ = at_of(prop)
            effects = prop.child("effects")
            justify = effects.child("justify") if effects is not None else None
            hide = effects.child("hide") if effects is not None else None
            hidden = hide is not None and hide.atoms()[:1] != ["no"]
            if prop.child("hide") is not None:
                hidden = prop.child("hide").atoms()[:1] != ["no"]  # type: ignore[union-attr]
            layout.fields[ref][atoms[0]] = FieldPlacement(
                at, angle, " ".join(justify.atoms()) if justify is not None else None, hidden
            )
    for what, point in _anchors(sch):
        if point[0] % LAYOUT_GRID or point[1] % LAYOUT_GRID:
            raise Refusal(f"layout {path.name}: {what} at ({point[0]}, {point[1]}) is off the "
                          "1.27 mm grid")  # fmt: skip
    return layout


def _anchors(sch: Schematic) -> list[tuple[str, Point]]:
    found: list[tuple[str, Point]] = [(f"symbol {r}", i.at) for r, i in sch.instances.items()]
    found += [("wire end", p) for w in sch.wires for p in (w.a, w.b)]
    found += [(f"label {lb.name}", lb.at) for lb in sch.labels]
    found += [(m.kind, m.at) for m in sch.markers]
    return found


def net_names(
    nets: Mapping[str, list[str]], instance: Instance, net_of: Mapping[str, str]
) -> dict[str, str]:
    """Template net name -> the graph net it became, from any placed endpoint on it.

    `nets` is the template's nets as LOCAL.PIN strings (all entries, active or not)."""
    names: dict[str, str] = {}
    for net, pins in nets.items():
        for pin in pins:
            local, name = pin.split(".", 1)
            ref = instance.components.get(local)
            final = net_of.get(f"{ref}.{name}") if ref else None
            if final is not None:
                names[net] = final
                break
    return names


def check_symbols(
    layout: Layout, instance: Instance, chosen: Mapping[str, str], all_locals: set[str]
) -> list[str]:
    """Problems with the layout's symbols: `chosen` maps each placed local to the lib_id Puffin
    places for it; `all_locals` is every component the template has."""
    problems: list[str] = []
    drawn = {r: i for r, i in layout.sch.instances.items() if not i.lib_id.startswith("power:")}
    for local, lib_id in chosen.items():
        inst = drawn.get(local)
        if inst is None:
            problems.append(f"the layout has no symbol for {local}")
        elif inst.lib_id != lib_id:
            problems.append(f"{local} is drawn as {inst.lib_id}; Puffin places {lib_id}")
        elif inst.unit != 1:
            problems.append(f"{local} uses unit {inst.unit}; only unit 1 is supported")
    for ref in sorted(set(drawn) - all_locals):
        problems.append(f"the layout's symbol {ref} is not a component of the template")
    return problems


def uuid_of(node: Node) -> str:
    found = node.child("uuid")
    return found.atoms()[0] if found is not None and found.atoms() else ""


def orphaned(layout: Layout, skipped: set[str]) -> set[str]:
    """uuids of the wires, junctions, labels, no-connects and power symbols that connect only to
    pins of `skipped` symbols (components an option leaves out): they go with those symbols."""
    if not skipped:
        return set()
    sch = layout.sch
    try:
        pins = {ref: {p.point for p in sch.pin_ends(ref)} for ref in sch.instances}
    except SchematicError as exc:
        raise Refusal(f"layout {layout.path.name}: {exc}") from exc
    # groups of connected points: wire ends, joined where they meet or touch a wire's middle
    points: list[Point] = [p for w in sch.wires for p in (w.a, w.b)]
    points += [lb.at for lb in sch.labels] + [m.at for m in sch.markers]
    points += [p for ps in pins.values() for p in ps]
    parent: dict[Point, Point] = {p: p for p in points}

    def find(p: Point) -> Point:
        while parent[p] != p:
            parent[p] = parent[parent[p]]
            p = parent[p]
        return p

    def union(a: Point, b: Point) -> None:
        parent[find(a)] = find(b)

    for wire in sch.wires:
        union(wire.a, wire.b)
        for p in points:
            if wire.passes_through(p):
                union(p, wire.a)
    power = {r for r, i in sch.instances.items() if i.lib_id.startswith("power:")}
    reaches: dict[Point, set[str]] = {}
    for ref, ends in pins.items():
        if ref in power:
            continue
        for p in ends:
            reaches.setdefault(find(p), set()).add(ref)
    dead = {root for root, refs in reaches.items() if refs and refs <= skipped}
    drop: set[str] = set()
    drop |= {uuid_of(w.node) for w in sch.wires if find(w.a) in dead}
    drop |= {uuid_of(lb.node) for lb in sch.labels if find(lb.at) in dead}
    drop |= {uuid_of(m.node) for m in sch.markers if find(m.at) in dead}
    drop |= {uuid_of(sch.instances[r].node) for r in power
             if any(find(p) in dead for p in pins[r])}  # fmt: skip
    return drop
