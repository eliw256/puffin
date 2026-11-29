"""The additions writer (docs/M5_AUTHORING.md §c): new symbols, labels and power symbols written
into a KiCad schematic, in an incoming area, verified by kicad-cli.

Only additions: new symbol instances (their library symbols embedded if missing), a short wire
stub and a local label (or a power symbol) on every connected pin, and no-connect markers on
unconnected pins. The one change near existing items is joining a free existing pin (a
template port bound to, say, U1.GPIO20): a stub and label at its end, and its no-connect marker
removed. Nothing else that exists is moved or edited. uuids are deterministic.
"""

from __future__ import annotations

import difflib
import hashlib
import json
import re
import subprocess
import tempfile
import uuid
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING, Any

from puffin.core import ProjectModel
from puffin.kicad.changes import build_changes
from puffin.kicad.export import KiCadCliError, export_netlist, find_kicad_cli
from puffin.kicad.layout import (
    FieldPlacement,
    Layout,
    check_symbols,
    net_names,
    orphaned,
    read_layout,
    uuid_of,
)
from puffin.kicad.library import LibraryError, LibSymbol, load_symbol
from puffin.kicad.lint import Finding, lint
from puffin.kicad.netlist import Netlist
from puffin.kicad.schematic import (
    Point,
    Schematic,
    SchematicError,
    _lib_pins,
    fmt,
    parse,
    read_schematic,
    rotate,
)
from puffin.kicad.writeback import Refusal, WritebackPlan, _export_copy, lock_file
from puffin.library import PartDefinition, PartLibrary, PartLoadError

if TYPE_CHECKING:
    from puffin.core.models import Instance
    from puffin.templates.loader import TemplateLibrary

Exporter = Callable[[Path], str]
D = Decimal
GRID = D("2.54")
STUB = D("2.54")
CHAR = D("1.27")  # label text advance per character (font 1.27 mm), generous
MARGIN = D("10.16")
GAP = D("5.08")
_NS = uuid.UUID("2f5c1e0a-7b44-4c3f-9d1e-5a0b6c7d8e91")
PAPER = {
    "A4": (D(297), D(210)),
    "A3": (D(420), D(297)),
    "A2": (D(594), D(420)),
    "A1": (D(841), D(594)),
    "A": (D("279.4"), D("215.9")),
    "B": (D("431.8"), D("279.4")),
}
TITLE_BLOCK = (D(112), D(36))  # KiCad's default drawing sheet, bottom right, with its margin


@dataclass
class AdditionsPlan(WritebackPlan):
    area: tuple[float, float, float, float] | None = None  # x0, y0, x1, y1 in mm
    on_page: bool = True
    erc_new: list[str] = field(default_factory=list)
    joined_pins: list[str] = field(default_factory=list)
    lint: list[Finding] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        data = super().to_dict()
        data.update(
            edits=self.edits,
            area=self.area,
            on_page=self.on_page,
            erc_new=self.erc_new,
            joined_pins=self.joined_pins,
            lint=[f.to_dict() for f in self.lint],
        )
        return data


def _snap(value: Decimal, step: Decimal = GRID) -> Decimal:
    return (value / step).quantize(D(1), rounding="ROUND_CEILING") * step


def _q(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


@dataclass
class _Pin:
    number: str
    offset: Point  # from the symbol origin, schematic coordinates (y down)
    outward: int


@dataclass
class _Part:
    ref: str
    part: PartDefinition
    symbol: LibSymbol
    angle: int
    pins: list[_Pin]
    nets: dict[str, str | None]  # pad number -> graph net (None: unconnected)
    box: tuple[Decimal, Decimal, Decimal, Decimal] = (D(0), D(0), D(0), D(0))
    at: Point = (D(0), D(0))
    rank: int = 3  # signal-flow column: 0 connector, 1 protection, 2 series, 3 toward the MCU
    chain: str = ""  # the row: the connector-side net this part hangs off
    order: int = 0  # position of that net on the connector, top to bottom
    side_fields: bool = False  # reference and value to the right (vertical two-pin parts)
    fields: tuple[str, ...] = ()


def _placed_pins(symbol: LibSymbol, angle: int) -> list[_Pin]:
    pins = []
    for pin in symbol.pins:
        if pin.unit not in (0, 1) or pin.style not in (0, 1):
            continue
        offset = rotate((pin.at[0], -pin.at[1]), angle)
        pins.append(_Pin(pin.number, offset, (pin.angle + 180 + angle) % 360))
    return pins


def _direction(outward: int) -> tuple[int, int]:
    return {0: (1, 0), 90: (0, -1), 180: (-1, 0), 270: (0, 1)}[outward % 360]


class _Writer:
    def __init__(self, text: str, sch: Schematic, sha: str, schematic_dir: Path) -> None:
        self.text = text
        self.sch = sch
        self.sha = sha
        self.dir = schematic_dir
        self.items: list[str] = []
        self.removed: list[tuple[int, int]] = []
        self.lib_new: dict[str, str] = {}
        self.notes: list[str] = []
        self.root_uuid = next((a for a in parse(text).child("uuid").atoms()), "")  # type: ignore[union-attr]
        projects = sorted(schematic_dir.glob("*.kicad_pro"))
        self.project = projects[0].stem if projects else ""
        self.power_values = self._power_values()
        self.label_names = {lb.name for lb in sch.labels if lb.kind == "label"}
        taken = [r for r in sch.instances if r.startswith("#PWR")]
        self.pwr_next = 1 + max(
            (int(m[1]) for r in taken if (m := re.match(r"#PWR(\d+)$", r))), default=0
        )

    def uid(self, *parts: str) -> str:
        return str(uuid.uuid5(_NS, ":".join((self.sha, *parts))))

    def _power_values(self) -> dict[str, str]:
        """Power net name -> the lib_id of a power symbol already used for it."""
        values: dict[str, str] = {}
        for inst in self.sch.instances.values():
            if not inst.lib_id.startswith("power:") or inst.lib_id == "power:PWR_FLAG":
                continue
            for prop in inst.node.children("property"):
                atoms = prop.atoms()
                if atoms[:1] == ["Value"] and len(atoms) > 1:
                    values.setdefault(atoms[1], inst.lib_id)
        return values

    # --- emitters --------------------------------------------------------------------

    def _prop(
        self,
        name: str,
        value: str,
        at: Point,
        angle: int = 0,
        *,
        hide: bool,
        justify: str | None = None,
    ) -> str:
        effects = "\t\t\t\t(font\n\t\t\t\t\t(size 1.27 1.27)\n\t\t\t\t)\n"
        if justify:
            effects += f"\t\t\t\t(justify {justify})\n"
        if hide:
            effects += "\t\t\t\t(hide yes)\n"
        return (
            f"\t\t(property {_q(name)} {_q(value)}\n\t\t\t(at {fmt(at[0])} {fmt(at[1])} {angle})\n"
            f"\t\t\t(effects\n{effects}\t\t\t)\n\t\t)\n"
        )

    def instance(
        self,
        ref: str,
        lib_id: str,
        at: Point,
        angle: int,
        props: list[tuple[str, str, bool]],
        pin_numbers: Sequence[str],
        *,
        dnp: bool = False,
        in_bom: bool = True,
        fields_at: Point | None = None,
        fields_left: bool = False,
        placed_fields: Mapping[str, FieldPlacement] | None = None,
        mirror: str | None = None,
        key: str | None = None,
    ) -> None:
        """`fields_at`: where the visible fields stack (bottom line), above the body. Field
        angles are relative to the symbol in KiCad, so they carry the symbol's angle to read
        horizontally. `placed_fields` (a stored layout) gives fields their exact places."""
        x, y = at
        flip = f"\t\t(mirror {mirror})\n" if mirror else ""
        block = (
            f"\t(symbol\n\t\t(lib_id {_q(lib_id)})\n\t\t(at {fmt(x)} {fmt(y)} {angle})\n{flip}"
            f"\t\t(unit 1)\n\t\t(exclude_from_sim no)\n\t\t(in_bom {'yes' if in_bom else 'no'})\n"
            f"\t\t(on_board yes)\n\t\t(dnp {'yes' if dnp else 'no'})\n"
            f"\t\t(uuid {_q(self.uid('symbol', key or ref))})\n"
        )
        shown = [p for p in props if p[2]]
        for name, value, visible in props:
            placed = (placed_fields or {}).get(name)
            if placed is not None:
                block += self._prop(name, value, placed.at, placed.angle, hide=placed.hidden,
                                    justify=placed.justify)  # fmt: skip
            elif placed_fields is not None:
                block += self._prop(name, value, at, hide=True)
            elif visible:
                index = shown.index((name, value, visible))
                base = fields_at or (x + D("2.54"), y - D("1.27"))
                pos = (base[0], base[1] - D("2.54") * (len(shown) - 1 - index))
                # KiCad draws a field at (field angle + symbol angle) and keeps it readable by
                # swapping left and right when that total is 180 or 270 (measured with
                # kicad-cli): pick the angle that reads horizontally and the justify that lands
                # the text right of its anchor.
                field_angle = 90 if angle in (90, 270) else 0
                justify = None
                if fields_left or not fields_at:
                    justify = "right" if (field_angle + angle) % 360 in (180, 270) else "left"
                block += self._prop(name, value, pos, field_angle, hide=False, justify=justify)
            else:
                block += self._prop(name, value, at, hide=True)
        for number in dict.fromkeys(pin_numbers):
            block += (
                f"\t\t(pin {_q(number)}\n\t\t\t(uuid {_q(self.uid('pin', key or ref, number))})"
                "\n\t\t)\n"
            )
        block += (
            f"\t\t(instances\n\t\t\t(project {_q(self.project)}\n"
            f"\t\t\t\t(path {_q('/' + self.root_uuid)}\n\t\t\t\t\t(reference {_q(ref)})\n"
            f"\t\t\t\t\t(unit 1)\n\t\t\t\t)\n\t\t\t)\n\t\t)\n\t)\n"
        )
        self.items.append(block)

    def wire(self, a: Point, b: Point, key: str) -> None:
        self.items.append(
            f"\t(wire\n\t\t(pts\n\t\t\t(xy {fmt(a[0])} {fmt(a[1])}) (xy {fmt(b[0])} {fmt(b[1])})\n"
            f"\t\t)\n\t\t(stroke\n\t\t\t(width 0)\n\t\t\t(type default)\n\t\t)\n"
            f"\t\t(uuid {_q(self.uid('wire', key))})\n\t)\n"
        )

    def label(self, name: str, at: Point, outward: int, key: str) -> None:
        justify = "left bottom" if outward in (0, 90) else "right bottom"
        angle = {0: 0, 90: 90, 180: 180, 270: 270}[outward]
        if outward == 270:
            angle, justify = 90, "right bottom"
        self.items.append(
            f"\t(label {_q(name)}\n\t\t(at {fmt(at[0])} {fmt(at[1])} {angle})\n\t\t(effects\n"
            f"\t\t\t(font\n\t\t\t\t(size 1.27 1.27)\n\t\t\t)\n\t\t\t(justify {justify})\n\t\t)\n"
            f"\t\t(uuid {_q(self.uid('label', key))})\n\t)\n"
        )

    def raw_label(self, name: str, at: Point, angle: int, justify: str | None, key: str) -> None:
        just = f"\t\t\t(justify {justify})\n" if justify else ""
        self.items.append(
            f"\t(label {_q(name)}\n\t\t(at {fmt(at[0])} {fmt(at[1])} {angle})\n\t\t(effects\n"
            f"\t\t\t(font\n\t\t\t\t(size 1.27 1.27)\n\t\t\t)\n{just}\t\t)\n"
            f"\t\t(uuid {_q(self.uid('label', key))})\n\t)\n"
        )

    def junction(self, at: Point, key: str) -> None:
        self.items.append(
            f"\t(junction\n\t\t(at {fmt(at[0])} {fmt(at[1])})\n\t\t(diameter 0)\n"
            f"\t\t(color 0 0 0 0)\n\t\t(uuid {_q(self.uid('junction', key))})\n\t)\n"
        )

    def next_power_ref(self) -> str:
        ref = f"#PWR{self.pwr_next:02d}"
        self.pwr_next += 1
        return ref

    def no_connect(self, at: Point, key: str) -> None:
        self.items.append(
            f"\t(no_connect\n\t\t(at {fmt(at[0])} {fmt(at[1])})\n"
            f"\t\t(uuid {_q(self.uid('nc', key))})\n\t)\n"
        )

    def text_note(self, text: str, at: Point) -> None:
        self.items.append(
            f"\t(text {_q(text)}\n\t\t(exclude_from_sim no)\n\t\t(at {fmt(at[0])} {fmt(at[1])} 0)\n"
            f"\t\t(effects\n\t\t\t(font\n\t\t\t\t(size 1.27 1.27)\n\t\t\t)\n"
            f"\t\t\t(justify left bottom)\n\t\t)\n\t\t(uuid {_q(self.uid('text', text))})\n\t)\n"
        )

    def power(self, net: str, at: Point, outward: int, key: str) -> None:
        lib_id = self.power_values[net]
        body = 270 if "GND" in net.upper() else 90  # where a power symbol's body points at angle 0
        angle = (outward - body) % 360
        ref = self.next_power_ref()
        symbol = self.symbol_for(lib_id)
        dx, dy = _direction(outward)
        beyond = (at[0] + dx * D("5.08"), at[1] + dy * D("5.08") + (D("1.27") if dy == 0 else 0))
        self.instance(
            ref,
            lib_id,
            at,
            angle,
            [
                ("Reference", ref, False),
                ("Value", net, True),
                ("Footprint", "", False),
                ("Datasheet", "", False),
            ],
            symbol.pin_numbers,
            in_bom=False,
            fields_at=beyond,
        )

    def symbol_for(self, lib_id: str) -> LibSymbol:
        """The library symbol, preferring the copy already embedded in the schematic."""
        embedded = self.sch.lib_pins.get(lib_id)
        loaded = load_symbol(lib_id, self.dir) if embedded is None else None
        if loaded is not None:
            self.lib_new.setdefault(lib_id, loaded.text)
            return loaded
        root = parse(self.text).child("lib_symbols")
        node = next(s for s in root.children("symbol") if s.atoms()[:1] == [lib_id])  # type: ignore[union-attr]
        block_start = self.text.rfind("\n", 0, node.start) + 1
        from puffin.kicad.library import _extent

        pins = embedded or []
        return LibSymbol(
            lib_id,
            self.text[block_start : node.end],
            pins,
            _extent(node, pins),
            node.child("power") is not None,
            [p.number for p in pins],
        )

    # --- output ---------------------------------------------------------------------

    def render(self) -> str:
        text = self.text
        edits: list[tuple[int, int, str]] = [(s, e, "") for s, e in self.removed]
        if self.lib_new:
            root = parse(text).child("lib_symbols")
            assert root is not None
            existing = [(s.atoms()[0], s) for s in root.children("symbol")]
            for lib_id, block in sorted(self.lib_new.items()):
                after = next((n for name, n in existing if name > lib_id), None)
                if after is not None:
                    pos = text.rfind("\n", 0, after.start) + 1
                else:
                    pos = text.rfind("\n", 0, root.end - 1) + 1
                edits.append((pos, pos, block + "\n"))
        anchor = text.find("\n\t(sheet_instances")
        anchor = anchor + 1 if anchor >= 0 else text.rfind("\n)") + 1
        edits.append((anchor, anchor, "".join(self.items)))
        for start, end, replacement in sorted(edits, key=lambda e: (e[0], e[1]), reverse=True):
            text = text[:start] + replacement + text[end:]
        return text


def _label_length(name: str) -> Decimal:
    return D(len(name)) * CHAR + D("1.27")


def _content_box(sch: Schematic) -> tuple[Decimal, Decimal, Decimal, Decimal]:
    pts: list[Point] = [p.point for p in sch.all_pin_ends()]
    pts += (
        [w.a for w in sch.wires] + [w.b for w in sch.wires] + [i.at for i in sch.instances.values()]
    )
    for lb in sch.labels:  # labels reach beyond their anchor
        dx = _label_length(lb.name)
        pts += [
            lb.at,
            (lb.at[0] + (dx if lb.angle == 0 else -dx if lb.angle == 180 else 0), lb.at[1]),
        ]
    if not pts:
        return D(0), D(0), D(0), D(0)
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return min(xs) - D(8), min(ys) - D(8), max(xs) + D(8), max(ys) + D(8)


def _body(part: _Part) -> tuple[Decimal, Decimal, Decimal, Decimal]:
    ex0, ey0, ex1, ey1 = part.symbol.extent  # library coordinates, y up
    corners = [rotate((cx, -cy), part.angle) for cx in (ex0, ex1) for cy in (ey0, ey1)]
    return (min(c[0] for c in corners), min(c[1] for c in corners),
            max(c[0] for c in corners), max(c[1] for c in corners))  # fmt: skip


def _box(part: _Part, label_of: Callable[[str | None], str | None]) -> None:
    """The part's footprint on the sheet: body, pin stubs with their labels, and fields."""
    bx0, by0, bx1, by1 = _body(part)
    xs, ys = [bx0, bx1], [by0, by1]
    for pin in part.pins:
        name = label_of(part.nets.get(pin.number))
        reach = STUB + (_label_length(name) if name else D("2.54"))
        dx, dy = _direction(pin.outward)
        tip = (pin.offset[0] + dx * reach, pin.offset[1] + dy * reach)
        across = D("1.9") if name else D("1.5")  # a label's text height either side of its line
        xs += [tip[0], pin.offset[0] - across * dy, pin.offset[0] + across * dy]
        ys += [tip[1], pin.offset[1] - across * dx, pin.offset[1] + across * dx]
        if dx == 0 and name:  # vertical label text is as wide as it is tall
            xs += [pin.offset[0] - D("1.9"), pin.offset[0] + D("1.9")]
    widest = max((len(f) for f in part.fields), default=0)
    if part.side_fields:
        xs.append(bx1 + D("2.54") + (D("0.95") * widest + D("0.45")) * D("1.27") + D("1.27"))
        part.box = (min(xs), min(ys) - D("1.27"), max(xs), max(ys) + D("1.27"))
    else:
        part.box = (min(xs), min(ys) - D("6.35"), max(xs), max(ys) + D("1.27"))
        half = (D("0.95") * widest + D("0.5")) * D("1.27") / 2
        mid = (bx0 + bx1) / 2
        part.box = (min(part.box[0], mid - half), part.box[1], max(part.box[2], mid + half),
                    part.box[3])  # fmt: skip


def _classify(parts: list[_Part], ground: set[str], rails: set[str]) -> None:
    """Rank and orient parts by signal flow from the connector: connector (with its pull-downs)
    first, then protection, then series parts, then what sits toward the MCU."""

    def signal(net: str | None) -> bool:
        return net is not None and net not in ground and net not in rails

    nets_of = {p.ref: {n for n in p.nets.values() if n is not None} for p in parts}
    connectors = [p for p in parts if p.part.kind == "connector"]
    distance: dict[str, int] = {p.ref: 0 for p in connectors}
    via: dict[str, str] = {}
    net_dist: dict[str, int] = {}
    frontier = list(connectors)
    while frontier:  # breadth first over signal nets
        nxt: list[_Part] = []
        for part in frontier:
            for net in sorted(n for n in nets_of[part.ref] if signal(n)):
                net_dist.setdefault(net, distance[part.ref])
                for other in parts:
                    if other.ref not in distance and net in nets_of[other.ref]:
                        distance[other.ref] = distance[part.ref] + 1
                        via[other.ref] = via.get(part.ref) or net
                        nxt.append(other)
        frontier = nxt
    row_of: dict[str, int] = {}
    for connector in connectors:  # rows follow the connector's pins, top to bottom
        for pin in sorted(connector.pins, key=lambda p: (p.offset[1], p.offset[0])):
            pin_net = connector.nets.get(pin.number)
            if pin_net is not None and pin_net not in ground:
                row_of.setdefault(pin_net, len(row_of))
    for part in parts:
        pads = list(dict.fromkeys(part.nets))
        nets = [part.nets[n] for n in pads]
        two = len(set(pads)) == 2 and len(part.pins) == 2
        grounded = two and any(n in ground for n in nets)
        railed = two and any(n in rails for n in nets)
        if part.part.kind == "connector":
            part.rank = 0
        elif grounded and distance.get(part.ref) == 1:
            part.rank = 0  # a pull-down on a connector net stays with the connector
        elif part.part.kind == "protection" or (grounded and railed):
            part.rank = 1
        elif two and all(signal(n) for n in nets):
            part.rank = 2
        else:
            part.rank = 3
        chain: str = via.get(part.ref) or next((n for n in nets if n and n in rails), "")
        if part.part.kind == "connector":
            chain = ""
        part.chain = chain
        part.order = row_of.get(chain, len(row_of) + 1)
        if two:
            _orient(part, ground, rails, net_dist, grounded=grounded, railed=railed)


def _orient(part: _Part, ground: set[str], rails: set[str], net_dist: dict[str, int], *,
            grounded: bool, railed: bool) -> None:  # fmt: skip
    """A two-pin part: ground at the bottom, a rail at the top, signal flowing left to right."""

    def score(angle: int) -> int:
        outs = {p.number: p.outward for p in _placed_pins(part.symbol, angle)}
        total = 0
        for pad, net in part.nets.items():
            way = outs.get(pad)
            if net in ground:
                total += 4 if way == 270 else 0
            elif net in rails:
                total += 2 if way == 90 else 0
            elif grounded or railed:
                total += 1 if way == 90 else 0
        if not grounded and not railed:  # series: the connector side on the left
            near = min(part.nets.items(), key=lambda kv: net_dist.get(kv[1] or "", 99))[0]
            total += 4 if outs.get(near) == 180 else 0
        return total

    part.angle = max((0, 90, 180, 270), key=lambda a: (score(a), -a))
    part.pins = _placed_pins(part.symbol, part.angle)
    part.side_fields = all(p.offset[0] == 0 for p in part.pins)


def _arrange(parts: list[_Part]) -> tuple[Decimal, Decimal]:
    """Place parts relative to (0, 0): the connector with its pull-downs at the left, then a
    grid of signal-flow columns (protection, then series parts) and chain rows; each chain's
    MCU-side parts sit under its series parts, which keeps the block roughly square."""

    def size(group: list[_Part]) -> tuple[Decimal, Decimal]:
        if not group:
            return D(0), D(0)
        return (D(sum((p.box[2] - p.box[0] for p in group), D(0))) + GAP * (len(group) - 1),
                max(p.box[3] - p.box[1] for p in group))  # fmt: skip

    def put(group: list[_Part], x: Decimal, y: Decimal) -> None:
        for part in group:
            part.at = (_snap(x - part.box[0]), _snap(y - part.box[1]))
            x += part.box[2] - part.box[0] + GAP

    def by_ref(group: Iterable[_Part]) -> list[_Part]:
        return sorted(group, key=lambda p: p.ref)

    connectors = by_ref(p for p in parts if p.rank == 0 and p.part.kind == "connector")
    pulls = sorted((p for p in parts if p.rank == 0 and p.part.kind != "connector"),
                   key=lambda p: (p.order, p.ref))  # fmt: skip
    y = D(0)
    for connector in connectors:
        put([connector], D(0), y)
        y += connector.box[3] - connector.box[1] + GAP
    if pulls:
        put(pulls, D(0), y)
    head_w = max([size([c])[0] for c in connectors] + [size(pulls)[0]])
    rows = sorted({(p.order, p.chain) for p in parts if p.rank > 0})
    cell = {(r, c): by_ref(p for p in parts if p.rank == c and (p.order, p.chain) == r)
            for r in rows for c in (1, 2, 3)}  # fmt: skip

    def stacked(r: tuple[int, str]) -> tuple[Decimal, Decimal]:
        top, bottom = size(cell[(r, 2)]), size(cell[(r, 3)])
        gap = GAP if cell[(r, 2)] and cell[(r, 3)] else D(0)
        return max(top[0], bottom[0]), top[1] + gap + bottom[1]

    width1 = max((size(cell[(r, 1)])[0] for r in rows), default=D(0))
    x1 = head_w + GAP * 2 if (connectors or pulls) else D(0)
    x2 = x1 + width1 + (GAP * 2 if width1 else D(0))
    y = D(0)
    for r in rows:
        put(cell[(r, 1)], x1, y)
        put(cell[(r, 2)], x2, y)
        under = y + size(cell[(r, 2)])[1] + (GAP if cell[(r, 2)] else D(0))
        # MCU-side parts sit under the series part, toward its right-hand (MCU) end
        offset = max(D(0), size(cell[(r, 2)])[0] - size(cell[(r, 3)])[0])
        put(cell[(r, 3)], x2 + offset, under)
        y += max(size(cell[(r, 1)])[1], stacked(r)[1]) + GAP
    xs = [p.at[0] + p.box[0] for p in parts] + [p.at[0] + p.box[2] for p in parts]
    ys = [p.at[1] + p.box[1] for p in parts] + [p.at[1] + p.box[3] for p in parts]
    return D(max(xs) - min(xs)), D(max(ys) - min(ys))


def _shift(parts: list[_Part], dx: Decimal, dy: Decimal) -> None:
    for part in parts:
        part.at = (_snap(part.at[0] + dx), _snap(part.at[1] + dy))


@dataclass
class _Join:
    endpoint: str
    ref: str
    pad: str
    net: str


def plan_additions(
    project_dir: Path,
    schematic: str,
    before: ProjectModel,
    after: ProjectModel,
    library: PartLibrary,
    *,
    note: str,
    verify_with: Exporter | None = export_netlist,
    erc: bool = True,
    templates: TemplateLibrary | None = None,
) -> AdditionsPlan:
    """The verified schematic edit that adds the parts `after` has and `before` lacks.

    With `templates`, a new template instance whose template has a stored layout
    (`layout.kicad_sch`) is placed from that layout; other new parts are auto-placed."""
    plan = AdditionsPlan(schematic, [], False)
    path = project_dir / schematic
    try:
        if not path.resolve().is_relative_to(project_dir.resolve()):
            raise Refusal(f"{schematic} is outside the project")
        if lock_file(path).exists():
            raise Refusal(
                f"{path.name} is open in KiCad ({lock_file(path).name} exists); close it "
                "first, or KiCad will overwrite the change on its next save"
            )
        plan.original = path.read_bytes()
        text = plan.original.decode("utf-8")
        sch = read_schematic(text)
        if sch.has_sheets:
            raise Refusal("the schematic has sub-sheets; the additions writer handles root sheets")
        modified, plan.edits, joins, area, on_page = _write(
            text, sch, path.parent, schematic, before, after, library, note, templates
        )
        plan.modified = modified.encode("utf-8")
        plan.area, plan.on_page = area, on_page
        plan.extra_files, library_notes = puffin_library_files(project_dir, path, modified)
        plan.edits += library_notes
        plan.joined_pins = [j.endpoint for j in joins]
        plan.lint = lint(modified, text, pin_nets=_pin_nets(after, library),
                         ground_nets=_ground_nets(after, library),
                         rail_nets=_rail_nets(after, library, text))  # fmt: skip
        errors = [f for f in plan.lint if f.severity == "error"]
        if errors:
            raise Refusal(f"layout lint found {len(errors)} error(s), first: {errors[0]}")
        plan.diff = "".join(
            difflib.unified_diff(
                text.splitlines(keepends=True),
                modified.splitlines(keepends=True),
                schematic,
                schematic,
            )
        )
        if verify_with is not None:
            new_refs = _new_refs(before, after, schematic)
            verify_additions(
                path, plan.modified, new_refs, joins, after, library, schematic, verify_with
            )
            plan.verified = True
            if erc:
                beside = {Path(rel).relative_to(Path(schematic).parent).as_posix(): data
                          for rel, (_, data) in plan.extra_files.items()}  # fmt: skip
                plan.erc_new = erc_difference(path, plan.modified, set(new_refs), beside)
        plan.available = True
    except (Refusal, SchematicError, LibraryError, OSError) as exc:
        plan.reason = str(exc)
    return plan


PUFFIN_URI = "${KIPRJMOD}/Puffin.kicad_sym"


def puffin_library_files(
    project_dir: Path, schematic: Path, modified: str
) -> tuple[dict[str, tuple[bytes | None, bytes]], list[str]]:
    """The KiCad project changes that let it find the Puffin symbols the edit places: those
    symbols copied into `Puffin.kicad_sym` in the schematic's folder (only the ones used) and a
    `Puffin` entry in its sym-lib-table. Never a path into Puffin's own folder, which would
    break when the project moves to another machine."""
    from puffin.kicad.library import _block, _symbols, puffin_symbol_library

    used = sorted({lib.split(":", 1)[1] for lib in
                   re.findall(r'\(lib_id "(Puffin:[^"]+)"\)', modified)})  # fmt: skip
    if not used:
        return {}, []
    folder = schematic.parent
    rel = folder.relative_to(project_dir)
    files: dict[str, tuple[bytes | None, bytes]] = {}
    notes: list[str] = []

    table = folder / "sym-lib-table"
    table_before = table.read_bytes() if table.is_file() else None
    table_text = table_before.decode("utf-8") if table_before is not None else ""
    entry = re.search(r'\(lib\s+\(name\s+"Puffin"\)[^\n]*?\(uri\s+"([^"]+)"\)', table_text)
    if entry is not None and entry[1] != PUFFIN_URI:
        notes.append(f"{(rel / 'sym-lib-table').as_posix()} already lists a Puffin library at "
                     f"{entry[1]}; left as it is")  # fmt: skip
        return {}, notes
    if entry is None:
        line = (f'  (lib (name "Puffin")(type "KiCad")(uri "{PUFFIN_URI}")(options "")'
                '(descr "Symbols placed by Puffin"))\n')  # fmt: skip
        if table_before is None:
            new_table = f"(sym_lib_table\n  (version 7)\n{line})\n"
        else:
            close = table_text.rstrip().rfind(")")
            new_table = table_text[:close] + line + table_text[close:].lstrip("\n")
            if not new_table.endswith("\n"):
                new_table += "\n"
        files[(rel / "sym-lib-table").as_posix()] = (table_before, new_table.encode("utf-8"))
        notes.append(f"{(rel / 'sym-lib-table').as_posix()}: "
                     f"{'created with' if table_before is None else 'added'} library Puffin "
                     f"({PUFFIN_URI})")  # fmt: skip

    source = puffin_symbol_library().read_text(encoding="utf-8")
    from puffin.kicad.schematic import parse as parse_sexpr

    ours = _symbols(parse_sexpr(source, "kicad_symbol_lib"))
    target = folder / "Puffin.kicad_sym"
    target_before = target.read_bytes() if target.is_file() else None
    if target_before is not None:
        text = target_before.decode("utf-8")
        have = set(_symbols(parse_sexpr(text, "kicad_symbol_lib")))
    else:
        text = '(kicad_symbol_lib\n\t(version 20241209)\n\t(generator "puffin")\n' \
               '\t(generator_version "9.0")\n)\n'  # fmt: skip
        have = set()
    missing = [name for name in used if name not in have]
    if missing:
        close = text.rstrip().rfind(")")
        blocks = "".join(_block(source, ours[name]) + "\n" for name in missing)
        text = text[:close].rstrip("\n") + "\n" + blocks + ")\n"
        files[(rel / "Puffin.kicad_sym").as_posix()] = (target_before, text.encode("utf-8"))
        notes.append(f"{(rel / 'Puffin.kicad_sym').as_posix()}: "
                     f"{'created with' if target_before is None else 'added'} "
                     f"{', '.join(missing)}")  # fmt: skip
    return files, notes


def _pin_nets(model: ProjectModel, library: PartLibrary) -> dict[tuple[str, str], str | None]:
    """(ref, pad number) -> graph net, for every component pad."""
    net_of = {e: n for n, eps in model.nets.items() for e in eps}
    found: dict[tuple[str, str], str | None] = {}
    for ref, component in model.components.items():
        try:
            part = library.get(component.part)
        except PartLoadError:
            continue
        for name, pin in part.pins.items() if part else []:
            for number in pin.numbers:
                found[(ref, str(number))] = net_of.get(f"{ref}.{name}")
    return found


def _ground_nets(model: ProjectModel, library: PartLibrary) -> set[str]:
    """Nets holding a power pin on the gnd rail."""
    found = {"GND"}
    for net, endpoints in model.nets.items():
        for endpoint in endpoints:
            ref, pin = endpoint.split(".", 1)
            component = model.components.get(ref)
            try:
                part = library.get(component.part) if component else None
            except PartLoadError:
                part = None
            if part is not None and pin in part.pins and part.pins[pin].rail == "gnd":
                found.add(net)
    return found


def _rail_nets(model: ProjectModel, library: PartLibrary, text: str) -> set[str]:
    """Supply nets: those drawn with power symbols in the schematic, and declared rails."""
    powered = {
        value
        for block in re.findall(r'\(lib_id "power:[^"]+"\)[\s\S]*?\n\t\)\n', text)
        for value in re.findall(r'\(property "Value" "([^"]+)"', block)[:1]
    }
    declared = {n for rail in model.rails.values() for n in rail.nets}
    return (powered | declared | set(model.rails)) - _ground_nets(model, library) - {"PWR_FLAG"}


def _new_refs(before: ProjectModel, after: ProjectModel, schematic: str) -> list[str]:
    boards = {n for n, b in after.boards.items() if b.kicad_schematic == schematic}
    return [
        r for r, c in after.components.items() if r not in before.components and c.board in boards
    ]


def _write(
    text: str,
    sch: Schematic,
    folder: Path,
    schematic: str,
    before: ProjectModel,
    after: ProjectModel,
    library: PartLibrary,
    note: str,
    templates: TemplateLibrary | None = None,
) -> tuple[str, list[str], list[_Join], tuple[float, float, float, float], bool]:
    new_refs = _new_refs(before, after, schematic)
    if not new_refs:
        raise Refusal("this proposal adds no part to this schematic")
    clash = sorted(set(new_refs) & set(sch.instances))
    if clash:
        raise Refusal(f"{', '.join(clash)} already exist in {schematic}; re-annotate first")
    sha = hashlib.sha256(text.encode("utf-8")).hexdigest()
    writer = _Writer(text, sch, sha, folder)
    net_of = {e: n for n, eps in after.nets.items() for e in eps}
    old_net_of = {e: n for n, eps in before.nets.items() for e in eps}

    def connection(net: str | None) -> str | None:
        if net is None:
            return None
        if net.startswith("AUTO("):
            raise Refusal(f"net {net} has no name in KiCad; name it in KiCad first")
        return net

    # existing pins joined to a net: they must be free in KiCad, and nothing else may change
    joins: list[_Join] = []
    for ref, component in before.components.items():
        if ref not in after.components:
            raise Refusal(f"{ref} is removed by this proposal; the writer only adds")
        try:
            part = library.get(component.part)
        except PartLoadError:
            part = None
        if part is None:
            continue
        for pin in part.pins:
            endpoint = f"{ref}.{pin}"
            old, new = old_net_of.get(endpoint), net_of.get(endpoint)
            if old == new:
                continue
            if old is not None:
                raise Refusal(f"{endpoint} moves from {old} to {new}; the writer only adds")
            if ref not in sch.instances:
                raise Refusal(f"{ref} is not on the root sheet of {schematic}")
            numbers = part.pins[pin].numbers
            if len(numbers) != 1:
                raise Refusal(f"{endpoint} maps to {len(numbers)} pads; connect it in KiCad")
            assert new is not None
            joins.append(_Join(endpoint, ref, str(numbers[0]), connection(new) or new))

    blocks = _layout_blocks(before, after, library, templates, new_refs, net_of, connection)
    covered = {ref for block in blocks for ref in block.refs}
    parts: list[_Part] = []
    for ref in [r for r in new_refs if r not in covered]:
        component = after.components[ref]
        part = library.get(component.part)
        lib_id = part.symbol_for(dict(component.params)) if part else None
        if part is None or not lib_id:
            raise Refusal(f"{ref}: part {component.part} names no KiCad symbol (`symbol:`)")
        symbol = writer.symbol_for(lib_id)
        vertical_pair = len(symbol.pins) == 2 and all(p.at[0] == 0 for p in symbol.pins)
        angle = 90 if vertical_pair else 0
        pad_net: dict[str, str | None] = {}
        for pin_name, definition in part.pins.items():
            for number in definition.numbers:
                pad_net[str(number)] = connection(net_of.get(f"{ref}.{pin_name}"))
        missing = sorted(set(symbol.pin_numbers) - set(pad_net))
        if missing:
            raise Refusal(f"{ref}: symbol {lib_id} pins {', '.join(missing)} are not in {part.id}")
        parts.append(_Part(ref, part, symbol, angle, _placed_pins(symbol, angle), pad_net))

    ground = _ground_nets(after, library)
    rails = (set(writer.power_values) | {n for r in after.rails.values() for n in r.nets}
             | set(after.rails)) - ground  # fmt: skip
    for item in parts:
        component = after.components[item.ref]
        item.fields = (item.ref, str(component.value) if component.value is not None else "")
    _classify(parts, ground, rails)
    for item in parts:
        _box(item, lambda net: net)
    width, height = _arrange(parts) if parts else (D(0), D(0))
    # the auto-placed parts first, then each stored layout below them, as rigid blocks
    stack = ([(width, height)] if parts else []) + [
        (b.layout.box[2] - b.layout.box[0], b.layout.box[3] - b.layout.box[1]) for b in blocks
    ]
    width = max(w for w, _ in stack)
    height = sum(h for _, h in stack) + GAP * 2 * (len(stack) - 1)
    page = PAPER.get(_paper(text), PAPER["A4"])
    _, _, cx1, cy1 = _content_box(sch)
    edge = D("12.7")
    regions = [
        (cx1 + MARGIN, edge, page[0] - edge, page[1] - edge - TITLE_BLOCK[1]),  # right
        (edge + D("2.54"), cy1 + MARGIN, page[0] - edge, page[1] - edge - TITLE_BLOCK[1]),
        (edge + D("2.54"), cy1 + MARGIN, page[0] - edge - TITLE_BLOCK[0], page[1] - edge),
    ]
    fits = [r for r in regions if r[2] - r[0] >= width and r[3] - r[1] >= height + D(5)]
    on_page = bool(fits)
    origin = (fits[0][0], fits[0][1] + D(5)) if fits else (page[0] + MARGIN, edge + D(5))
    boxes: list[tuple[Decimal, Decimal, Decimal, Decimal]] = []
    cursor = origin[1]
    if parts:
        left = min(p.at[0] + p.box[0] for p in parts)
        top = min(p.at[1] + p.box[1] for p in parts)
        _shift(parts, origin[0] - left, origin[1] - top)
        boxes += [(p.at[0] + p.box[0], p.at[1] + p.box[1], p.at[0] + p.box[2],
                   p.at[1] + p.box[3]) for p in parts]  # fmt: skip
        cursor = max(b[3] for b in boxes) + GAP * 2
    for block in blocks:
        x0, y0, x1, y1 = block.layout.box
        block.offset = (_snap(origin[0] - x0), _snap(cursor - y0))
        boxes.append((x0 + block.offset[0], y0 + block.offset[1],
                      x1 + block.offset[0], y1 + block.offset[1]))  # fmt: skip
        cursor = boxes[-1][3] + GAP * 2
    area_x0 = min(b[0] for b in boxes)
    area_y0 = min(b[1] for b in boxes)
    area_x1 = max(b[2] for b in boxes)
    area_y1 = max(b[3] for b in boxes)
    # the note sits above the block: snap down, so it never lands inside it
    note_y = (area_y0 / GRID).quantize(D(1), rounding="ROUND_FLOOR") * GRID - D("2.54")
    writer.text_note(note, (_snap(area_x0), note_y))
    notes: list[str] = []
    if not on_page:
        notes.append("the incoming area is outside the page: it did not fit; move it in KiCad")
    for block in blocks:
        notes += _place_layout(writer, block, after)

    def attach(point: Point, outward: int, net: str, key: str) -> str:
        dx, dy = _direction(outward)
        end = (point[0] + dx * STUB, point[1] + dy * STUB)
        writer.wire(point, end, key)
        if net in writer.power_values:
            writer.power(net, end, outward, key)
            return f"power symbol {net}"
        writer.label(net, end, outward, key)
        return f"label {net}"

    for item in parts:
        x, y = item.at
        component = after.components[item.ref]
        props: list[tuple[str, str, bool]] = [
            ("Reference", item.ref, True),
            ("Value", str(component.value) if component.value is not None else "~", True),
            ("Footprint", component.footprint or "", False),
            ("Datasheet", "~", False),
            ("Puffin_Part", component.part, False),
            ("Puffin_Board", component.board, False),
        ]
        props += [
            (name.capitalize(), str(v), False) for name, v in sorted(component.params.items())
        ]
        bx0, _, bx1, _ = _body(item)
        shown = 1 + (component.value is not None)
        if item.side_fields:
            anchor = (_snap(x + bx1 + D("2.54"), D("1.27")),
                      _snap(y + D("1.27") * (shown - 1) / 2 + D("0.635"), D("1.27")))  # fmt: skip
        else:
            anchor = (_snap(x + (bx0 + bx1) / 2, D("1.27")),
                      _snap(y + item.box[1] + D("1.27") * 4, D("1.27")))  # fmt: skip
        writer.instance(
            item.ref,
            item.symbol.lib_id,
            (x, y),
            item.angle,
            props,
            item.symbol.pin_numbers,
            dnp=component.dnp,
            fields_at=anchor,
            fields_left=item.side_fields,
        )
        by_point: dict[Point, list[_Pin]] = {}
        for placed_pin in item.pins:
            point = (x + placed_pin.offset[0], y + placed_pin.offset[1])
            by_point.setdefault(point, []).append(placed_pin)
        for point, pins in by_point.items():
            nets = {item.nets.get(p.number) for p in pins}
            if len(nets) > 1:
                raise Refusal(
                    f"{item.ref}: pins {', '.join(p.number for p in pins)} share a point "
                    f"but are on different nets"
                )
            net = nets.pop()
            key = f"{item.ref}:{pins[0].number}"
            if net is None:
                writer.no_connect(point, key)
            else:
                attach(point, pins[0].outward, net, key)
        notes.append(
            f"{item.ref} ({item.symbol.lib_id}) placed at ({fmt(x)}, {fmt(y)})"
            + ("; DNP" if component.dnp else "")
        )

    for join in joins:
        try:
            end = sch.pin_end(join.ref, join.pad)
        except SchematicError as exc:
            raise Refusal(str(exc)) from exc
        markers = [m for m in sch.markers if m.at == end.point]
        others = [w for w in sch.wires if w.touches(end.point) or w.passes_through(end.point)]
        others += [lb for lb in sch.labels if lb.at == end.point]  # type: ignore[misc]
        pins_here = [
            p
            for p in sch.all_pin_ends()
            if p.point == end.point and (p.ref, p.number) != (join.ref, join.pad)
        ]
        if others or pins_here or any(m.kind != "no_connect" for m in markers):
            raise Refusal(f"{join.endpoint} is not free in KiCad; connect it there")
        for marker in markers:
            start = text.rfind("\n", 0, marker.node.start) + 1
            writer.removed.append((start, marker.node.end + 1))
        what = attach(end.point, end.outward, join.net, f"join:{join.endpoint}")
        notes.append(
            f"{join.endpoint}: {what} added at the existing pin"
            + ("; its no-connect marker removed" if markers else "")
        )

    return (
        writer.render(),
        notes,
        joins,
        (float(area_x0), float(area_y0 - D("5.08")), float(area_x1), float(area_y1)),
        on_page,
    )


@dataclass
class _LayoutBlock:
    instance: str
    spec: Instance
    template: str
    layout: Layout
    names: dict[str, str]  # template net -> graph net
    refs: list[str]
    lib_ids: dict[str, str]  # local -> lib_id placed
    offset: Point = (D(0), D(0))


def _layout_blocks(
    before: ProjectModel,
    after: ProjectModel,
    library: PartLibrary,
    templates: TemplateLibrary | None,
    new_refs: list[str],
    net_of: Mapping[str, str],
    connection: Callable[[str | None], str | None],
) -> list[_LayoutBlock]:
    """New template instances on this schematic whose template has a stored layout."""
    blocks: list[_LayoutBlock] = []
    if templates is None:
        return blocks
    for name, spec in sorted(after.instances.items()):
        if name in before.instances:
            continue
        refs = [r for r in spec.components.values() if r in new_refs]
        if not refs:
            continue
        loaded = templates.get(spec.template)
        if loaded is None or not loaded.definition.layout:
            continue
        if not loaded.layout_checked:
            raise Refusal(f"the stored layout of {spec.template} could not be checked against "
                          "the template (kicad-cli is needed)")  # fmt: skip
        layout = read_layout(loaded.folder / loaded.definition.layout)
        lib_ids: dict[str, str] = {}
        for local, ref in spec.components.items():
            component = after.components[ref]
            part = library.get(component.part)
            lib_id = part.symbol_for(dict(component.params)) if part else None
            if not lib_id:
                raise Refusal(f"{ref}: part {component.part} names no KiCad symbol (`symbol:`)")
            lib_ids[local] = lib_id
        problems = check_symbols(layout, spec, lib_ids, set(loaded.definition.components))
        if problems:
            raise Refusal(f"stored layout of {spec.template}: " + "; ".join(problems))
        template_nets = {n: [e.pin for e in entries]
                         for n, entries in loaded.definition.nets.items()}  # fmt: skip
        names = net_names(template_nets, spec, net_of)
        for net in names.values():
            connection(net)
        blocks.append(_LayoutBlock(name, spec, spec.template, layout, names, refs, lib_ids))
    return blocks


def _place_layout(writer: _Writer, block: _LayoutBlock, after: ProjectModel) -> list[str]:
    """Emit a stored layout's items, moved by `block.offset`."""
    dx, dy = block.offset
    layout = block.layout

    def moved(point: Point) -> Point:
        return (point[0] + dx, point[1] + dy)

    def key(node: Any) -> str:
        return f"layout:{block.instance}:{uuid_of(node)}"

    notes: list[str] = []
    skipped = {r for r, i in layout.sch.instances.items()
               if not i.lib_id.startswith("power:") and r not in block.spec.components}  # fmt: skip
    gone = orphaned(layout, skipped)
    for local, drawn in layout.sch.instances.items():
        if uuid_of(drawn.node) in gone:
            continue
        placed = {n: FieldPlacement(moved(f.at), f.angle, f.justify, f.hidden)
                  for n, f in layout.fields.get(local, {}).items()}  # fmt: skip
        if drawn.lib_id.startswith("power:"):
            value = next((p.atoms()[1] for p in drawn.node.children("property")
                          if p.atoms()[:1] == ["Value"] and len(p.atoms()) > 1), "")  # fmt: skip
            net = block.names.get(value)
            if net is None:
                raise Refusal(f"stored layout of {block.template}: power symbol {value} is not "
                              "a template net")  # fmt: skip
            lib_id = writer.power_values.get(net)
            if lib_id is None:
                # the bound net is drawn with labels in this schematic: a label at the pin
                outward = 270 if "GND" in value.upper() else 90
                writer.label(net, moved(drawn.at), outward, key(drawn.node))
                notes.append(f"{block.instance}: power symbol {value} drawn as label {net}")
                continue
            writer.symbol_for(lib_id)
            pwr = writer.next_power_ref()
            pwr_props = [("Reference", pwr, False), ("Value", net, True),
                         ("Footprint", "", False), ("Datasheet", "", False)]  # fmt: skip
            writer.instance(pwr, lib_id, moved(drawn.at), drawn.angle, pwr_props,
                            writer.symbol_for(lib_id).pin_numbers, in_bom=False,
                            placed_fields=placed, mirror=drawn.mirror,
                            key=key(drawn.node))  # fmt: skip
            continue
        if local not in block.spec.components:
            notes.append(f"{block.instance}: {local} is left out by its parameters; its "
                         "layout symbol and the wiring only it uses are skipped")  # fmt: skip
            continue
        ref = block.spec.components[local]
        component = after.components[ref]
        lib_id = block.lib_ids[local]
        symbol = writer.symbol_for(lib_id)
        props: list[tuple[str, str, bool]] = [
            ("Reference", ref, True),
            ("Value", str(component.value) if component.value is not None else "~", True),
            ("Footprint", component.footprint or "", False),
            ("Datasheet", "~", False),
            ("Puffin_Part", component.part, False),
            ("Puffin_Board", component.board, False),
        ]
        props += [
            (name.capitalize(), str(v), False) for name, v in sorted(component.params.items())
        ]
        writer.instance(ref, lib_id, moved(drawn.at), drawn.angle, props, symbol.pin_numbers,
                        dnp=component.dnp, placed_fields=placed,
                        mirror=drawn.mirror)  # fmt: skip
        notes.append(
            f"{ref} ({lib_id}) placed from the stored layout at ({fmt(moved(drawn.at)[0])}, "
            f"{fmt(moved(drawn.at)[1])})" + ("; DNP" if component.dnp else "")
        )
    for wire in layout.sch.wires:
        if uuid_of(wire.node) not in gone:
            writer.wire(moved(wire.a), moved(wire.b), key(wire.node))
    for marker in layout.sch.markers:
        if uuid_of(marker.node) in gone:
            continue
        if marker.kind == "junction":
            writer.junction(moved(marker.at), key(marker.node))
        else:
            writer.no_connect(moved(marker.at), key(marker.node))
    for label in layout.sch.labels:
        if uuid_of(label.node) in gone:
            continue
        if label.kind != "label":
            raise Refusal(f"stored layout of {block.template}: {label.kind} {label.name}; "
                          "use local labels")  # fmt: skip
        net = block.names.get(label.name)
        if net is None:
            raise Refusal(f"stored layout of {block.template}: label {label.name} is not a "
                          "template net with a placed pin")  # fmt: skip
        if net in writer.power_values:
            # power nets are drawn with their power symbol, as the auto-placer does (KiCad 9
            # would also join a root-sheet label of the same name): ground down, supplies up
            outward = 270 if "GND" in net.upper() else 90
            writer.power(net, moved(label.at), outward, key(label.node))
            notes.append(f"{block.instance}: label {label.name} drawn as the {net} power symbol")
            continue
        effects = label.node.child("effects")
        justify = effects.child("justify") if effects is not None else None
        writer.raw_label(net, moved(label.at), label.angle,
                         " ".join(justify.atoms()) if justify is not None else None,
                         key(label.node))  # fmt: skip
    notes.append(f"{block.instance}: placed from {block.template}'s stored layout "
                 f"({layout.path.name}), moved by ({fmt(dx)}, {fmt(dy)})")  # fmt: skip
    return notes


def _paper(text: str) -> str:
    match = re.search(r'\(paper "([^"]+)"', text)
    return match[1] if match else "A4"


# --- verification -----------------------------------------------------------------------


def _name(net: str) -> str:
    return net[1:] if net.startswith("/") else net


def split_names(netlist: Netlist) -> set[str]:
    """Names that more than one net shares once the sheet path is dropped ("/X" and "X"). Pad
    comparison goes by name, so two such nets would otherwise look like one."""
    seen: dict[str, int] = {}
    for net in netlist.nets:
        if net.kind != "unconnected":
            seen[_name(net.name)] = seen.get(_name(net.name), 0) + 1
    return {name for name, count in seen.items() if count > 1}


def verify_additions(
    path: Path,
    modified: bytes,
    new_refs: list[str],
    joins: list[_Join],
    after: ProjectModel,
    library: PartLibrary,
    schematic: str,
    export: Exporter,
) -> None:
    """Refusal unless kicad-cli sees the old connectivity untouched plus exactly the new
    parts' pads on their nets (and the joined pins), in sync with the edited graph."""
    try:
        old = _export_copy(path, None, export)
        new = _export_copy(path, modified, export)
    except KiCadCliError as exc:
        raise Refusal(f"kicad-cli is needed to verify the additions: {exc}") from exc
    added = set(new_refs)
    joined = {(j.ref, j.pad): j.net for j in joins}

    def nets(netlist: Netlist) -> dict[tuple[str, str], str | None]:
        found: dict[tuple[str, str], str | None] = {}
        for net in netlist.nets:
            for node in net.nodes:
                found[(node.ref, node.pin)] = None if net.kind == "unconnected" else _name(net.name)
        return found

    newly_split = sorted(split_names(new) - split_names(old))
    if newly_split:
        raise Refusal(
            f"verification failed: {', '.join(newly_split)} would be more than one net in "
            "KiCad under one name; nothing was changed"
        )
    before_nodes, after_nodes = nets(old), nets(new)
    for node, net in before_nodes.items():
        expected = joined.get(node, net)
        if after_nodes.get(node) != expected:
            raise Refusal(
                f"verification failed: {node[0]} pad {node[1]} is on "
                f"{after_nodes.get(node)} after the edit, expected {expected}; "
                "nothing was changed"
            )
    for ref in new_refs:
        part = library.get(after.components[ref].part)
        assert part is not None
        for pin_name, definition in part.pins.items():
            want = next((n for n, eps in after.nets.items() if f"{ref}.{pin_name}" in eps), None)
            for number in definition.numbers:
                got = after_nodes.get((ref, str(number)), "missing")
                if got != want:
                    raise Refusal(
                        f"verification failed: {ref} pad {number} is on {got}, "
                        f"expected {want}; nothing was changed"
                    )
    extra = {n for n in after_nodes if n not in before_nodes and n[0] not in added}
    if extra:
        raise Refusal(f"verification failed: unexpected pads {sorted(extra)}; nothing was changed")
    changes = build_changes(after, library, new, schematic, adopt=False)
    if not changes.empty or changes.errors:
        raise Refusal("verification failed: the edited schematic does not match the edited graph")


def run_erc(
    schematic: Path, text: bytes | None = None, extra: Mapping[str, bytes] | None = None
) -> list[dict[str, Any]]:
    """kicad-cli's ERC violations for the schematic (or a copy with `text`, and with `extra`
    files, named relative to the schematic's folder, written beside it)."""
    exe = find_kicad_cli()
    if exe is None:
        raise KiCadCliError("kicad-cli not found")
    with tempfile.TemporaryDirectory(prefix="puffin-erc-") as tmp:
        import shutil

        folder = Path(tmp) / "sch"
        shutil.copytree(
            schematic.parent,
            folder,
            ignore=shutil.ignore_patterns("*-backups", "*.lck", "_autosave-*"),
        )
        target = folder / schematic.name
        if text is not None:
            target.write_bytes(text)
        for name, data in (extra or {}).items():
            (folder / name).write_bytes(data)
        report = Path(tmp) / "erc.json"
        subprocess.run(
            [
                str(exe),
                "sch",
                "erc",
                "--format",
                "json",
                "--severity-all",
                "-o",
                str(report),
                str(target),
            ],
            capture_output=True,
            timeout=120,
            check=False,
        )
        if not report.is_file():
            raise KiCadCliError("kicad-cli did not write an ERC report")
        data = json.loads(report.read_text(encoding="utf-8"))
    return [v for sheet in data.get("sheets", []) for v in sheet.get("violations", [])]


def _describe(violation: dict[str, Any]) -> str:
    items = "; ".join(i.get("description", "") for i in violation.get("items", []))
    return f"{violation.get('severity', '')} {violation.get('type', '')}: {items}".strip()


def erc_difference(
    path: Path, modified: bytes, new_refs: set[str], extra: Mapping[str, bytes] | None = None
) -> list[str]:
    """ERC violations present after the edit and not before (by type and description)."""
    try:
        before = {_describe(v) for v in run_erc(path)}
        after = [_describe(v) for v in run_erc(path, modified, extra)]
    except (KiCadCliError, subprocess.TimeoutExpired, ValueError) as exc:
        return [f"ERC could not run: {exc}"]
    return sorted({v for v in after if v not in before})


def _lib_pin_count(node_text: str) -> int:  # pragma: no cover - debugging aid
    node = parse(f"(kicad_sch\n\t(lib_symbols\n{node_text}\n\t)\n)").children("lib_symbols")[0]
    return sum(len(v) for v in _lib_pins(node).values())
