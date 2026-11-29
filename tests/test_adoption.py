"""M5 step 2: adopting unmanaged passives on import, with hidden Puffin_Part fields."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from puffin.cli.main import main
from puffin.core import Project
from puffin.kicad import read_netlist
from puffin.kicad.changes import Adoption, build_changes
from puffin.kicad.export import find_kicad_cli
from puffin.kicad.fields import add_hidden_fields, plan_fields
from puffin.kicad.writeback import Refusal
from puffin.mcp.service import PuffinService
from tests.conftest import PROJECT

SCH = "hw/robot/robot.kicad_sch"
NET = PROJECT.parent / "hw" / "robot" / "robot.net"
needs_kicad = pytest.mark.skipif(find_kicad_cli() is None, reason="kicad-cli not installed")
ADOPTED = {"C1", "C2", "C3", "C4", "R1", "R2", "R3"}
R2 = Adoption("R2", "Device:R", "generic/resistor", "main", "10k", None)


def changes(project: Project, adopt: bool | None, text: str | None = None):  # type: ignore[no-untyped-def]
    netlist = read_netlist(text if text is not None else NET.read_text(encoding="utf-8"))
    return build_changes(project.model, project.library, netlist, SCH, adopt=adopt)


# --- netlist ---------------------------------------------------------------------------------
def test_netlist_reads_value_footprint_and_dnp() -> None:
    text = NET.read_text(encoding="utf-8")
    netlist = read_netlist(text)
    assert (netlist.components["R1"].value, netlist.components["R1"].footprint) == ("10k", None)
    assert netlist.components["U1"].footprint == "RF_Module:ESP32-S3-WROOM-1"
    assert netlist.components["U3"].value == "~"
    marked = text.replace(
        '(comp (ref "R1")\n      (value "10k")',
        '(comp (ref "R1")\n      (value "10k")\n      (footprint "R_0402")\n'
        '      (property (name "dnp"))',
    )
    r1 = read_netlist(marked).components["R1"]
    assert (r1.footprint, r1.dnp) == ("R_0402", True)


# --- change set --------------------------------------------------------------------------------
def test_without_adoption_passives_are_counted_as_adoptable(project: Project) -> None:
    result = changes(project, adopt=None)  # the fixture has no settings: adoption is off
    assert result.empty and not result.adopted
    assert result.adoptable == {"Device:C": 4, "Device:R": 3}
    assert result.unmanaged == {"Device:C": 4, "Device:R": 3, "Switch:SW_Push": 1}


def test_adoption_adds_passives_with_values_and_boards(project: Project) -> None:
    result = changes(project, adopt=True)
    assert {a.ref for a in result.adopted} == ADOPTED
    assert result.unmanaged == {"Switch:SW_Push": 1}
    by_ref = {a.ref: a for a in result.adopted}
    assert by_ref["R2"] == R2
    assert by_ref["C4"].board == "motor"  # on U2's EN net: a signal net decides
    assert by_ref["R3"].board == "motor"
    # C1 and C3 sit only on +3V3/GND, shared by both MCUs: first board, with a warning
    guesses = {w.where for w in result.warnings if w.code == "import-adopt-board"}
    assert guesses == {"C1", "C3"}
    applied = project.batch(result.ops, dry_run=True, from_kicad=True)
    assert applied.ok, applied.errors
    nets = {op.args["name"]: op.args["endpoints"] for op in result.ops if op.op == "set_net"}
    assert nets["BOOT_MAIN"] == ["U1.GPIO0", "R1.2"]
    assert "AUTO(C2.1,R2.2,U1.EN)" in nets


def test_settings_turn_adoption_on(example_path: Path) -> None:
    example_path.write_text(example_path.read_text() + "\nsettings:\n  adopt_passives: true\n")
    project = Project.load(example_path)
    assert {a.ref for a in changes(project, adopt=None).adopted} == ADOPTED
    assert not changes(project, adopt=False).adopted


def test_kicad_fields_fill_parameters(project: Project) -> None:
    text = NET.read_text(encoding="utf-8").replace(
        '(comp (ref "C1")\n      (value "100 nF")\n      (description "Unpolarized capacitor")\n'
        "      (fields\n",
        '(comp (ref "C1")\n      (value "100 nF")\n      (description "Unpolarized capacitor")\n'
        '      (fields\n        (field (name "Voltage") "16V")\n',
    )
    assert '(field (name "Voltage") "16V")' in text
    op = next(op for op in changes(project, True, text).ops if op.args.get("ref") == "C1")
    assert op.args["params"] == {"voltage": "16V"}
    assert op.args["value"] == "100 nF"


def test_reimport_after_adoption_keeps_graph_only_parameters(project: Project) -> None:
    result = changes(project, adopt=True)
    assert project.batch(result.ops, from_kicad=True).ok
    params = {"voltage": "16V"}
    c1 = project.model.components["C1"]
    project.batch(
        [{"op": "set_component", "ref": "C1", "part": c1.part, "board": c1.board,
          "value": c1.value, "params": params}]
    )  # fmt: skip
    again = changes(project, adopt=False)
    assert again.empty, [op.to_dict() for op in again.ops]
    assert project.model.components["C1"].params == params


# --- the field edit ----------------------------------------------------------------------------
def test_hidden_fields_are_pure_insertions() -> None:
    original = (PROJECT.parent / SCH).read_text(encoding="utf-8")
    text, notes = add_hidden_fields(original, {"R2": "generic/resistor", "C1": "generic/capacitor"})
    assert notes == [
        "C1: hidden Puffin_Part generic/capacitor",
        "R2: hidden Puffin_Part generic/resistor",
    ]
    assert len(text) > len(original)
    removed = [line for line in _diff(original, text) if line.startswith("-")]
    assert removed == []
    added = [line[1:].strip() for line in _diff(original, text) if line.startswith("+")]
    assert added.count("(hide yes)") == 2
    assert '(property "Puffin_Part" "generic/resistor"' in added
    assert "(at 38.1 59.69 0)" in added  # R2's own origin
    # deterministic
    assert (
        add_hidden_fields(original, {"R2": "generic/resistor", "C1": "generic/capacitor"})[0]
        == text
    )


def test_existing_field_rules() -> None:
    original = (PROJECT.parent / SCH).read_text(encoding="utf-8")
    once, _ = add_hidden_fields(original, {"R2": "generic/resistor"})
    with pytest.raises(Refusal, match="already has Puffin_Part 'generic/resistor'"):
        add_hidden_fields(once, {"R2": "generic/capacitor"})
    empty = once.replace('"Puffin_Part" "generic/resistor"', '"Puffin_Part" ""')
    filled, notes = add_hidden_fields(empty, {"R2": "generic/resistor"})
    assert filled == once and notes == ["R2: Puffin_Part generic/resistor (empty field filled)"]
    with pytest.raises(Refusal, match="not a symbol on the root sheet"):
        add_hidden_fields(original, {"R99": "generic/resistor"})


def _diff(a: str, b: str) -> list[str]:
    import difflib

    return [
        line
        for line in difflib.unified_diff(a.splitlines(), b.splitlines(), lineterm="")
        if line[:1] in "+-" and not line.startswith(("+++", "---"))
    ]


def test_plan_refuses_while_kicad_has_the_schematic_open(example_path: Path) -> None:
    root = example_path.parent
    (root / "hw" / "robot" / "~robot.kicad_sch.lck").write_text("")
    plan = plan_fields(root, SCH, [R2], verify_with=None)
    assert not plan.available and "open in KiCad" in plan.reason


def test_plan_refuses_when_kicad_shows_different_connectivity(example_path: Path) -> None:
    root = example_path.parent
    honest = NET.read_text(encoding="utf-8")
    calls: list[int] = []

    def tampered(_: Path) -> str:
        calls.append(1)
        return (
            honest
            if len(calls) == 1
            else honest.replace('(node (ref "R2") (pin "1")', '(node (ref "R9") (pin "1")', 1)
        )

    plan = plan_fields(root, SCH, [R2], verify_with=tampered)
    assert not plan.available and "connectivity changed" in plan.reason


@needs_kicad
def test_adoption_end_to_end_through_the_service(example_path: Path) -> None:
    root = example_path.parent
    schematic = root / SCH
    original = schematic.read_bytes()
    before = original.count(b'"Puffin_Part"')
    service = PuffinService(example_path)
    proposal = service.propose_import_kicad(adopt=True)
    assert proposal["ok"], proposal["introduced_errors"]
    assert [len(f["edits"]) for f in proposal["fields"]] == [7]
    assert proposal["fields"][0]["verified"] is True
    service.apply_edit(proposal["proposal_id"])
    assert schematic.read_bytes().count(b'"Puffin_Part"') == before + 7
    assert set(Project.load(example_path).model.components) >= ADOPTED
    codes = {i["code"] for i in service.check()["issues"]}
    assert "writeback-unconfirmed" in codes and "kicad-drift" not in codes
    again = service.propose_import_kicad(adopt=False)
    assert again["in_sync"], again["schematics"]
    service.writeback_restore()
    assert schematic.read_bytes() == original
    assert "C1" not in Project.load(example_path).model.components


@needs_kicad
def test_cli_adopt_passives(example_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = str(example_path)
    assert main(["import", "kicad", path, "--adopt-passives", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "0. adopted passives" in out and "R2 Device:R -> generic/resistor on main" in out
    assert main(["import", "kicad", path, "--dry-run"]) == 0
    assert "adoptable passives: Device:C x4, Device:R x3" in capsys.readouterr().out
    assert main(["import", "kicad", path, "--adopt-passives", "--netlist", str(NET), "--yes"]) == 2
    capsys.readouterr()
    assert main(["import", "kicad", path, "--adopt-passives", "--yes", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["applied"] and len(payload["fields"][0]["edits"]) == 7
