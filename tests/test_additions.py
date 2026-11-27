"""M5 step 4: the additions writer, symbol libraries and rendered previews."""

from __future__ import annotations

import difflib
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
    # D1 (ESD441) uses Puffin's own symbol library, which the fixture's sym-lib-table doesn't
    # list: KiCad warns about the library link, nothing else is new
    assert plan.erc_new == ["warning lib_symbol_issues: Symbol D1 [TVS_Unidirectional_IO_GND]"]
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
    service.apply_edit(proposal["proposal_id"])
    assert schematic.read_bytes() != original
    issues = {i["code"] for i in service.check()["issues"]}
    assert "writeback-unconfirmed" in issues and "kicad-drift" not in issues
    assert service.propose_import_kicad(adopt=False)["in_sync"]
    service.writeback_restore()
    assert schematic.read_bytes() == original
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
def test_puffin_symbols_link_cleanly_once_the_library_is_listed(example_path: Path) -> None:
    """The ESD441's symbol comes from parts/symbols/Puffin.kicad_sym; with that file in the
    project's sym-lib-table as `Puffin`, KiCad's library-link warning goes away."""
    from puffin.kicad.library import puffin_symbol_library

    root = example_path.parent
    table = root / "hw" / "robot" / "sym-lib-table"
    entry = (f'  (lib (name "Puffin")(type "KiCad")(uri "{puffin_symbol_library()}")'
             '(options "")(descr ""))\n')  # fmt: skip
    text = table.read_text()
    table.write_text(text[: text.rstrip().rfind(")")] + entry + ")\n")
    project, before = placed(example_path)
    plan = plan_additions(root, SCH, before, project.model, project.library, note=NOTE)  # type: ignore[arg-type]
    assert plan.available and plan.verified, plan.reason
    assert plan.erc_new == []
