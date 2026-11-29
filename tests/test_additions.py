"""M5 step 4: the additions writer, symbol libraries and rendered previews."""

from __future__ import annotations

import difflib
from collections.abc import Callable
from pathlib import Path

import pytest

from puffin.cli.main import main
from puffin.core import Project
from puffin.kicad.additions import plan_additions
from puffin.kicad.export import find_kicad_cli
from puffin.kicad.library import LibraryError, load_symbol
from puffin.kicad.render import crop, to_png
from puffin.kicad.schematic import read_schematic
from puffin.mcp.service import PuffinService
from puffin.templates.instantiate import instantiate
from puffin.templates.loader import TemplateLibrary
from tests.conftest import PROJECT

SCH = "hw/robot/robot.kicad_sch"
USB = "puffin/usb-c-sink-usb2"
BIND = {"DP": "U1.GPIO20", "DM": "U1.GPIO19", "VBUS": "VBUS", "GND": "GND", "VDD": "+3V3"}
needs_kicad = pytest.mark.skipif(find_kicad_cli() is None, reason="kicad-cli not installed")
NOTE = "Added by Puffin: USB (test)"


# --- rendering (no KiCad needed) -------------------------------------------------------------
def test_crop_rewrites_only_the_root_size() -> None:
    svg = (
        '<?xml version="1.0"?>\n<svg\n width="297mm" height="210mm" '
        'viewBox="0 0 297 210"><g/></svg>'
    )
    out = crop(svg, (300.0, 10.0, 400.0, 60.0), pad=5)
    assert 'viewBox="295.0000 5.0000 110.0000 60.0000"' in out
    assert 'width="110.0000mm" height="60.0000mm"' in out and out.endswith("<g/></svg>")


def test_png_from_an_mm_sized_svg() -> None:
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" width="10mm" height="5mm" viewBox="0 0 10 5">'
           '<rect width="5" height="5"/></svg>')  # fmt: skip
    png = to_png(svg, px_per_mm=4)
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    assert int.from_bytes(png[16:20], "big") == 40  # width in pixels


# --- libraries -----------------------------------------------------------------------------------
@needs_kicad
def test_embedded_symbols_match_kicads_own() -> None:
    folder = PROJECT.parent / "hw" / "robot"
    text = (folder / "robot.kicad_sch").read_text(encoding="utf-8")
    start = text.index('\t\t(symbol "Device:R"')
    end = text.index("\n\t\t)\n", start) + 4
    assert load_symbol("Device:R", folder).text.rstrip("\n") == text[start:end].rstrip("\n")


@needs_kicad
def test_derived_symbols_are_flattened() -> None:
    symbol = load_symbol("Power_Protection:USBLC6-2SC6", PROJECT.parent / "hw" / "robot")
    assert "(extends" not in symbol.text
    assert '(symbol "USBLC6-2SC6_1_1"' in symbol.text and "USBLC6-2P6" not in symbol.text
    assert '(property "Value" "USBLC6-2SC6"' in symbol.text
    assert sorted({p.number for p in symbol.pins}) == ["1", "2", "3", "4", "5", "6"]


@needs_kicad
def test_unknown_symbols_are_refused() -> None:
    with pytest.raises(LibraryError, match="not in library 'Device'"):
        load_symbol("Device:NOPE", PROJECT.parent / "hw" / "robot")
    with pytest.raises(LibraryError, match="not in any sym-lib-table"):
        load_symbol("NoSuchLib:R", PROJECT.parent / "hw" / "robot")


# --- the writer --------------------------------------------------------------------------------
def placed(example_path: Path, bindings: dict[str, str] | None = None) -> tuple[Project, object]:
    project = Project.load(example_path)
    before = project.model
    refs = set(read_schematic((example_path.parent / SCH).read_text()).instances)
    loaded = TemplateLibrary().get(USB)
    assert loaded is not None
    result = instantiate(loaded.definition, project.model, project.library, board="main",
                         instance="USB", bindings=bindings or BIND,
                         schematic_refs=refs)  # fmt: skip
    assert project.batch(result.ops).ok
    return project, before


@needs_kicad
def test_writer_adds_the_block_verified_by_kicad(example_path: Path) -> None:
    project, before = placed(example_path)
    root = example_path.parent
    plan = plan_additions(root, SCH, before, project.model, project.library, note=NOTE)  # type: ignore[arg-type]
    assert plan.available and plan.verified, plan.reason
    # D1 (ESD441) uses a Puffin symbol: the writer copies it into the KiCad project and lists
    # that copy in the project's sym-lib-table, so ERC has nothing new to say
    assert plan.erc_new == []
    files = plan.extra_files
    assert sorted(files) == ["hw/robot/Puffin.kicad_sym", "hw/robot/sym-lib-table"]
    symbols, table = files["hw/robot/Puffin.kicad_sym"], files["hw/robot/sym-lib-table"]
    assert symbols[0] is None and b'(symbol "TVS_Unidirectional_IO_GND"' in symbols[1]
    assert table[0] is not None and b'(name "Placeholder")' in table[1]
    assert b'(uri "${KIPRJMOD}/Puffin.kicad_sym")' in table[1]
    assert b"parts/symbols" not in table[1]  # never a path into Puffin's own folder
    assert any("hw/robot/Puffin.kicad_sym: created with" in e for e in plan.edits)
    assert plan.joined_pins == ["U1.GPIO19", "U1.GPIO20"] or plan.joined_pins == [
        "U1.GPIO20",
        "U1.GPIO19",
    ]
    assert any("U1.GPIO20: label USB_DP added at the existing pin; its no-connect marker removed"
               in e for e in plan.edits)  # fmt: skip
    # deterministic
    again = plan_additions(root, SCH, before, project.model, project.library, note=NOTE)  # type: ignore[arg-type]
    assert again.modified == plan.modified
    # nothing that existed is touched, except the two joined pins' no-connect markers
    a, b = plan.original.decode().splitlines(), plan.modified.decode().splitlines()
    matcher = difflib.SequenceMatcher(None, a, b, autojunk=False)
    removed = [line.strip() for tag, i1, i2, _, _ in matcher.get_opcodes()
               if tag in ("delete", "replace") for line in a[i1:i2]]  # fmt: skip
    assert len(removed) == 8  # two (no_connect (at ..) (uuid ..)) blocks
    assert sorted(set(removed) - {"(no_connect", ")"}) == sorted(
        line for line in removed if line.startswith(("(at ", "(uuid "))
    )
    sch = read_schematic(plan.modified.decode())
    assert {"J1", "U4", "R4", "R8", "D1"} <= set(sch.instances)
    assert 'Puffin_Part" "gct/usb4105-gf-a"' in plan.modified.decode()
    assert "(dnp yes)" in plan.modified.decode()  # C5, C6, R8


@needs_kicad
def test_writer_refuses_while_kicad_has_it_open(example_path: Path) -> None:
    project, before = placed(example_path)
    (example_path.parent / "hw" / "robot" / "~robot.kicad_sch.lck").write_text("")
    plan = plan_additions(example_path.parent, SCH, before, project.model, project.library,  # type: ignore[arg-type]
                          note=NOTE, verify_with=None)  # fmt: skip
    assert not plan.available and "open in KiCad" in plan.reason


@needs_kicad
def test_writer_refuses_unnamed_kicad_nets(example_path: Path) -> None:
    project, before = placed(example_path, {**BIND, "VDD": "AUTO(U1.EN)"})
    plan = plan_additions(example_path.parent, SCH, before, project.model, project.library,  # type: ignore[arg-type]
                          note=NOTE, verify_with=None)  # fmt: skip
    assert not plan.available and "has no name in KiCad" in plan.reason


@needs_kicad
def test_writer_refuses_when_kicad_disagrees(example_path: Path) -> None:
    from puffin.kicad.export import export_netlist

    project, before = placed(example_path)
    calls: list[int] = []

    def tampered(path: Path) -> str:
        calls.append(1)
        text = export_netlist(path)
        return (
            text
            if len(calls) == 1
            else text.replace('(node (ref "R4") (pin "1")', '(node (ref "R4") (pin "9")', 1)
        )

    plan = plan_additions(example_path.parent, SCH, before, project.model, project.library,  # type: ignore[arg-type]
                          note=NOTE, verify_with=tampered)  # fmt: skip
    assert not plan.available and "verification failed" in plan.reason


# --- end to end ------------------------------------------------------------------------------
@needs_kicad
def test_template_with_writeback_end_to_end(example_path: Path) -> None:
    root = example_path.parent
    schematic = root / SCH
    original = schematic.read_bytes()
    service = PuffinService(example_path)
    proposal = service.propose_template(USB, "main", "USB", BIND, writeback=True)
    assert proposal["ok"], proposal.get("errors")
    plan = proposal["writeback"][0]
    assert plan["verified"] and plan["available"]
    codes = {w["code"] for w in proposal["warnings"]}
    assert "kicad-writeback" in codes and "kicad-overwrite" not in codes
    table = root / "hw" / "robot" / "sym-lib-table"
    symbols = root / "hw" / "robot" / "Puffin.kicad_sym"
    table_before = table.read_bytes()
    assert sorted(plan["extra_files"]) == ["hw/robot/Puffin.kicad_sym", "hw/robot/sym-lib-table"]
    applied = service.apply_edit(proposal["proposal_id"])
    assert "hw/robot/Puffin.kicad_sym" in applied["changed_artifacts"]
    assert schematic.read_bytes() != original
    assert symbols.is_file() and b"Puffin.kicad_sym" in table.read_bytes()
    issues = {i["code"] for i in service.check()["issues"]}
    assert "writeback-unconfirmed" in issues and "kicad-drift" not in issues
    assert service.propose_import_kicad(adopt=False)["in_sync"]
    service.writeback_restore()
    assert schematic.read_bytes() == original
    assert table.read_bytes() == table_before and not symbols.exists()  # restore undoes both
    assert "USB" not in Project.load(example_path).model.instances


@needs_kicad
def test_cli_writeback_with_preview(example_path: Path, tmp_path: Path,
                                    capsys: pytest.CaptureFixture[str]) -> None:  # fmt: skip
    preview = tmp_path / "incoming.png"
    args = ["template", "add", USB, "--path", str(example_path.parent), "--board", "main",
            "--instance", "USB", "--writeback", "--preview", str(preview), "--dry-run",
            *[f"--bind={k}={v}" for k, v in BIND.items()]]  # fmt: skip
    assert main(args) == 0
    out = capsys.readouterr().out
    assert "verified by kicad-cli" in out and "U1.GPIO20: label USB_DP" in out
    assert preview.read_bytes()[:4] == b"\x89PNG" and preview.with_suffix(".svg").is_file()


def test_diode_kinds_choose_their_symbols() -> None:
    from puffin.library import PartLibrary

    diode = PartLibrary().get("generic/diode")
    assert diode is not None
    assert diode.symbol_for({"kind": "zener"}) == "Device:D_Zener"
    assert diode.symbol_for({"kind": "schottky"}) == "Device:D_Schottky"
    assert diode.symbol_for({"kind": "signal"}) == "Device:D"
    assert diode.symbol_for({"kind": "tvs"}) == "Device:D"  # D_TVS is bidirectional in KiCad 9


@needs_kicad
@pytest.mark.parametrize(("kind", "lib_id"), [("zener", "Device:D_Zener"),
                                              ("schottky", "Device:D_Schottky")])  # fmt: skip
def test_diode_kinds_are_placed_and_verified(example_path: Path, kind: str, lib_id: str) -> None:
    project = Project.load(example_path)
    before = project.model
    result = project.batch([
        {"op": "add_component", "ref": "D9", "part": "generic/diode", "board": "main",
         "value": "X", "params": {"kind": kind}, "footprint": "D_SOD-123"},
        {"op": "connect", "net": "+3V3", "endpoints": ["D9.K"]},
        {"op": "connect", "net": "GND", "endpoints": ["D9.A"]},
    ])  # fmt: skip
    assert result.ok, result.errors
    plan = plan_additions(example_path.parent, SCH, before, project.model, project.library,
                          note=NOTE)  # fmt: skip
    assert plan.available and plan.verified, plan.reason
    assert f'(lib_id "{lib_id}")' in plan.modified.decode()
    assert f'(symbol "{lib_id}"' in plan.modified.decode()  # embedded


def test_layout_lint_errors_block_the_write(
    example_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from puffin.kicad import additions
    from puffin.kicad.lint import Finding

    project, before = placed(example_path)
    monkeypatch.setattr(
        additions, "lint", lambda *a, **k: [Finding("overlap-symbols", "R4", "R4 overlaps U1")]
    )
    plan = plan_additions(example_path.parent, SCH, before, project.model, project.library,  # type: ignore[arg-type]
                          note=NOTE, verify_with=None)  # fmt: skip
    assert not plan.available and "layout lint found 1 error(s)" in plan.reason


@needs_kicad
def test_placement_follows_signal_flow_and_lints_clean(example_path: Path) -> None:
    project, before = placed(example_path)
    plan = plan_additions(example_path.parent, SCH, before, project.model, project.library,  # type: ignore[arg-type]
                          note=NOTE, erc=False)  # fmt: skip
    assert plan.available, plan.reason
    assert plan.lint == []  # no errors, no warnings
    sch = read_schematic(plan.modified.decode())
    at = {ref: inst.at for ref, inst in sch.instances.items()}
    # connector left, protection next, series parts after it
    assert at["J1"][0] < at["U4"][0] < at["R6"][0]
    assert at["J1"][0] < at["D1"][0] < at["R6"][0] and at["C7"][0] < at["R6"][0]
    # CC pull-downs with the connector, under it
    for ref in ("R4", "R5"):
        assert at[ref][1] > at["J1"][1] and abs(at[ref][0] - at["J1"][0]) < 30
    # the D+ chain's MCU-side parts sit under its series resistor
    for ref in ("C5", "R8"):
        assert at[ref][1] > at["R6"][1] and abs(at[ref][0] - at["R6"][0]) < 20  # under its span
    # parts to ground stand vertical with ground at the bottom
    for ref, gnd_pad in (("R4", "2"), ("C7", "2"), ("C5", "2")):
        ends = {p.number: p.point for p in sch.pin_ends(ref)}
        other = next(n for n in ends if n != gnd_pad)
        assert ends[gnd_pad][0] == ends[other][0] and ends[gnd_pad][1] > ends[other][1], ref
    ends = {p.number: p.point for p in sch.pin_ends("D1")}  # TVS: anode (pad 2) to ground
    assert ends["2"][1] > ends["1"][1]
    x0, y0, x1, y1 = plan.area  # type: ignore[misc]
    assert (x1 - x0) / (y1 - y0) < 1.5  # roughly square, not one long row


@needs_kicad
def test_puffin_library_already_in_the_project_is_reused(example_path: Path) -> None:
    """Once the project lists Puffin.kicad_sym and holds the symbol, nothing more is written."""
    from puffin.kicad.additions import puffin_library_files

    root = example_path.parent
    project, before = placed(example_path)
    first = plan_additions(root, SCH, before, project.model, project.library, note=NOTE,  # type: ignore[arg-type]
                           verify_with=None)  # fmt: skip
    for rel, (_, data) in first.extra_files.items():
        (root / rel).write_bytes(data)
    again, notes = puffin_library_files(root, root / SCH, first.modified.decode())
    assert again == {} and notes == []


# --- stored layouts ----------------------------------------------------------------------------
LAYOUT_FIXTURE = Path(__file__).parent / "fixtures" / "templates"
LAYOUT_TID = "test/usb-like"
LAYOUT_BIND = {"DP": "U1.GPIO20", "DM": "U1.GPIO19", "VBUS": "VBUS", "GND": "GND"}


def with_layout(
    example_path: Path, edit: tuple[str, str] | Callable[[str], str] | None = None
) -> tuple[Path, Path]:
    """The test template, with `layout: layout.kicad_sch` added (and the layout optionally
    edited), copied into the example project."""
    import shutil

    root = example_path.parent
    shutil.copytree(LAYOUT_FIXTURE, root / "templates")
    folder = root / "templates" / LAYOUT_TID
    yaml = folder / "template.yaml"
    yaml.write_text(yaml.read_text() + "layout: layout.kicad_sch\n")
    layout = folder / "layout.kicad_sch"
    if callable(edit):
        layout.write_text(edit(layout.read_text()))
    elif edit is not None:
        assert edit[0] in layout.read_text()
        layout.write_text(layout.read_text().replace(edit[0], edit[1], 1))
    return root, folder


def shield_gnd_as_label(text: str) -> str:
    """The layout with the shield's GND power symbol (#PWR02) swapped for a label "GND"."""
    mark = text.index('(reference "#PWR02")')
    start = text.rindex("\n\t(symbol\n", 0, mark) + 1
    end = text.index("\n\t)\n", mark) + 4
    label = ('\t(label "GND"\n\t\t(at 93.98 106.68 180)\n\t\t(effects\n\t\t\t(font\n'
             "\t\t\t\t(size 1.27 1.27)\n\t\t\t)\n\t\t\t(justify right bottom)\n\t\t)\n"
             '\t\t(uuid "5d0c3b1e-0000-4000-8000-000000000001")\n\t)\n')  # fmt: skip
    text = text[:start] + text[end:]
    anchor = text.index("\t(sheet_instances")
    return text[:anchor] + label + text[anchor:]


def plan_with_layout(
    example_path: Path, edit: tuple[str, str] | Callable[[str], str] | None = None
) -> object:
    root, _ = with_layout(example_path, edit)
    templates = TemplateLibrary.for_project(root)
    project = Project.load(example_path)
    before = project.model
    loaded = templates.get(LAYOUT_TID)
    assert loaded is not None
    refs = set(read_schematic((root / SCH).read_text()).instances)
    placed = instantiate(loaded.definition, project.model, project.library, board="main",
                         instance="USB", bindings=LAYOUT_BIND, schematic_refs=refs)  # fmt: skip
    assert project.batch(placed.ops).ok
    return plan_additions(root, SCH, before, project.model, project.library, note=NOTE,  # type: ignore[arg-type]
                          templates=templates)  # fmt: skip


@needs_kicad
def test_stored_layout_is_placed_as_one_rigid_block(example_path: Path) -> None:
    """The layout's symbols, wires, junction, labels and power symbols all move by one offset;
    refs become the allocated ones and labels the bound nets; kicad-cli verifies it."""
    plan = plan_with_layout(example_path)
    assert plan.available and plan.verified, plan.reason  # type: ignore[attr-defined]
    assert not [f for f in plan.lint if f.severity == "error"]  # type: ignore[attr-defined]
    # SENSE is a one-pin net in the test template, and its footprints are not real library
    # ids: KiCad says so; nothing else is new
    assert plan.erc_new == [  # type: ignore[attr-defined]
        "error label_dangling: Label 'USB_SENSE'",
        "error label_dangling: Label 'VBUS'",
        "warning footprint_link_issues: Symbol C5 [C]",
        "warning footprint_link_issues: Symbol J1 [Conn_01x04]",
        "warning footprint_link_issues: Symbol R4 [R]",
    ]
    layout = read_schematic((LAYOUT_FIXTURE / LAYOUT_TID / "layout.kicad_sch").read_text())
    sch = read_schematic(plan.modified.decode())  # type: ignore[attr-defined]
    refs = {"J": "J1", "R_PD": "R4", "C_RES": "C5"}
    offsets = {(sch.instances[new].at[0] - layout.instances[old].at[0],
                sch.instances[new].at[1] - layout.instances[old].at[1])
               for old, new in refs.items()}  # fmt: skip
    assert len(offsets) == 1
    ((dx, dy),) = offsets
    from decimal import Decimal

    assert dx % Decimal("2.54") == 0 and dy % Decimal("2.54") == 0
    moved = {(w.a[0] - dx, w.a[1] - dy, w.b[0] - dx, w.b[1] - dy) for w in sch.wires}
    assert {(w.a[0], w.a[1], w.b[0], w.b[1]) for w in layout.wires} <= moved
    junctions = {(m.at[0] - dx, m.at[1] - dy) for m in sch.markers if m.kind == "junction"}
    assert {m.at for m in layout.markers if m.kind == "junction"} <= junctions
    labels = {(lb.name, lb.at[0] - dx, lb.at[1] - dy) for lb in sch.labels}
    assert ("USB_SENSE", Decimal("121.92"), Decimal("97.79")) in labels  # instance net name
    assert ("VBUS", Decimal("91.44"), Decimal("99.06")) in labels  # not drawn in the fixture yet
    gnds = {(i.at[0] - dx, i.at[1] - dy) for r, i in sch.instances.items()
            if r.startswith("#PWR") and i.lib_id == "power:GND"}  # fmt: skip
    assert {(Decimal("86.36"), Decimal("111.76")), (Decimal("93.98"), Decimal("106.68"))} <= gnds
    edits = " ".join(plan.edits)  # type: ignore[attr-defined]
    assert "placed from test/usb-like's stored layout" in edits
    assert "R4 (Device:R) placed from the stored layout" in edits


@needs_kicad
def test_stored_layout_symbols_must_match_the_parts(example_path: Path) -> None:
    plan = plan_with_layout(example_path, ('(lib_id "Device:R")\n\t\t(at 121.92',
                                           '(lib_id "Device:C")\n\t\t(at 121.92'))  # fmt: skip
    assert not plan.available  # type: ignore[attr-defined]
    assert "R_PD is drawn as Device:C; Puffin places Device:R" in plan.reason  # type: ignore[attr-defined]


@needs_kicad
def test_layout_must_match_the_template_to_load(example_path: Path) -> None:
    """Check 6a: kicad-cli's netlist of the layout must equal the template, by local refs and
    template net names; a mismatch fails the load and names the difference."""
    from puffin.templates.loader import TemplateLoadError

    root, _ = with_layout(example_path, ('(label "SENSE"', '(label "SENS"'))
    with pytest.raises(TemplateLoadError) as caught:
        TemplateLibrary.for_project(root).get(LAYOUT_TID)
    message = str(caught.value)
    assert "the layout's net SENS (R_PD.1) is not a template net or port" in message
    assert "net SENSE is not in the layout" in message


@needs_kicad
def test_layout_mismatches_are_named(tmp_path: Path) -> None:
    import shutil

    from puffin.templates.loader import TemplateLoadError

    def load(edit: Callable[[str], str]) -> str:
        root = tmp_path / str(len(list(tmp_path.iterdir())))
        shutil.copytree(LAYOUT_FIXTURE, root / "templates")
        folder = root / "templates" / LAYOUT_TID
        (folder / "template.yaml").write_text(
            (folder / "template.yaml").read_text() + "layout: layout.kicad_sch\n"
        )
        (folder / "layout.kicad_sch").write_text(edit((folder / "layout.kicad_sch").read_text()))
        with pytest.raises(TemplateLoadError) as caught:
            TemplateLibrary([root / "templates"]).get(LAYOUT_TID)
        return str(caught.value)

    # the wire from J pin 3 to the DM label removed: DM loses J.3
    cut = load(lambda t: t.replace("(xy 96.52 104.14) (xy 93.98 104.14)",
                                   "(xy 99.06 116.84) (xy 99.06 119.38)"))  # fmt: skip
    assert "net DM is not in the layout" in cut and "J.3 is missing" not in cut
    # R_PD renamed: it is no longer a template component
    renamed = load(lambda t: t.replace('"R_PD"', '"R_PX"'))
    assert (
        "R_PD is not drawn" in renamed
        and "R_PX is drawn but is not a template component" in renamed
    )


def test_layout_counts_toward_the_template_hash(tmp_path: Path) -> None:
    """Item 4: editing the drawing changes content_sha256, so a verified template turns
    unverified when its layout changes."""
    import shutil

    shutil.copytree(LAYOUT_FIXTURE, tmp_path / "templates")
    folder = tmp_path / "templates" / LAYOUT_TID
    from puffin.templates.loader import parse_template

    plain = parse_template(LAYOUT_TID, folder / "template.yaml").content_sha256()
    (folder / "template.yaml").write_text(
        (folder / "template.yaml").read_text() + "layout: layout.kicad_sch\n"
    )
    with_drawing = parse_template(LAYOUT_TID, folder / "template.yaml").content_sha256()
    layout = folder / "layout.kicad_sch"
    layout.write_text(layout.read_text().replace("(at 121.92 104.14 0)", "(at 124.46 104.14 0)", 1))
    moved = parse_template(LAYOUT_TID, folder / "template.yaml").content_sha256()
    assert len({plain, with_drawing, moved}) == 3
    (folder / "docs").mkdir()
    (folder / "docs" / "note.md").write_text("extracts are not hashed")
    assert parse_template(LAYOUT_TID, folder / "template.yaml").content_sha256() == moved


@needs_kicad
def test_a_layout_label_on_a_power_net_becomes_its_power_symbol(example_path: Path) -> None:
    plan = plan_with_layout(example_path, shield_gnd_as_label)
    assert plan.available and plan.verified, plan.reason  # type: ignore[attr-defined]
    assert "label GND drawn as the GND power symbol" in " ".join(plan.edits)  # type: ignore[attr-defined]
    sch = read_schematic(plan.modified.decode())  # type: ignore[attr-defined]
    assert not [lb for lb in sch.labels if lb.name == "GND"]


def test_nets_sharing_a_name_are_caught() -> None:
    """Pads are compared by net name with the sheet path dropped, so "/GND" and "GND" would
    look like one net; split_names finds them and verification refuses."""
    from puffin.kicad.additions import split_names
    from puffin.kicad.netlist import Net, Netlist, Node

    def net(name: str, ref: str) -> Net:
        return Net(name, (Node(ref, "1", None, None),))

    one = Netlist({}, (net("GND", "C1"), net("/USB_DP", "R6")))
    two = Netlist({}, (net("GND", "C1"), net("/GND", "J1"), net("/USB_DP", "R6")))
    assert split_names(one) == set()
    assert split_names(two) == {"GND"}


@needs_kicad
def test_the_service_places_from_the_stored_layout(example_path: Path) -> None:
    with_layout(example_path)
    proposal = PuffinService(example_path).propose_template(
        LAYOUT_TID, "main", "USB", LAYOUT_BIND, writeback=True
    )
    assert proposal["ok"], proposal
    plan = proposal["writeback"][0]
    assert plan["verified"]
    assert any("stored layout" in edit for edit in plan["edits"])
