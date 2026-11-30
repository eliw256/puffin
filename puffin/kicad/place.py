"""`place` ops: move items Puffin added, while the write-back is still pending
(docs/M5_AUTHORING.md §d, "AI layout").

Only items created since the last confirm may move: their uuids are in the schematic but not in
the checkpoint's saved copy. A part moves with its own wiring (the wires, labels, power symbols,
junctions and no-connects reachable from its pins through new wires). A whole template instance
moves as one block. Anything that would drag an existing item, or pull a part away from a part it
is wired to, is refused. Every move is linted and verified by kicad-cli: the netlist must not
change.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from puffin.core import ProjectModel
from puffin.kicad import checkpoint
from puffin.kicad.export import KiCadCliError, export_netlist
from puffin.kicad.lint import lint, uuids
from puffin.kicad.netlist import Netlist
from puffin.kicad.schematic import Node, Point, Schematic, SchematicError, fmt, read_schematic
from puffin.kicad.writeback import Refusal, WritebackPlan, _export_copy, lock_file

D = Decimal
GRID = D("1.27")
Exporter = Callable[[Path], str]


@dataclass(frozen=True)
class Move:
    """Move one part (`ref`) or a whole template instance (`instance`) by (dx, dy) mm."""

    dx: Decimal
    dy: Decimal
    ref: str | None = None
    instance: str | None = None

    @property
    def target(self) -> str:
        return self.ref or f"instance {self.instance}"


def _uid(node: Node) -> str:
    found = node.child("uuid")
    return found.atoms()[0] if found is not None and found.atoms() else ""


def _points_of(sch: Schematic, ref: str) -> set[Point]:
    try:
        return {p.point for p in sch.pin_ends(ref)}
    except (SchematicError, KeyError) as exc:
        raise Refusal(f"{ref}: {exc}") from exc


def _group(sch: Schematic, refs: set[str], new: set[str]) -> tuple[set[str], set[Point]]:
    """uuids of the new items wired to `refs`' pins, and every point that group touches."""
    points: set[Point] = set()
    for ref in refs:
        points |= _points_of(sch, ref)
    wires = [w for w in sch.wires if _uid(w.node) in new]
    moving: set[str] = set()
    grew = True
    while grew:
        grew = False
        for wire in wires:
            uid = _uid(wire.node)
            if uid in moving:
                continue
            if wire.a in points or wire.b in points or any(wire.passes_through(p) for p in points):
                moving.add(uid)
                points |= {wire.a, wire.b}
                grew = True
    moving_wires = [w for w in wires if _uid(w.node) in moving]

    def on_group(point: Point) -> bool:
        return point in points or any(w.passes_through(point) for w in moving_wires)

    # labels and markers anywhere on the group, at a wire end or along a wire
    for label in sch.labels:
        if _uid(label.node) in new and on_group(label.at):
            moving.add(_uid(label.node))
    for marker in sch.markers:
        if _uid(marker.node) in new and on_group(marker.at):
            moving.add(_uid(marker.node))
    return moving, points


def plan_place(
    project_dir: Path,
    schematic: str,
    moves: Iterable[Move],
    model: ProjectModel,
    *,
    verify_with: Exporter | None = export_netlist,
) -> WritebackPlan:
    """The verified schematic edit that applies `moves`, or a plan with the reason it can't."""
    plan = WritebackPlan(schematic, [], False)
    path = project_dir / schematic
    try:
        if lock_file(path).exists():
            raise Refusal(f"{path.name} is open in KiCad; close it first")
        saved = checkpoint.read(project_dir)
        name = saved.files.get(schematic) if saved else None
        if name is None:
            raise Refusal(
                f"place moves only items added since the last confirm, and {schematic} has no "
                "pending write-back"
            )
        before = (project_dir / checkpoint.BACKUP_DIR / name).read_text(encoding="utf-8")
        plan.original = path.read_bytes()
        text = plan.original.decode("utf-8")
        sch = read_schematic(text)
        new = uuids(text) - uuids(before)
        edits: list[tuple[int, int, str]] = []
        claimed: set[str] = set()
        for move in moves:
            if move.dx % GRID or move.dy % GRID:
                raise Refusal(f"{move.target}: move by multiples of 1.27 mm (got {move.dx}, "
                              f"{move.dy})")  # fmt: skip
            if move.instance is not None:
                spec = model.instances.get(move.instance)
                if spec is None:
                    raise Refusal(f"no template instance '{move.instance}'")
                refs = set(spec.components.values())
            else:
                refs = {move.ref or ""}
            for ref in refs:
                inst = sch.instances.get(ref)
                if inst is None:
                    raise Refusal(f"{ref} is not on {schematic}")
                if _uid(inst.node) not in new:
                    raise Refusal(f"{ref} existed before the pending write-back; place moves only "
                                  "items Puffin added since the last confirm")  # fmt: skip
            moving, points = _group(sch, refs, new)
            # power symbols sitting on the group's points move with it
            for ref, inst in sch.instances.items():
                if ref.startswith("#PWR") and _uid(inst.node) in new and inst.at in points:
                    moving.add(_uid(inst.node))
            # the group must not reach any other part's pin
            for other in sch.instances:
                if other in refs or other.startswith("#"):
                    continue
                if _points_of(sch, other) & points:
                    raise Refusal(
                        f"{move.target} is wired to {other}; move "
                        + ("the whole instance" if move.ref else f"{other} too")
                    )
            for ref in refs:
                moving.add(_uid(sch.instances[ref].node))
            if moving & claimed:
                raise Refusal(f"{move.target} overlaps another move in this proposal")
            claimed |= moving
            for node in _nodes(sch, moving):
                start = text.rfind("\n", 0, node.start) + 1
                edits.append((start, node.end, _shift(text[start : node.end], move.dx, move.dy)))
            plan.edits.append(f"{move.target} moved by ({fmt(move.dx)}, {fmt(move.dy)}) mm "
                              f"with its wiring ({len(moving)} items)")  # fmt: skip
        modified = text
        for start, end, block in sorted(edits, reverse=True):
            modified = modified[:start] + block + modified[end:]
        plan.modified = modified.encode("utf-8")
        errors = [f for f in lint(modified, before) if f.severity == "error"]
        if errors:
            raise Refusal(f"layout lint found {len(errors)} error(s), first: {errors[0]}")
        if verify_with is not None:
            _verify_same_netlist(path, plan.modified, verify_with)
            plan.verified = True
        plan.available = True
    except (Refusal, SchematicError, OSError) as exc:
        plan.reason = str(exc)
    return plan


def _nodes(sch: Schematic, wanted: set[str]) -> list[Node]:
    found: list[Node] = []
    for inst in sch.instances.values():
        if _uid(inst.node) in wanted:
            found.append(inst.node)
    nodes = [w.node for w in sch.wires] + [lb.node for lb in sch.labels]
    nodes += [m.node for m in sch.markers]
    found += [node for node in nodes if _uid(node) in wanted]
    return found


def _shift(block: str, dx: Decimal, dy: Decimal) -> str:
    def at(m: re.Match[str]) -> str:
        return f"(at {fmt(D(m[1]) + dx)} {fmt(D(m[2]) + dy)}{m[3]}"

    def xy(m: re.Match[str]) -> str:
        return f"(xy {fmt(D(m[1]) + dx)} {fmt(D(m[2]) + dy)})"

    block = re.sub(r"\(at (-?[\d.]+) (-?[\d.]+)((?: -?\d+)?\))", at, block)
    return re.sub(r"\(xy (-?[\d.]+) (-?[\d.]+)\)", xy, block)


def _nets(netlist: Netlist) -> dict[tuple[str, str], str | None]:
    found: dict[tuple[str, str], str | None] = {}
    for net in netlist.nets:
        for node in net.nodes:
            found[(node.ref, node.pin)] = None if net.kind == "unconnected" else net.name
    return found


def _verify_same_netlist(path: Path, modified: bytes, export: Exporter) -> None:
    try:
        before = _nets(_export_copy(path, None, export))
        after = _nets(_export_copy(path, modified, export))
    except KiCadCliError as exc:
        raise Refusal(f"kicad-cli is needed to verify the move: {exc}") from exc
    changed = sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))
    if changed:
        ref, pin = changed[0]
        raise Refusal(f"verification failed: {ref} pad {pin} would change net "
                      f"({before.get(changed[0])} -> {after.get(changed[0])}); nothing was "
                      "changed")  # fmt: skip
