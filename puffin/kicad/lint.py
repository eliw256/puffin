"""Layout lint for items Puffin adds to a schematic (docs/M5_AUTHORING.md §d).

Geometric rules look at the drawn result: symbol bodies, text extents, wires and pin ends.
Convention rules check how parts are drawn. Only items that are new (their uuid is not in the
original file) are judged; existing items are only obstacles. Overlaps and off-grid items are
errors (they block write-back); the other findings are warnings. A label's text lying along a
wire of its own net (one it is attached to, or one carrying the same name) is not a
text-on-wire finding: that is how KiCad draws labels.

Text extents model KiCad's stroke font: a line of n characters at size s is (0.95 n + 0.45) s
wide and 1.45 s tall (brackets and descenders included), measured against kicad-cli's SVG
output (tests/test_lint.py).
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal

from puffin.kicad.schematic import Node, Point, num, parse, read_schematic, rotate

D = Decimal
GRID = D("1.27")
NEAR = D("25.4")  # decoupling within this distance of a pin on its net
SHRINK = D("0.1")  # touching edges do not count as overlapping
Box = tuple[Decimal, Decimal, Decimal, Decimal]

LINT_CODES = {
    "overlap-symbols": "error",
    "overlap-text": "error",
    "text-on-body": "error",
    "text-on-wire": "warning",
    "label-on-crossing": "warning",
    "wire-through-pin": "warning",
    "off-grid": "error",  # raised from warning at Eli's request, 2026-11-27
    "power-orientation": "warning",
    "pin-side": "warning",
    "decoupling-far": "warning",
}


@dataclass(frozen=True)
class Finding:
    code: str
    where: str
    message: str

    @property
    def severity(self) -> str:
        return LINT_CODES[self.code]

    def to_dict(self) -> dict[str, str]:
        return {
            "severity": self.severity,
            "code": self.code,
            "where": self.where,
            "message": self.message,
        }

    def __str__(self) -> str:
        return f"{self.severity}[{self.code}] {self.where}: {self.message}"


@dataclass
class Text:
    owner: str  # "label NAME", "R4 Reference", "text"
    text: str
    box: Box
    new: bool
    anchor: Point


@dataclass
class Body:
    ref: str
    box: Box
    new: bool
    power: bool


@dataclass
class Segment:
    a: Point
    b: Point
    new: bool
    uid: str


def text_extent(text: str, size: Decimal) -> tuple[Decimal, Decimal]:
    """(width, height) of one line of KiCad stroke-font text."""
    return (D("0.95") * len(text) + D("0.45")) * size, D("1.45") * size


def text_box(text: str, at: Point, angle: int, justify: Iterable[str], size: Decimal) -> Box:
    """KiCad keeps text readable: 180 draws like 0 and 270 like 90, with `justify` already
    saying which side of the anchor the text lies on."""
    w, h = text_extent(text, size)
    justify = set(justify)
    if "left" in justify:
        x0, x1 = D(0), w
    elif "right" in justify:
        x0, x1 = -w, D(0)
    else:
        x0, x1 = -w / 2, w / 2
    if "bottom" in justify:  # above the baseline anchor; descenders and brackets dip below
        y0, y1 = -D("0.1") * size, h - D("0.1") * size
    elif "top" in justify:
        y0, y1 = -h, D(0)
    else:
        y0, y1 = -h / 2, h / 2
    x, y = at
    if angle % 180 == 0:  # local x right, local up = screen up
        return x + x0, y - y1, x + x1, y - y0
    return x - y1, y - x1, x - y0, y - x0  # 90: local x = screen up, local up = screen left


def _overlap(a: Box, b: Box, shrink: Decimal = SHRINK) -> bool:
    return (
        a[0] + shrink < b[2] - shrink
        and b[0] + shrink < a[2] - shrink
        and a[1] + shrink < b[3] - shrink
        and b[1] + shrink < a[3] - shrink
    )


def _segment_hits_box(seg: Segment, box: Box, shrink: Decimal = SHRINK) -> bool:
    (x1, y1), (x2, y2) = seg.a, seg.b
    bx0, by0, bx1, by1 = box[0] + shrink, box[1] + shrink, box[2] - shrink, box[3] - shrink
    if x1 == x2:  # vertical
        return bx0 < x1 < bx1 and min(y1, y2) < by1 and max(y1, y2) > by0
    if y1 == y2:
        return by0 < y1 < by1 and min(x1, x2) < bx1 and max(x1, x2) > bx0
    return _overlap((min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2)), box, shrink)


def _on_grid(value: Decimal) -> bool:
    return (value / GRID) == (value / GRID).to_integral_value()


def _uuid(node: Node) -> str:
    found = node.child("uuid")
    return found.atoms()[0] if found is not None and found.atoms() else ""


def _effects(node: Node) -> tuple[Decimal, list[str], bool]:
    size, justify, hidden = D("1.27"), [], False
    effects = node.child("effects")
    if effects is not None:
        font = effects.child("font")
        size_node = font.child("size") if font is not None else None
        if size_node is not None:
            size = num(size_node.atoms()[0])
        just = effects.child("justify")
        justify = just.atoms() if just is not None else []
        hide = effects.child("hide")
        hidden = hide is not None and (not hide.atoms() or hide.atoms()[0] == "yes")
    hide_flag = node.child("hide")
    if hide_flag is not None and (not hide_flag.atoms() or hide_flag.atoms()[0] == "yes"):
        hidden = True
    return size, justify, hidden


def _lib_bodies(root: Node) -> dict[str, tuple[Box | None, dict[str, str]]]:
    """lib_id -> (body box in library coordinates, y up; pin number -> electrical type)."""
    found: dict[str, tuple[Box | None, dict[str, str]]] = {}
    lib = root.child("lib_symbols")
    for symbol in lib.children("symbol") if lib is not None else []:
        xs: list[Decimal] = []
        ys: list[Decimal] = []
        types: dict[str, str] = {}
        for unit in symbol.children("symbol"):
            for shape in unit.items:
                if not isinstance(shape, Node):
                    continue
                if shape.head == "pin":
                    number = shape.child("number")
                    if number is not None and number.atoms():
                        types[number.atoms()[0]] = shape.atoms()[0] if shape.atoms() else ""
                    continue
                if shape.head not in ("rectangle", "polyline", "circle", "arc"):
                    continue
                for key in ("start", "end", "mid"):
                    point = shape.child(key)
                    if point is not None:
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
        box = (min(xs), min(ys), max(xs), max(ys)) if xs else None
        found[symbol.atoms()[0]] = (box, types)
    return found


def _place(box: Box, at: Point, angle: int) -> Box:
    corners = [rotate((x, -y), angle) for x in (box[0], box[2]) for y in (box[1], box[3])]
    xs = [at[0] + c[0] for c in corners]
    ys = [at[1] + c[1] for c in corners]
    return min(xs), min(ys), max(xs), max(ys)


@dataclass
class Drawing:
    texts: list[Text]
    bodies: list[Body]
    wires: list[Segment]
    pins: list[tuple[str, str, Point, int, bool, str]]  # ref, number, end, outward, new, type
    power: list[tuple[str, str, int, bool]]  # ref, value, angle, new
    anchors: list[tuple[str, Point, bool]]  # what, point, new (wire ends, labels, symbols)


def read_drawing(text: str, original_uuids: set[str]) -> Drawing:
    root = parse(text)
    sch = read_schematic(text)
    libs = _lib_bodies(root)
    drawing = Drawing([], [], [], [], [], [])
    new_refs: set[str] = set()
    for inst in sch.instances.values():
        new = _uuid(inst.node) not in original_uuids
        if new:
            new_refs.add(inst.ref)
        body, types = libs.get(inst.lib_id, (None, {}))
        power = inst.lib_id.startswith("power:")
        if body is not None:
            drawing.bodies.append(Body(inst.ref, _place(body, inst.at, inst.angle), new, power))
        drawing.anchors.append((f"{inst.ref} origin", inst.at, new))
        value = ""
        for prop in inst.node.children("property"):
            atoms = prop.atoms()
            if len(atoms) < 2:
                continue
            name, content = atoms[0], atoms[1]
            if name == "Value":
                value = content
            size, justify, hidden = _effects(prop)
            if hidden or not content or content == "~":
                continue
            at_node = prop.child("at")
            if at_node is None:
                continue
            values = at_node.atoms()
            point = (num(values[0]), num(values[1]))
            angle = ((int(D(values[2])) if len(values) > 2 else 0) + inst.angle) % 360
            if angle in (180, 270):  # KiCad swaps left/right to keep the text readable
                justify = [{"left": "right", "right": "left"}.get(j, j) for j in justify]
            drawing.texts.append(
                Text(
                    f"{inst.ref} {name}",
                    content,
                    text_box(content, point, angle, justify, size),
                    new,
                    point,
                )
            )
        if power:
            drawing.power.append((inst.ref, value, inst.angle, new))
        if inst.mirror is None:
            for end in sch.pin_ends(inst.ref):
                drawing.pins.append(
                    (inst.ref, end.number, end.point, end.outward, new, types.get(end.number, ""))
                )
    for wire in sch.wires:
        new = _uuid(wire.node) not in original_uuids
        drawing.wires.append(Segment(wire.a, wire.b, new, _uuid(wire.node)))
        drawing.anchors += [("wire end", wire.a, new), ("wire end", wire.b, new)]
    for label in sch.labels:
        new = _uuid(label.node) not in original_uuids
        size, justify, _ = _effects(label.node)
        drawing.texts.append(
            Text(
                f"label {label.name}",
                label.name,
                text_box(label.name, label.at, label.angle, justify, size),
                new,
                label.at,
            )
        )
        drawing.anchors.append((f"label {label.name}", label.at, new))
    for item in root.children("text"):
        atoms = item.atoms()
        at_node = item.child("at")
        if not atoms or at_node is None:
            continue
        values = at_node.atoms()
        point = (num(values[0]), num(values[1]))
        size, justify, _ = _effects(item)
        angle = int(D(values[2])) if len(values) > 2 else 0
        drawing.texts.append(
            Text(
                "text",
                atoms[0],
                text_box(atoms[0], point, angle, justify, size),
                _uuid(item) not in original_uuids,
                point,
            )
        )
    return drawing


def _wire_names(
    text: str, wires: list[Segment], original_uuids: set[str]
) -> tuple[dict[str, set[str]], list[tuple[str, Point, int]]]:
    """Wire uid -> the net names on its connected group of wires (labels and power symbols
    anchored on any wire of the group, at an end or along it), and the new labels anchored on
    more than one group: (name, point, how many groups)."""
    sch = read_schematic(text)
    parent: dict[Point, Point] = {}

    def find(p: Point) -> Point:
        parent.setdefault(p, p)
        while parent[p] != p:
            parent[p] = parent[parent[p]]
            p = parent[p]
        return p

    for wire in wires:
        parent[find(wire.a)] = find(wire.b)
    ends = [w.a for w in wires] + [w.b for w in wires]
    for wire in wires:  # T joins: an end lying along another wire
        for p in ends:
            if _strictly_inside(wire, p):
                parent[find(p)] = find(wire.a)
    marks = [(lb.name, lb.at) for lb in sch.labels]
    crossings: list[tuple[str, Point, int]] = []
    for lb in sch.labels:
        if _uuid(lb.node) in original_uuids:
            continue
        groups = {find(w.a) for w in wires if lb.at in (w.a, w.b) or _strictly_inside(w, lb.at)}
        if len(groups) > 1:
            crossings.append((lb.name, lb.at, len(groups)))
    ambiguous = {at for _, at, _ in crossings}
    marks = [(name, at) for name, at in marks if at not in ambiguous]  # names neither group
    for inst in sch.instances.values():
        if inst.lib_id.startswith("power:"):
            value = next((p.atoms()[1] for p in inst.node.children("property")
                          if p.atoms()[:1] == ["Value"] and len(p.atoms()) > 1), None)  # fmt: skip
            if value:
                marks.append((value, inst.at))
    names: dict[Point, set[str]] = {}
    for name, at in marks:
        for wire in wires:
            if at in (wire.a, wire.b) or _strictly_inside(wire, at):
                names.setdefault(find(wire.a), set()).add(name)
    return {w.uid: names.get(find(w.a), set()) for w in wires}, crossings


def uuids(text: str) -> set[str]:
    return set(re.findall(r'\(uuid "([^"]+)"\)', text))


def lint(
    text: str,
    original: str,
    *,
    pin_nets: Mapping[tuple[str, str], str | None] | None = None,
    ground_nets: Iterable[str] = ("GND",),
    rail_nets: Iterable[str] | None = None,
) -> list[Finding]:
    """Findings for the items in `text` that `original` does not have."""
    drawing = read_drawing(text, uuids(original))
    found: list[Finding] = []
    named, crossings = _wire_names(text, drawing.wires, uuids(original))
    found += [Finding("label-on-crossing", f"label {name}",
                      f"label {name} at ({at[0]}, {at[1]}) touches wires of {groups} unconnected "
                      "groups; KiCad attaches it to one of them")
              for name, at, groups in crossings]  # fmt: skip
    bodies = drawing.bodies
    for i, body in enumerate(bodies):
        for other in bodies[i + 1 :]:
            if (body.new or other.new) and _overlap(body.box, other.box):
                found.append(
                    Finding("overlap-symbols", body.ref, f"{body.ref} overlaps {other.ref}")
                )
    texts = drawing.texts
    for i, txt in enumerate(texts):
        for later in texts[i + 1 :]:
            if (txt.new or later.new) and _overlap(txt.box, later.box):
                found.append(
                    Finding(
                        "overlap-text",
                        txt.owner,
                        f"'{txt.text}' ({txt.owner}) overlaps '{later.text}' ({later.owner})",
                    )
                )
        if not txt.new:
            continue
        for solid in bodies:
            if _overlap(txt.box, solid.box):
                found.append(
                    Finding(
                        "text-on-body",
                        txt.owner,
                        f"'{txt.text}' ({txt.owner}) is drawn over {solid.ref}",
                    )
                )
        own = txt.owner[len("label ") :] if txt.owner.startswith("label ") else None
        for wire in drawing.wires:
            if own is not None and own in named.get(wire.uid, set()):
                continue  # a label's text along its own net's wire is how KiCad draws labels
            if _segment_hits_box(wire, txt.box):
                where = f"({wire.a[0]},{wire.a[1]})-({wire.b[0]},{wire.b[1]})"
                found.append(
                    Finding(
                        "text-on-wire",
                        txt.owner,
                        f"'{txt.text}' ({txt.owner}) touches a wire {where}",
                    )
                )
    ends = [(f"{ref}.{number}", point, new) for ref, number, point, _, new, _ in drawing.pins]
    for wire in drawing.wires:
        for name, point, new in ends:
            if (wire.new or new) and _strictly_inside(wire, point):
                found.append(
                    Finding(
                        "wire-through-pin", name, f"a wire passes through the pin end of {name}"
                    )
                )
    for what, point, new in drawing.anchors:
        if new and not (_on_grid(point[0]) and _on_grid(point[1])):
            found.append(
                Finding(
                    "off-grid", what, f"{what} at ({point[0]}, {point[1]}) is off the 1.27 mm grid"
                )
            )
    for ref, number, _point, outward, new, kind in drawing.pins:
        if new and kind == "input" and outward != 180:
            found.append(
                Finding(
                    "pin-side",
                    f"{ref}.{number}",
                    f"input pin {ref}.{number} points away from the left",
                )
            )
        if new and kind == "output" and outward != 0:
            found.append(
                Finding(
                    "pin-side",
                    f"{ref}.{number}",
                    f"output pin {ref}.{number} points away from the right",
                )
            )
    for ref, value, angle, new in drawing.power:
        if new and angle != 0 and value != "PWR_FLAG":
            way = "down" if "GND" in value.upper() else "up"
            found.append(
                Finding(
                    "power-orientation", ref, f"power symbol {ref} ({value}) does not point {way}"
                )
            )
    if pin_nets is not None:
        rails = set(rail_nets) if rail_nets is not None else None
        found += _decoupling(drawing, pin_nets, set(ground_nets), rails)
    unique = {(f.code, f.where, f.message): f for f in found}
    return sorted(unique.values(), key=lambda f: (LINT_CODES[f.code] != "error", f.code, f.where))


def _strictly_inside(seg: Segment, point: Point) -> bool:
    (x1, y1), (x2, y2), (x, y) = seg.a, seg.b, point
    if point in (seg.a, seg.b):
        return False
    if (x2 - x1) * (y - y1) - (y2 - y1) * (x - x1) != 0:
        return False
    return min(x1, x2) <= x <= max(x1, x2) and min(y1, y2) <= y <= max(y1, y2)


def _decoupling(
    drawing: Drawing,
    pin_nets: Mapping[tuple[str, str], str | None],
    ground: set[str],
    rails: set[str] | None,
) -> list[Finding]:
    """A new capacitor between a supply rail and ground (decoupling) sits near another part's
    pin on that rail. With `rails` None, any non-ground net counts as a supply."""
    found: list[Finding] = []
    by_ref: dict[str, list[tuple[str, Point]]] = {}
    for ref, number, point, _, _, _ in drawing.pins:
        by_ref.setdefault(ref, []).append((number, point))
    for body in drawing.bodies:
        if not body.new or not body.ref.startswith("C"):
            continue
        nets = {pin_nets.get((body.ref, n)) for n, _ in by_ref.get(body.ref, [])}
        supply = [n for n in nets if n and n not in ground]
        if len(nets) != 2 or len(supply) != 1 or not (nets - {supply[0]}) <= ground:
            continue
        net = supply[0]
        if rails is not None and net not in rails:
            continue  # a signal-line capacitor, not decoupling
        centre = ((body.box[0] + body.box[2]) / 2, (body.box[1] + body.box[3]) / 2)
        others = [
            p
            for ref, pins in by_ref.items()
            if ref != body.ref and not ref.startswith("#")
            for n, p in pins
            if pin_nets.get((ref, n)) == net
        ]
        if not others:
            continue
        nearest = min(abs(p[0] - centre[0]) + abs(p[1] - centre[1]) for p in others)
        if nearest > NEAR:
            found.append(
                Finding(
                    "decoupling-far",
                    body.ref,
                    f"{body.ref} decouples {net} but sits {nearest:.1f} mm from the "
                    f"nearest pin on {net}",
                )
            )
    return found
