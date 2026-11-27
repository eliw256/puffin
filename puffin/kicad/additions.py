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
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any

from puffin.core import ProjectModel
from puffin.kicad.changes import build_changes
from puffin.kicad.export import KiCadCliError, export_netlist, find_kicad_cli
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
    ) -> None:
        """`fields_at`: where the visible fields stack (bottom line), above the body. Field
        angles are relative to the symbol in KiCad, so they carry the symbol's angle to read
        horizontally."""
        x, y = at
        block = (
            f"\t(symbol\n\t\t(lib_id {_q(lib_id)})\n\t\t(at {fmt(x)} {fmt(y)} {angle})\n"
            f"\t\t(unit 1)\n\t\t(exclude_from_sim no)\n\t\t(in_bom {'yes' if in_bom else 'no'})\n"
            f"\t\t(on_board yes)\n\t\t(dnp {'yes' if dnp else 'no'})\n"
            f"\t\t(uuid {_q(self.uid('symbol', ref))})\n"
        )
        shown = [p for p in props if p[2]]
        for name, value, visible in props:
            if visible:
                index = shown.index((name, value, visible))
                base = fields_at or (x + D("2.54"), y - D("1.27"))
                pos = (base[0], base[1] - D("2.54") * (len(shown) - 1 - index))
                block += self._prop(
                    name, value, pos, angle, hide=False, justify=None if fields_at else "left"
                )
            else:
                block += self._prop(name, value, at, hide=True)
        for number in dict.fromkeys(pin_numbers):
            block += (
                f"\t\t(pin {_q(number)}\n\t\t\t(uuid {_q(self.uid('pin', ref, number))})\n\t\t)\n"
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
        ref = f"#PWR{self.pwr_next:02d}"
        self.pwr_next += 1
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


def _pack(parts: list[_Part], region: tuple[Decimal, Decimal, Decimal, Decimal]) -> bool:
    """Shelf-pack the parts into the region (origin at its top left). False if they do not fit."""
    x0, y0, x1, y1 = region
    x, y, row = x0, y0 + D(5), D(0)
    for part in parts:
        bx0, by0, bx1, by1 = part.box
        w, h = bx1 - bx0, by1 - by0
        if x + w > x1 and x > x0:
            x, y, row = x0, y + row + GAP, D(0)
        if x + w > x1 or y + h > y1:
            return False
        part.at = (_snap(x - bx0), _snap(y - by0))
        x += w + GAP
        row = max(row, h)
    return True


def _box(part: _Part, label_of: Callable[[str | None], str | None]) -> None:
    ex0, ey0, ex1, ey1 = part.symbol.extent  # library coordinates, y up
    corners = [rotate((cx, -cy), part.angle) for cx in (ex0, ex1) for cy in (ey0, ey1)]
    xs = [c[0] for c in corners]
    ys = [c[1] for c in corners]
    for pin in part.pins:
        name = label_of(part.nets.get(pin.number))
        reach = STUB + (_label_length(name) if name else D("2.54"))
        dx, dy = _direction(pin.outward)
        xs += [pin.offset[0] + dx * reach]
        ys += [pin.offset[1] + dy * reach, pin.offset[1] - D("1.5"), pin.offset[1] + D("1.5")]
    part.box = (min(xs), min(ys) - D("7.62"), max(xs), max(ys) + D("5.08"))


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
) -> AdditionsPlan:
    """The verified schematic edit that adds the parts `after` has and `before` lacks."""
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
            text, sch, path.parent, schematic, before, after, library, note
        )
        plan.modified = modified.encode("utf-8")
        plan.area, plan.on_page = area, on_page
        plan.joined_pins = [j.endpoint for j in joins]
        plan.lint = lint(modified, text, pin_nets=_pin_nets(after, library),
                         ground_nets=_ground_nets(after, library))  # fmt: skip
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
                plan.erc_new = erc_difference(path, plan.modified, set(new_refs))
        plan.available = True
    except (Refusal, SchematicError, LibraryError, OSError) as exc:
        plan.reason = str(exc)
    return plan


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

    parts: list[_Part] = []
    for ref in new_refs:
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

    for item in parts:
        _box(item, lambda net: net)
    page = PAPER.get(_paper(text), PAPER["A4"])
    _, _, cx1, cy1 = _content_box(sch)
    edge = D("12.7")
    regions = [
        (cx1 + MARGIN, edge, page[0] - edge, page[1] - edge - TITLE_BLOCK[1]),  # right
        (edge + D("2.54"), cy1 + MARGIN, page[0] - edge, page[1] - edge - TITLE_BLOCK[1]),
        (edge + D("2.54"), cy1 + MARGIN, page[0] - edge - TITLE_BLOCK[0], page[1] - edge),
    ]
    on_page = any(_pack(parts, r) for r in regions)
    if not on_page:
        _pack(parts, (page[0] + MARGIN, edge, page[0] + D(400), D(10_000)))
    area_x0 = min(p.at[0] + p.box[0] for p in parts)
    area_y0 = min(p.at[1] + p.box[1] for p in parts)
    area_x1 = max(p.at[0] + p.box[2] for p in parts)
    area_y1 = max(p.at[1] + p.box[3] for p in parts)
    writer.text_note(note, (_snap(area_x0), _snap(area_y0) - D("2.54")))
    notes: list[str] = []
    if not on_page:
        notes.append("the incoming area is outside the page: it did not fit; move it in KiCad")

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
        ex0, ey0, ex1, ey1 = item.symbol.extent
        corners = [rotate((cx, -cy), item.angle) for cx in (ex0, ex1) for cy in (ey0, ey1)]
        top = min(c[1] for c in corners)
        middle = (min(c[0] for c in corners) + max(c[0] for c in corners)) / 2
        writer.instance(
            item.ref,
            item.symbol.lib_id,
            (x, y),
            item.angle,
            props,
            item.symbol.pin_numbers,
            dnp=component.dnp,
            fields_at=(
                _snap(x + middle, D("1.27")),
                y + min(top, item.box[1] + D("7.62")) - D("1.27"),
            ),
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


def _paper(text: str) -> str:
    match = re.search(r'\(paper "([^"]+)"', text)
    return match[1] if match else "A4"


# --- verification -----------------------------------------------------------------------


def _name(net: str) -> str:
    return net[1:] if net.startswith("/") else net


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


def run_erc(schematic: Path, text: bytes | None = None) -> list[dict[str, Any]]:
    """kicad-cli's ERC violations for the schematic (or a copy with `text`)."""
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


def erc_difference(path: Path, modified: bytes, new_refs: set[str]) -> list[str]:
    """ERC violations present after the edit and not before (by type and description)."""
    try:
        before = {_describe(v) for v in run_erc(path)}
        after = [_describe(v) for v in run_erc(path, modified)]
    except (KiCadCliError, subprocess.TimeoutExpired, ValueError) as exc:
        return [f"ERC could not run: {exc}"]
    return sorted({v for v in after if v not in before})


def _lib_pin_count(node_text: str) -> int:  # pragma: no cover - debugging aid
    node = parse(f"(kicad_sch\n\t(lib_symbols\n{node_text}\n\t)\n)").children("lib_symbols")[0]
    return sum(len(v) for v in _lib_pins(node).values())
