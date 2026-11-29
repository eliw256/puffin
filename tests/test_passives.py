"""M5 step 1: generic parts, component values, rails, ratings and the BOM."""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

import pytest

from puffin.core import Project
from puffin.core.units import format_quantity, parse_quantity
from puffin.core.views import bom
from puffin.library import PartLibrary


# --- units -------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("text", "unit", "expected"),
    [
        ("5.1k", "ohm", "5100"),
        ("4k7", "ohm", "4700"),
        ("4R7", "ohm", "4.7"),
        ("10kΩ", "ohm", "10000"),
        ("0", "ohm", "0"),
        ("100 nF", "F", "1E-7"),
        ("100n", "F", "1E-7"),
        ("1 µF", "F", "0.000001"),
        ("1uF", "F", "0.000001"),
        ("2m", "F", "0.002"),
        ("2M", "ohm", "2000000"),
        ("16V", "V", "16"),
        ("6.3", "V", "6.3"),
        ("0.063W", "W", "0.063"),
        ("1%", "%", "1"),
        (3.3, "V", "3.3"),
    ],
)
def test_parse_quantity(text: str | float, unit: str, expected: str) -> None:
    assert parse_quantity(text, unit) == Decimal(expected)


@pytest.mark.parametrize(
    ("text", "unit"),
    [("5.1kF", "ohm"), ("abc", "ohm"), ("", "V"), ("4R7", "F"), ("16A", "V"), ("1..2", "V")],
)
def test_parse_quantity_rejects(text: str, unit: str) -> None:
    with pytest.raises(ValueError):
        parse_quantity(text, unit)


def test_format_quantity() -> None:
    assert format_quantity(Decimal(5100), "ohm") == "5.1k"
    assert format_quantity(Decimal("1E-7"), "F") == "100nF"
    assert format_quantity(Decimal(16), "V") == "16V"


# --- parts ---------------------------------------------------------------------------------------
def test_every_bundled_part_loads() -> None:
    library = PartLibrary()
    root = library.roots[0]
    for path in sorted(root.glob("*/*.yaml")):
        assert library.get(f"{path.parent.name}/{path.stem}") is not None, path


def test_adoption_lookup_and_synthesized_connectors() -> None:
    library = PartLibrary()
    assert library.adopted_part("Device:R") == "generic/resistor"
    assert library.adopted_part("Device:C_Small") == "generic/capacitor"
    assert library.adopted_part("Device:D_Zener") == "generic/diode"
    assert library.adopted_part("Device:D_TVS") == "generic/tvs-bidirectional"
    assert library.adopted_part("Connector_Generic:Conn_01x04") == "generic/connector-1x04"
    assert library.adopted_part("Switch:SW_Push") is None
    assert library.adopted_part("Connector_Generic:Conn_01x41") is None
    conn = library.get("generic/connector-1x04")
    assert conn is not None and list(conn.pins) == ["1", "2", "3", "4"]
    assert library.get("generic/connector-1x00") is None


def test_parameter_definition_rules() -> None:
    from pydantic import ValidationError

    from puffin.library.models import PartParameter

    with pytest.raises(ValidationError, match="unit"):
        PartParameter(unit="furlong")
    with pytest.raises(ValidationError, match="either a unit or allowed"):
        PartParameter(unit="V", allowed=["a"])
    with pytest.raises(ValidationError, match="rating"):
        PartParameter(unit="F", rating=True)


# --- validation ----------------------------------------------------------------------------------
def add(project: Project, ref: str = "C9", **fields: object) -> None:
    op = {"op": "add_component", "ref": ref, "board": "main", **fields}
    assert project.batch([op]).ok, project.batch([op], dry_run=True).errors


def codes(project: Project) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for issue in project.check():
        found.setdefault(issue.code, []).append(issue.where)
    return found


CAP = {"part": "generic/capacitor", "footprint": "Capacitor_SMD:C_0402_1005Metric"}


def test_a_complete_passive_is_clean(example_path: Path) -> None:
    project = Project.load(example_path)
    before = codes(project)
    add(project, value="100n", params={"voltage": "16V", "dielectric": "X7R"}, **CAP)
    assert codes(project) == before


def test_param_missing(example_path: Path) -> None:
    project = Project.load(example_path)
    result = project.batch([{"op": "add_component", "ref": "C9", "board": "main", **CAP}])
    assert not result.ok
    assert [(e.code, e.where) for e in result.errors] == [("param-missing", "components.C9.value")]
    result = project.batch(
        [{"op": "add_component", "ref": "D9", "board": "main", "part": "generic/diode",
          "value": "1N4148W", "footprint": "D_SOD-123"}]
    )  # fmt: skip
    assert [(e.code, e.where) for e in result.errors] == [
        ("param-missing", "components.D9.params.kind")
    ]


def test_rating_unknown_warns_only_on_declared_rails(example_path: Path) -> None:
    project = Project.load(example_path)
    add(project, value="100n", **CAP)
    project.batch([{"op": "connect", "net": "+3V3", "endpoints": ["C9.1"]}])
    assert "rating-unknown" not in codes(project)  # +3V3's rail has no declared voltage
    project.batch([{"op": "set_rail", "name": "3v3", "nominal_v": 3.3, "max_v": 3.6}])
    assert codes(project)["rating-unknown"] == ["components.C9.params.voltage"]


@pytest.mark.parametrize(
    ("fields", "where"),
    [
        ({"value": "1 furlong", "params": {"voltage": "16V"}}, "components.C9.value"),
        ({"value": "1u", "params": {"voltage": "16V", "dielectric": "X9Z"}},
         "components.C9.params.dielectric"),
        ({"value": "1u", "params": {"voltage": "16V", "colour": "red"}},
         "components.C9.params.colour"),
        ({"value": "1u", "params": {"voltage": "16V", "value": "2u"}},
         "components.C9.params.value"),
    ],
)  # fmt: skip
def test_param_invalid(example_path: Path, fields: dict[str, object], where: str) -> None:
    project = Project.load(example_path)
    result = project.batch([{"op": "add_component", "ref": "C9", "board": "main", **CAP, **fields}])
    assert ("param-invalid", where) in [(e.code, e.where) for e in result.errors]


def test_parts_without_parameters_take_none(example_path: Path) -> None:
    project = Project.load(example_path)
    result = project.batch(
        [{"op": "add_component", "ref": "U9", "board": "main", "part": "example/spi-imu",
          "params": {"x": "1"}}]
    )  # fmt: skip
    assert [(e.code, e.where) for e in result.errors] == [("param-invalid", "components.U9.params")]


def test_footprint_missing_is_a_warning_for_fitted_and_reserved_parts(example_path: Path) -> None:
    project = Project.load(example_path)
    add(project, part="generic/resistor", value="10k")
    assert codes(project)["footprint-missing"] == ["components.C9"]
    add(project, "R9", part="generic/resistor", dnp=True)  # reserved: no value needed
    assert codes(project)["footprint-missing"] == ["components.C9", "components.R9"]
    assert "param-missing" not in codes(project)


def test_rating_against_declared_rail_max(example_path: Path) -> None:
    project = Project.load(example_path)
    assert project.batch([{"op": "set_rail", "name": "3v3", "nominal_v": 3.3, "max_v": 3.6}]).ok
    add(project, value="100n", params={"voltage": "4V"}, **CAP)
    project.batch([{"op": "connect", "net": "+3V3", "endpoints": ["C9.1"]},
                   {"op": "connect", "net": "GND", "endpoints": ["C9.2"]}])  # fmt: skip
    assert "rating" not in codes(project)  # 4 V >= 3.6 V
    result = project.batch(
        [{"op": "set_component", "ref": "C9", "board": "main", "value": "100n",
          "params": {"voltage": "2.5V"}, **CAP}]
    )  # fmt: skip
    assert not result.ok
    assert result.errors[0].code == "rating"
    assert "below rail 3v3 (max 3.6 V) on net +3V3" in result.errors[0].message


def test_rails_listed_by_net_are_rated_too(example_path: Path) -> None:
    project = Project.load(example_path)
    add(project, value="10u", params={"voltage": "6.3V"}, **CAP)
    project.batch([{"op": "connect", "net": "VBUS", "endpoints": ["C9.1"]}])
    assert "rating" not in codes(project)  # VBUS has no declared rail: no check, no guess
    result = project.batch(
        [{"op": "set_rail", "name": "usb", "nominal_v": 5.0, "max_v": 5.5, "nets": ["VBUS"]}]
    )
    assert result.ok
    assert "rating" not in codes(project)
    result = project.batch(
        [{"op": "set_rail", "name": "usb", "nominal_v": 5.0, "max_v": 20.0, "nets": ["VBUS"]}]
    )
    assert not result.ok and result.errors[0].code == "rating"


def test_rail_rules(example_path: Path) -> None:
    project = Project.load(example_path)
    result = project.batch([{"op": "set_rail", "name": "x", "nominal_v": 5, "max_v": 4}])
    assert [e.code for e in result.errors] == ["rail-invalid"]
    result = project.batch(
        [{"op": "set_rail", "name": "x", "nominal_v": 5, "max_v": 5, "nets": ["NOPE"]}]
    )
    assert [(e.code, e.where) for e in result.errors] == [("unknown-net", "rails.x.nets")]


def test_a_rail_listed_on_a_net_takes_part_in_supply_conflict(example_path: Path) -> None:
    project = Project.load(example_path)
    result = project.batch(
        [{"op": "set_rail", "name": "5v", "nominal_v": 5, "max_v": 5.5, "nets": ["+3V3"]}]
    )
    assert [e.code for e in result.errors] == ["supply-conflict"]


# --- yaml, bom, cli ------------------------------------------------------------------------------
def test_new_fields_write_tidy_yaml(example_path: Path) -> None:
    project = Project.load(example_path)
    add(project, "R9", part="generic/resistor", value="5.1k", params={"tolerance": "1%"},
        footprint="Resistor_SMD:R_0402_1005Metric", dnp=True)  # fmt: skip
    project.batch([{"op": "set_rail", "name": "5v", "nominal_v": 5.0, "max_v": 5.5,
                    "nets": ["BOOT_MAIN"]}])  # fmt: skip
    text = project.dumps().decode()
    assert (
        "  R9:\n    part: generic/resistor\n    board: main\n    value: 5.1k\n"
        "    params: {tolerance: 1%}\n    footprint: Resistor_SMD:R_0402_1005Metric\n"
        "    dnp: true\n"
    ) in text
    assert "rails:\n  5v:\n    nominal_v: 5.0\n    max_v: 5.5\n    nets: [BOOT_MAIN]\n" in text
    assert Project(example_path, project.dumps()).model == project.model


def test_bom_groups_identical_lines(example_path: Path) -> None:
    project = Project.load(example_path)
    for ref in ("R10", "R9", "R2"):
        add(project, ref, part="generic/resistor", value="10k", footprint="R_0402")
    add(project, "R11", part="generic/resistor", value="10k", footprint="R_0402", dnp=True)
    lines = [line for line in bom(project.model) if line["part"] == "generic/resistor"]
    assert [(line["refs"], line["quantity"], line["dnp"]) for line in lines] == [
        (["R2", "R9", "R10"], 3, False),
        (["R11"], 1, True),
    ]
    motor = bom(project.model, "motor")
    assert [line["refs"] for line in motor] == [["U2"]]


def test_cli_show_bom(example_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from puffin.cli.main import main

    project = Project.load(example_path)
    add(project, "R9", part="generic/resistor", value="10k", footprint="R_0402", dnp=True)
    project.save()
    assert main(["show", str(example_path), "--bom"]) == 0
    out = capsys.readouterr().out
    assert "R9" in out and "generic/resistor" in out and "DNP" in out
    assert main(["show", str(example_path), "--bom", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert {"part": "generic/resistor", "refs": ["R9"]}.items() <= next(
        line for line in data if line["refs"] == ["R9"]
    ).items()


def test_gct_usb4105_pins_match_its_kicad_footprint() -> None:
    """The chosen receptacle's pad numbers equal the KiCad footprint's named pads."""
    import re

    from puffin.kicad.export import find_kicad_cli

    cli = find_kicad_cli()
    if cli is None:
        pytest.skip("KiCad not installed")
    footprints = Path(cli).resolve().parents[1] / "SharedSupport" / "footprints"
    name = "USB_C_Receptacle_GCT_USB4105-xx-A_16P_TopMnt_Horizontal.kicad_mod"
    path = footprints / "Connector_USB.pretty" / name
    if not path.is_file():
        pytest.skip("KiCad footprint library not found next to kicad-cli")
    pads = {p for p in re.findall(r'\(pad "([^"]*)"', path.read_text()) if p}
    part = PartLibrary().get("gct/usb4105-gf-a")
    assert part is not None
    assert {str(n) for pin in part.pins.values() for n in pin.numbers} == pads


def test_esd441_pads_match_ti_land_pattern_footprint() -> None:
    """ESD441 DPY: pad 1 IO, pad 2 GND, on KiCad's Texas_DPY0002A footprint, whose pads are
    0.3 x 0.5 mm at +/-0.35 mm like TI's DPY0002A land pattern."""
    import re

    from puffin.kicad.export import find_kicad_cli

    cli = find_kicad_cli()
    if cli is None:
        pytest.skip("KiCad not installed")
    footprints = Path(cli).resolve().parents[1] / "SharedSupport" / "footprints"
    path = footprints / "Package_SON.pretty" / "Texas_DPY0002A_0.6x1mm_P0.65mm.kicad_mod"
    if not path.is_file():
        pytest.skip("KiCad footprint library not found next to kicad-cli")
    pad = r'\(pad "(\d)" smd roundrect\s*\(at ([\d.\-]+) 0\)\s*\(size ([\d.]+) ([\d.]+)\)'
    pads = re.findall(pad, path.read_text())
    assert sorted(pads) == [("1", "-0.35", "0.3", "0.5"), ("2", "0.35", "0.3", "0.5")]
    part = PartLibrary().get("ti/esd441-dpy")
    assert part is not None
    assert {n: p.numbers for n, p in part.pins.items()} == {"IO": [1], "GND": [2]}


def test_esd441_ratings_carry_their_datasheet_locations(example_path: Path) -> None:
    part = PartLibrary().get("ti/esd441-dpy")
    assert part is not None
    io = part.pin_ratings["IO"]
    assert (io.standoff_v, io.breakdown_min_v) == (5.5, 6.0)
    assert io.characteristics() == {
        "clamp_v": 8.6, "clamp_ipp_a": 6.0, "clamp_waveform": "8/20 us", "ipp_a": 6.0,
        "ppp_w": 45.0, "iec_contact_kv": 30.0, "iec_air_kv": 30.0, "capacitance_pf": 1.0,
        "leakage_max_na": 50.0, "leakage_at_v": 5.5,
    }  # fmt: skip
    assert set(io.characteristics()) <= set(io.cites)
    assert all("p. " in where for where in io.cites.values())
    # on a 5.5 V rail: stand-off equals max_v, so no rating finding at all
    project = Project.load(example_path)
    add(project, "D9", part="ti/esd441-dpy")
    project.batch([{"op": "connect", "net": "USBV", "endpoints": ["D9.IO"]},
                   {"op": "connect", "net": "GND", "endpoints": ["D9.GND"]},
                   {"op": "set_rail", "name": "usb", "nominal_v": 5.0, "max_v": 5.5,
                    "nets": ["USBV"]}])  # fmt: skip
    found = codes(project)
    assert not {"rating", "rating-margin"} & set(found)
    result = project.batch([{"op": "set_rail", "name": "usb", "nominal_v": 5.0, "max_v": 6.5,
                             "nets": ["USBV"]}])  # fmt: skip
    assert not result.ok and result.errors[0].code == "rating"


def test_pin_rating_characteristics_need_citations() -> None:
    from pydantic import ValidationError

    from puffin.library.models import PinRating

    with pytest.raises(ValidationError, match="clamp_v"):
        PinRating(standoff_v=5.5, clamp_v=8.6, cite="Table 1")
    with pytest.raises(ValidationError, match="unknown fields: clamp"):
        PinRating(standoff_v=5.5, cite="Table 1", cites={"clamp": "p. 6"})
    assert PinRating(standoff_v=5.5, clamp_v=8.6, cite="t", cites={"clamp_v": "p. 6"}).clamp_v


def test_protection_pin_ratings(example_path: Path) -> None:
    project = Project.load(example_path)
    add(project, "U9", part="st/usblc6-2sc6")
    project.batch([{"op": "connect", "net": "USBV", "endpoints": ["U9.VBUS"]},
                   {"op": "connect", "net": "GND", "endpoints": ["U9.GND"]}])  # fmt: skip
    assert "rating-margin" not in codes(project)  # no declared rail yet: no check
    project.batch([{"op": "set_rail", "name": "usb", "nominal_v": 5.0, "max_v": 5.25,
                    "nets": ["USBV"]}])  # fmt: skip
    assert "rating-margin" not in codes(project)  # VRM 5.25 V covers it
    project.batch([{"op": "set_rail", "name": "usb", "nominal_v": 5.0, "max_v": 5.5,
                    "nets": ["USBV"]}])  # fmt: skip
    assert codes(project)["rating-margin"] == ["components.U9.VBUS"]
    result = project.batch([{"op": "set_rail", "name": "usb", "nominal_v": 5.0, "max_v": 6.5,
                             "nets": ["USBV"]}])  # fmt: skip
    assert not result.ok and result.errors[0].code == "rating"
    assert "breaks down at 6 V minimum" in result.errors[0].message


def test_pin_ratings_must_name_real_pins() -> None:
    from pydantic import ValidationError

    from puffin.library.models import PartDefinition

    with pytest.raises(ValidationError, match="unknown pins: X"):
        PartDefinition.model_validate(
            {"id": "x/y", "kind": "protection", "pins": {"A": {}},
             "pin_ratings": {"X": {"standoff_v": 5, "cite": "t"}}}
        )  # fmt: skip


def test_unchosen_parts_are_flagged_in_check_and_bom(example_path: Path) -> None:
    project = Project.load(example_path)
    add(project, "D9", part="generic/diode", params={"kind": "tvs"}, footprint="D_SMA")
    add(project, "D10", part="generic/diode", params={"kind": "tvs"}, footprint="D_SMA", dnp=True)
    add(project, "R9", part="generic/resistor", value="10k", footprint="R_0402")
    assert codes(project)["part-unchosen"] == ["components.D9"]  # fitted, no part number
    flags = {line["refs"][0]: line["flags"] for line in bom(project.model, library=project.library)}
    assert flags["D9"] == ["part not chosen"]
    assert flags["D10"] == [] and flags["R9"] == []  # DNP is not ordered; a 10k is orderable
    assert all(line["flags"] == [] for line in bom(project.model))  # no library, no flags
    chosen = {"op": "set_component", "ref": "D9", "part": "generic/diode", "board": "main",
              "value": "SMF5.0A", "params": {"kind": "tvs"}, "footprint": "D_SMA"}  # fmt: skip
    project.batch([chosen])
    assert "part-unchosen" not in codes(project)


def test_cli_bom_shows_the_flag(example_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from puffin.cli.main import main

    project = Project.load(example_path)
    add(project, "D9", part="generic/diode", params={"kind": "tvs"}, footprint="D_SMA")
    project.save()
    assert main(["show", str(example_path), "--bom"]) == 0
    assert "[PART NOT CHOSEN]" in capsys.readouterr().out
