"""M5 step 5: layout lint. Each rule against a hand-made copy of the fixture schematic, and
the text model against kicad-cli's SVG."""

from __future__ import annotations

import re
import uuid
from decimal import Decimal
from pathlib import Path

import pytest

from puffin.kicad.export import find_kicad_cli
from puffin.kicad.lint import lint, read_drawing, text_box, uuids
from puffin.kicad.svgtext import ink_boxes
from tests.conftest import PROJECT

SCH = PROJECT.parent / "hw" / "robot" / "robot.kicad_sch"
ORIGINAL = SCH.read_text(encoding="utf-8")
needs_kicad = pytest.mark.skipif(find_kicad_cli() is None, reason="kicad-cli not installed")


def new_id() -> str:
    return str(uuid.uuid4())


def with_items(*blocks: str, text: str = ORIGINAL) -> str:
    anchor = text.index("\n\t(sheet_instances") + 1
    return text[:anchor] + "".join(blocks) + text[anchor:]


def symbol_copy(ref: str, lib_id: str, x: str, y: str, angle: int = 0) -> str:
    """A copy of an existing instance of `lib_id`, renamed, moved and with fresh uuids."""
    start = ORIGINAL.index(f'\t(symbol\n\t\t(lib_id "{lib_id}")')
    end = ORIGINAL.index("\n\t)\n", start) + 4
    block = ORIGINAL[start:end]
    old_ref = re.search(r'\(property "Reference" "([^"]+)"', block)[1]  # type: ignore[index]
    block = re.sub(r'\(uuid "[^"]+"\)', lambda _: f'(uuid "{new_id()}")', block)
    block = block.replace(f'"{old_ref}"', f'"{ref}"')
    block = re.sub(r"\(at [\d.\-]+ [\d.\-]+ \d+\)", f"(at {x} {y} {angle})", block, count=1)
    # the fields keep their old absolute positions; each test asserts only its own rule
    return block


def wire(x1: str, y1: str, x2: str, y2: str) -> str:
    return (f"\t(wire\n\t\t(pts\n\t\t\t(xy {x1} {y1}) (xy {x2} {y2})\n\t\t)\n\t\t(stroke\n"
            f"\t\t\t(width 0)\n\t\t\t(type default)\n\t\t)\n"
            f"\t\t(uuid \"{new_id()}\")\n\t)\n")  # fmt: skip


def label(name: str, x: str, y: str, angle: int = 0, justify: str = "left bottom") -> str:
    return (f'\t(label "{name}"\n\t\t(at {x} {y} {angle})\n\t\t(effects\n\t\t\t(font\n'
            f"\t\t\t\t(size 1.27 1.27)\n\t\t\t)\n\t\t\t(justify {justify})\n\t\t)\n"
            f'\t\t(uuid "{new_id()}")\n\t)\n')  # fmt: skip


def codes(text: str, **kw: object) -> set[str]:
    return {f.code for f in lint(text, ORIGINAL, **kw)}  # type: ignore[arg-type]


FAR = ("400.05", "50.8")  # empty space right of the page


def test_the_fixture_lints_clean_against_itself() -> None:
    assert lint(ORIGINAL, ORIGINAL) == []


def test_clean_new_items_produce_nothing() -> None:
    text = with_items(wire("400.05", "50.8", "405.13", "50.8"), label("X", "405.13", "50.8"))
    assert codes(text) == set()


def test_overlap_symbols() -> None:
    text = with_items(symbol_copy("R9", "Device:R", "64.77", "92.71"))  # on top of U1
    findings = lint(text, ORIGINAL)
    assert any(f.code == "overlap-symbols" and "U1" in f.message for f in findings)
    assert all(f.severity == "error" for f in findings if f.code == "overlap-symbols")


def test_overlap_text() -> None:
    text = with_items(label("NEW_NET", "48.26", "100.33", 180, "right bottom"))  # on IMU_CS
    assert "overlap-text" in codes(text)


def test_text_on_body() -> None:
    text = with_items(label("INSIDE", "60.96", "92.71"))  # inside U1's body
    assert "text-on-body" in codes(text)


def test_text_on_wire() -> None:
    text = with_items(label("CROSS", "400.05", "50.8"), wire("402.59", "48.26", "402.59", "53.34"))
    assert codes(text) == {"text-on-wire"}


def test_text_along_its_own_wire_is_fine() -> None:
    """A label on the middle of its own wire, text running along it: normal KiCad style."""
    text = with_items(wire("400.05", "50.8", "420.37", "50.8"), label("X", "403.86", "50.8"))
    assert codes(text) == set()
    # the same text over a different net's wire still warns
    crossing = with_items(wire("400.05", "50.8", "420.37", "50.8"), label("X", "403.86", "50.8"),
                          wire("405.13", "45.72", "405.13", "53.34"),
                          label("Y", "405.13", "45.72", 90))  # fmt: skip
    assert codes(crossing) == {"text-on-wire"}
    # wires joined to the labelled one at a T are the same net too
    tee = with_items(wire("400.05", "50.8", "420.37", "50.8"), label("X", "403.86", "50.8"),
                     wire("405.13", "50.8", "405.13", "55.88"))  # fmt: skip
    assert codes(tee) == set()


def test_label_on_a_crossing() -> None:
    """A label anchored where two unconnected wires cross touches both nets."""
    text = with_items(wire("400.05", "50.8", "410.21", "50.8"),
                      wire("405.13", "45.72", "405.13", "55.88"),
                      label("X", "405.13", "50.8"))  # fmt: skip
    found = [f for f in lint(text, ORIGINAL) if f.code == "label-on-crossing"]
    assert [f.where for f in found] == ["label X"]
    assert found[0].severity == "warning"


def test_wire_through_pin() -> None:
    # U1.IO10's pin end is at (49.53, 100.33): a new wire across it
    text = with_items(wire("46.99", "100.33", "52.07", "100.33"))
    assert "wire-through-pin" in codes(text)


def test_off_grid() -> None:
    text = with_items(wire("400.05", "50.8", "405.5", "50.8"))
    findings = [f for f in lint(text, ORIGINAL) if f.code == "off-grid"]
    assert [f.where for f in findings] == ["wire end"]
    assert "405.5" in findings[0].message
    assert findings[0].severity == "error"  # blocks write-back, like overlaps


def test_power_orientation() -> None:
    text = with_items(symbol_copy("#PWR99", "power:GND", *FAR, angle=90))
    assert "power-orientation" in codes(text)
    upright = with_items(symbol_copy("#PWR99", "power:GND", *FAR, angle=0))
    assert "power-orientation" not in codes(upright)


def test_pin_side() -> None:
    # an ESP32 module turned around: EN (an input) now points right
    text = with_items(symbol_copy("U9", "RF_Module:ESP32-S3-WROOM-1", "500.38", "101.6", 180))
    found = [f for f in lint(text, ORIGINAL) if f.code == "pin-side"]
    assert any(f.where == "U9.3" for f in found)  # pin 3 is EN
    normal = with_items(symbol_copy("U9", "RF_Module:ESP32-S3-WROOM-1", "500.38", "101.6", 0))
    assert not [f for f in lint(normal, ORIGINAL) if f.code == "pin-side" and f.where == "U9.3"]


def test_decoupling_far() -> None:
    cap = symbol_copy("C9", "Device:C", "400.05", "50.8")
    nets = {("C9", "1"): "+3V3", ("C9", "2"): "GND", ("U1", "2"): "+3V3"}
    assert "decoupling-far" in codes(with_items(cap), pin_nets=nets)
    near = symbol_copy("C9", "Device:C", "64.77", "45.72")  # just above U1's 3V3 pin
    assert "decoupling-far" not in codes(with_items(near), pin_nets=nets)
    # a capacitor on a signal net is a filter, not decoupling: only supply rails are judged
    signal = {("C9", "1"): "IMU_CS", ("C9", "2"): "GND", ("U1", "17"): "IMU_CS"}
    assert "decoupling-far" not in codes(with_items(cap), pin_nets=signal, rail_nets={"+3V3"})
    assert "decoupling-far" in codes(with_items(cap), pin_nets=nets, rail_nets={"+3V3"})


def test_text_box_follows_justify_and_angle() -> None:
    d = Decimal
    left = text_box("AB", (d(10), d(10)), 0, ["left", "bottom"], d("1.27"))
    assert left[0] == d(10) and left[2] > d(10) and left[3] > d(10) - d(1) and left[1] < d(10)
    right = text_box("AB", (d(10), d(10)), 180, ["right", "bottom"], d("1.27"))
    assert right[2] == d(10) and right[0] < d(10)
    up = text_box("AB", (d(10), d(10)), 90, ["left", "bottom"], d("1.27"))
    assert up[3] == d(10) and up[1] < d(10) and up[2] <= d("10.2")  # extends upward, left of it


@needs_kicad
def test_text_model_contains_kicads_ink(example_path: Path) -> None:
    """Every new text's lint box holds the ink kicad-cli draws for it (0.15 mm tolerance) and is
    at most 2.5 times its area."""
    from puffin.core import Project
    from puffin.kicad.additions import plan_additions
    from puffin.kicad.render import export_svg
    from puffin.kicad.schematic import read_schematic
    from puffin.templates.instantiate import instantiate
    from puffin.templates.loader import TemplateLibrary

    root = example_path.parent
    sch = root / "hw" / "robot" / "robot.kicad_sch"
    project = Project.load(example_path)
    before = project.model
    loaded = TemplateLibrary().get("puffin/usb-c-sink-usb2")
    assert loaded is not None
    placed = instantiate(loaded.definition, project.model, project.library, board="main",
                         instance="USB", bindings={"VBUS": "VBUS", "GND": "GND",
                         "DP": "U1.GPIO20", "DM": "U1.GPIO19", "VDD": "+3V3"},
                         schematic_refs=set(read_schematic(sch.read_text()).instances))  # fmt: skip
    assert project.batch(placed.ops).ok
    plan = plan_additions(root, "hw/robot/robot.kicad_sch", before, project.model,
                          project.library, note="lint calibration", erc=False)  # fmt: skip
    assert plan.available, plan.reason
    text = plan.modified.decode()
    inks = ink_boxes(export_svg(sch, plan.modified))
    tol = Decimal("0.15")
    checked = 0
    for item in read_drawing(text, uuids(ORIGINAL)).texts:
        if not item.new:
            continue
        cx, cy = (item.box[0] + item.box[2]) / 2, (item.box[1] + item.box[3]) / 2
        candidates = [b for s, b in inks if s == item.text]
        assert candidates, item.text
        ink = min(
            candidates, key=lambda b: abs((b[0] + b[2]) / 2 - cx) + abs((b[1] + b[3]) / 2 - cy)
        )
        assert ink[0] >= item.box[0] - tol and ink[2] <= item.box[2] + tol, (item.owner, item.text)
        assert ink[1] >= item.box[1] - tol and ink[3] <= item.box[3] + tol, (item.owner, item.text)
        model_area = (item.box[2] - item.box[0]) * (item.box[3] - item.box[1])
        ink_area = max((ink[2] - ink[0]) * (ink[3] - ink[1]), Decimal("0.5"))
        assert model_area <= ink_area * Decimal("2.5"), (item.owner, item.text)
        checked += 1
    assert checked > 40
