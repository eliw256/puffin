"""Hidden `Puffin_Part` fields on adopted symbols: the one sanctioned edit to existing,
hand-placed schematic items (DECISIONS, M5 review resolutions).

The edit inserts one hidden `(property ...)` per symbol, placed at the symbol's origin, after
the symbol's last property. Nothing visible changes. The result is verified with kicad-cli:
connectivity must be identical and every adopted symbol must carry the field.
"""

from __future__ import annotations

import difflib
from collections.abc import Callable
from pathlib import Path

from puffin.core import ProjectModel
from puffin.kicad.changes import Adoption, build_changes
from puffin.kicad.export import KiCadCliError, export_netlist
from puffin.kicad.netlist import Netlist
from puffin.kicad.schematic import SchematicError, fmt, read_schematic
from puffin.kicad.writeback import Refusal, WritebackPlan, _connectivity, _export_copy, lock_file
from puffin.library import PartLibrary

Exporter = Callable[[Path], str]
FIELD = "Puffin_Part"


def _quote(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def add_hidden_fields(text: str, values: dict[str, str]) -> tuple[str, list[str]]:
    """Insert (or fill an empty) hidden Puffin_Part on each symbol in `values` (ref -> part).

    Refuses symbols that are not on the root sheet, or that already carry a different
    non-empty Puffin_Part.
    """
    sch = read_schematic(text)
    if sch.has_sheets:
        raise Refusal("the schematic has sub-sheets; adoption writes root-sheet symbols only")
    edits: list[tuple[int, int, str]] = []
    notes: list[str] = []
    for ref, part in sorted(values.items()):
        inst = sch.instances.get(ref)
        if inst is None:
            raise Refusal(f"{ref} is not a symbol on the root sheet of this schematic")
        properties = inst.node.children("property")
        if not properties:
            raise Refusal(f"{ref} has no properties to place the field after")
        existing = next((p for p in properties if p.atoms()[:1] == [FIELD]), None)
        if existing is not None:
            value_atom = existing.items[2]
            current = getattr(value_atom, "text", "")
            if current.strip() and current.strip() != part:
                raise Refusal(f"{ref} already has {FIELD} '{current}'; fix it in KiCad")
            edits.append((value_atom.start, value_atom.end, _quote(part)))
            notes.append(f"{ref}: {FIELD} {part} (empty field filled)")
            continue
        last = properties[-1]
        line_start = text.rfind("\n", 0, last.start) + 1
        indent = text[line_start : last.start]
        x, y = fmt(inst.at[0]), fmt(inst.at[1])
        block = (
            f"\n{indent}(property {_quote(FIELD)} {_quote(part)}\n"
            f"{indent}\t(at {x} {y} 0)\n"
            f"{indent}\t(effects\n{indent}\t\t(font\n{indent}\t\t\t(size 1.27 1.27)\n"
            f"{indent}\t\t)\n{indent}\t\t(hide yes)\n{indent}\t)\n{indent})"
        )
        edits.append((last.end, last.end, block))
        notes.append(f"{ref}: hidden {FIELD} {part}")
    for start, end, replacement in sorted(edits, key=lambda e: e[0], reverse=True):
        text = text[:start] + replacement + text[end:]
    return text, notes


def verify_fields(
    path: Path,
    modified: bytes,
    values: dict[str, str],
    export: Exporter,
    after: tuple[ProjectModel, PartLibrary, str] | None = None,
) -> None:
    """Refusal unless kicad-cli sees the same connectivity and every field written, and (with
    `after`: the imported graph, its library and the schematic name) the result is in sync."""
    try:
        old = _export_copy(path, None, export)
        new = _export_copy(path, modified, export)
    except KiCadCliError as exc:
        raise Refusal(f"kicad-cli is needed to verify the field write: {exc}") from exc
    if _connectivity(old) != _connectivity(new):
        raise Refusal("verification failed: connectivity changed; nothing was written")
    _check_fields(new, values)
    if after is not None:
        model, library, schematic = after
        changes = build_changes(model, library, new, schematic, adopt=False)
        if not changes.empty or changes.errors:
            raise Refusal("verification failed: the marked schematic does not match the graph")


def _check_fields(netlist: Netlist, values: dict[str, str]) -> None:
    for ref, part in values.items():
        comp = netlist.components.get(ref)
        if comp is None or comp.puffin(FIELD) != part:
            raise Refusal(f"verification failed: kicad-cli does not show {FIELD} on {ref}")


def plan_fields(
    project_dir: Path,
    schematic: str,
    adopted: list[Adoption],
    *,
    verify_with: Exporter | None = export_netlist,
    after: tuple[ProjectModel, PartLibrary] | None = None,
) -> WritebackPlan:
    """The verified schematic edit that marks `adopted` symbols as managed. `after` is the
    graph once the import is applied, checked to be in sync with the marked schematic."""
    plan = WritebackPlan(schematic, [], False)
    values = {a.ref: a.part for a in adopted}
    path = project_dir / schematic
    try:
        if not path.resolve().is_relative_to(project_dir.resolve()):
            raise Refusal(f"{schematic} is outside the project")
        if lock_file(path).exists():
            raise Refusal(
                f"{path.name} is open in KiCad ({lock_file(path).name} exists); close it first, "
                "or KiCad will overwrite the change on its next save"
            )
        plan.original = path.read_bytes()
        text, plan.edits = add_hidden_fields(plan.original.decode("utf-8"), values)
        plan.modified = text.encode("utf-8")
        plan.diff = "".join(
            difflib.unified_diff(
                plan.original.decode("utf-8").splitlines(keepends=True),
                text.splitlines(keepends=True),
                schematic,
                schematic,
            )
        )
        if verify_with is not None:
            verify_fields(
                path,
                plan.modified,
                values,
                verify_with,
                (after[0], after[1], schematic) if after is not None else None,
            )
            plan.verified = True
        plan.available = True
    except (Refusal, SchematicError, OSError) as exc:
        plan.reason = str(exc)
    return plan
