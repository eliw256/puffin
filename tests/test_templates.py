"""M5 step 3: template format, status, verification and instantiation as one proposal."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError
from ruamel.yaml import YAML

from puffin.cli.main import main
from puffin.core import Project
from puffin.kicad.export import find_kicad_cli
from puffin.mcp.service import PuffinService
from puffin.templates.instantiate import TemplateError, allocate, instantiate
from puffin.templates.loader import TemplateLibrary
from puffin.templates.models import TemplateDefinition
from puffin.templates.review import VerifyRefused, verify_template

FIXTURE = Path(__file__).parent / "fixtures" / "templates"
TID = "test/usb-like"
BIND = {"DP": "U1.GPIO20", "DM": "U1.GPIO19", "VBUS": "VBUS", "GND": "GND"}


@pytest.fixture
def root(example_path: Path) -> Path:
    shutil.copytree(FIXTURE, example_path.parent / "templates")
    return example_path.parent


def data() -> dict[str, Any]:
    loaded: dict[str, Any] = YAML(typ="safe").load((FIXTURE / TID / "template.yaml").read_text())
    return loaded


def load(root: Path) -> TemplateDefinition:
    loaded = TemplateLibrary.for_project(root).get(TID)
    assert loaded is not None
    return loaded.definition


# --- format ---------------------------------------------------------------------------------
def test_the_test_template_loads() -> None:
    template = TemplateDefinition.model_validate(data())
    assert template.pending_citations == []
    assert template.status() == ("unverified", "never verified")


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda d: d["components"]["R_PD"].pop("cite"), "component R_PD has no citation"),
        (lambda d: d["components"]["R_PD"].update(cite=["nope"]), "unknown citation 'nope'"),
        (lambda d: d["parameters"]["r"].update(cite=[]), "parameter r has no citation"),
        (lambda d: d["components"]["R_PD"].update(value="{nope}"), "unknown parameter {nope}"),
        (lambda d: d["nets"].pop("DM"), "port DM is not connected"),
        (lambda d: d["nets"]["DM"].append("X.1"), "'X.1' is not LOCAL.PIN"),
        (lambda d: d["parameters"]["r"].update(default="1k"), "default '1k' is not allowed"),
        (lambda d: d["parameters"]["shield"]["option_cite"].update(open=[]),
         "option open has no citation"),
        (lambda d: d["assignments"]["usb_serial_jtag"].update(dp="NOPE"), "unknown port NOPE"),
        (lambda d: d["ports"]["VBUS"].pop("max_v"), "both nominal_v and max_v"),
    ],
)  # fmt: skip
def test_template_rules(mutate: Any, message: str) -> None:
    raw = data()
    mutate(raw)
    with pytest.raises(ValidationError, match=message.replace("{", r"\{").replace("}", r"\}")):
        TemplateDefinition.model_validate(raw)


def test_pending_citations_are_reported() -> None:
    raw = data()
    raw["citations"]["doc-a"]["location"] = "TODO(verify)"
    assert TemplateDefinition.model_validate(raw).pending_citations == ["doc-a"]


def test_content_hash_ignores_review_only() -> None:
    a = TemplateDefinition.model_validate(data())
    raw = data()
    raw["review"] = {"status": "verified", "reviewer": "x"}
    assert TemplateDefinition.model_validate(raw).content_sha256() == a.content_sha256()
    raw["components"]["R_PD"]["footprint"] = "R_0603"
    assert TemplateDefinition.model_validate(raw).content_sha256() != a.content_sha256()


# --- verification ----------------------------------------------------------------------------
def test_verify_signs_off_current_content_and_any_edit_undoes_it(root: Path) -> None:
    loaded = TemplateLibrary.for_project(root).get(TID)
    assert loaded is not None
    digest = verify_template(loaded, "Eli", "checked against doc A", today="2026-11-26")
    text = loaded.path.read_text()
    assert "# Test template: exercises every template feature." in text  # comments survive
    template = load(root)
    assert template.status() == ("verified", "verified by Eli on 2026-11-26")
    assert template.review.content_sha256 == digest
    loaded.path.write_text(text.replace("footprint: R_0402", "footprint: R_0603"))
    assert load(root).status() == ("unverified", "changed since it was verified")


def test_verify_refuses_pending_citations_and_blank_reviewers(root: Path) -> None:
    path = root / "templates" / TID / "template.yaml"
    path.write_text(path.read_text().replace('location: "Table 1"', 'location: "TODO(verify)"'))
    loaded = TemplateLibrary.for_project(root).get(TID)
    assert loaded is not None
    with pytest.raises(VerifyRefused, match="TODO"):
        verify_template(loaded, "Eli")
    with pytest.raises(VerifyRefused, match="reviewer"):
        verify_template(loaded, " ")


def test_a_hand_edited_verified_status_does_not_count(root: Path) -> None:
    path = root / "templates" / TID / "template.yaml"
    path.write_text(path.read_text().replace("  status: unverified", "  status: verified"))
    assert load(root).status()[0] == "unverified"


# --- instantiation ------------------------------------------------------------------------------
def place(project: Project, root: Path, **kw: Any) -> Any:
    args: dict[str, Any] = {"board": "main", "instance": "USB", "bindings": BIND}
    args.update(kw)
    refs = kw.pop("schematic_refs", ("R1", "R2", "R3", "C1", "C2", "C3", "C4", "SW1"))
    args["schematic_refs"] = refs
    return instantiate(load(root), project.model, project.library, **args)


def test_instantiation_is_one_batch_of_ops(root: Path) -> None:
    project = Project.load(root / "puffin.yaml")
    placed = place(project, root)
    refs = {c.local: c.ref for c in placed.components}
    assert refs == {"J": "J1", "R_PD": "R4", "C_RES": "C5"}  # skips the schematic's R1-R3, C1-C4
    ops = placed.ops
    assert ops[0] == {"op": "add_component", "ref": "J1", "part": "generic/connector-1x04",
                      "board": "main", "value": "TEST-CONN", "footprint": "Conn_1x04"}  # fmt: skip
    assert ops[1]["value"] == "5.1k" and ops[1]["params"] == {"tolerance": "1%"}
    assert ops[2]["dnp"] is True
    assert {"op": "set_rail", "name": "vbus", "nominal_v": 5.0, "max_v": 5.5,
            "nets": ["VBUS"]} in ops  # fmt: skip
    connects = {op["net"]: op["endpoints"] for op in ops if op["op"] == "connect"}
    assert connects == {
        "VBUS": ["J1.1"],
        "GND": ["R4.2", "C5.2", "J1.4"],
        "USB_DP": ["J1.2", "C5.1", "U1.GPIO20"],
        "USB_DM": ["J1.3", "U1.GPIO19"],
        "USB_SENSE": ["R4.1"],
    }
    assigns = [op for op in ops if op["op"] == "assign_pin"]
    assert [(a["signal"], a["pin"]) for a in assigns] == [("dp", "GPIO20"), ("dm", "GPIO19")]
    instance = ops[-1]
    assert instance["op"] == "add_instance" and instance["components"] == refs
    assert instance["review"] == "unverified"
    assert instance["bindings"] == {"VBUS": "VBUS", "GND": "GND", "DP": "U1.GPIO20",
                                    "DM": "U1.GPIO19"}  # fmt: skip
    # deterministic, and valid as one batch
    assert place(project, root).ops == ops
    result = project.batch(ops, dry_run=True)
    assert result.ok, result.errors


def test_parameters_and_conditions(root: Path) -> None:
    project = Project.load(root / "puffin.yaml")
    placed = place(project, root, params={"r": "10k", "reserve": "false", "shield": "open"})
    by_local = {c.local: c for c in placed.components}
    assert by_local["R_PD"].value == "10k" and by_local["C_RES"].dnp is False
    gnd = next(op for op in placed.ops if op.get("net") == "GND")
    assert "J1.4" not in gnd["endpoints"]  # shield left open
    cites = {c["id"]: c["used_by"] for c in placed.citations()}
    assert "shield-open" in cites and "shield-gnd" not in cites


@pytest.mark.parametrize(
    ("kw", "code"),
    [
        ({"bindings": {**BIND, "DP": "U1.GPIO4"}}, "template-function"),
        ({"bindings": {k: v for k, v in BIND.items() if k != "GND"}}, "template-port-unbound"),
        ({"bindings": {**BIND, "DP": "IMU_CS"}}, "template-bad-binding"),
        ({"bindings": {**BIND, "XX": "GND"}}, "template-bad-binding"),
        ({"params": {"r": "1k"}}, "template-bad-param"),
        ({"params": {"nope": "1"}}, "template-bad-param"),
        ({"instance": "usb"}, "template-name"),
        ({"board": "nope"}, "template-bad-binding"),
    ],
)  # fmt: skip
def test_instantiation_errors(root: Path, kw: dict[str, Any], code: str) -> None:
    project = Project.load(root / "puffin.yaml")
    with pytest.raises(TemplateError) as caught:
        place(project, root, **kw)
    assert code in {issue.code for issue in caught.value.issues}


def test_same_component_rule(root: Path) -> None:
    project = Project.load(root / "puffin.yaml")
    with pytest.raises(TemplateError) as caught:
        place(project, root, bindings={**BIND, "DM": "U2.GPIO19"})
    assert [i.code for i in caught.value.issues] == ["template-rule"]


def test_pending_citations_block_instantiation(root: Path) -> None:
    path = root / "templates" / TID / "template.yaml"
    path.write_text(path.read_text().replace('location: "Table 1"', 'location: "TODO(verify)"'))
    project = Project.load(root / "puffin.yaml")
    with pytest.raises(TemplateError) as caught:
        place(project, root)
    assert [i.code for i in caught.value.issues] == ["template-uncited"]


def test_allocate() -> None:
    assert allocate("R", {"R1", "R3"}) == "R2"
    assert allocate("J", set()) == "J1"


# --- the service: one proposal, live status, undo -------------------------------------------
def test_propose_apply_and_undo(root: Path) -> None:
    service = PuffinService(root / "puffin.yaml")
    proposal = service.propose_template(TID, "main", "USB", BIND)
    assert proposal["ok"], proposal
    codes = {w["code"] for w in proposal["warnings"]}
    assert "template-unverified" in codes
    info = proposal["template"]
    assert info["status"] == "unverified" and len(info["citations"]) == 3
    assert [line["refs"] for line in proposal["bom"]] == [["C5"], ["J1"], ["R4"]]
    before = (root / "puffin.yaml").read_bytes()
    service.apply_edit(proposal["proposal_id"])
    model = Project.load(root / "puffin.yaml").model
    assert model.instances["USB"].components == {"J": "J1", "R_PD": "R4", "C_RES": "C5"}
    assert model.assignments["U1"]["usb_serial_jtag"] == {"dp": "GPIO20", "dm": "GPIO19"}
    assert "template-unverified" in {i["code"] for i in service.check()["issues"]}
    undo = service.propose_undo()
    assert undo["ok"], undo
    service.apply_edit(undo["proposal_id"])
    assert Project.load(root / "puffin.yaml").model == Project(root / "puffin.yaml", before).model


def test_verified_templates_clear_the_warning_and_changes_are_noticed(root: Path) -> None:
    loaded = TemplateLibrary.for_project(root).get(TID)
    assert loaded is not None
    verify_template(loaded, "Eli")
    service = PuffinService(root / "puffin.yaml")
    proposal = service.propose_template(TID, "main", "USB", BIND)
    assert "template-unverified" not in {w["code"] for w in proposal["warnings"]}
    service.apply_edit(proposal["proposal_id"])
    assert not {"template-unverified", "template-changed"} & {
        i["code"] for i in service.check()["issues"]
    }
    loaded.path.write_text(loaded.path.read_text().replace("value: TEST-CONN", "value: OTHER"))
    codes = {i["code"] for i in PuffinService(root / "puffin.yaml").check()["issues"]}
    assert "template-changed" in codes


def test_an_instance_part_cannot_be_removed_while_the_record_names_it(root: Path) -> None:
    service = PuffinService(root / "puffin.yaml")
    service.apply_edit(service.propose_template(TID, "main", "USB", BIND)["proposal_id"])
    project = Project.load(root / "puffin.yaml")
    result = project.batch([{"op": "disconnect", "net": "USB_SENSE", "endpoints": ["R4.1"]},
                            {"op": "disconnect", "net": "GND", "endpoints": ["R4.2"]},
                            {"op": "remove_component", "ref": "R4"}])  # fmt: skip
    assert not result.ok and "instances.USB.components.R_PD" in result.errors[0].hint


def test_template_errors_come_back_as_a_refused_proposal(root: Path) -> None:
    result = PuffinService(root / "puffin.yaml").propose_template(TID, "main", "USB", {})
    assert not result["ok"] and result["proposal_id"] is None
    assert {e["code"] for e in result["errors"]} == {"template-port-unbound"}


# --- cli -------------------------------------------------------------------------------------
def test_cli(root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = str(root)
    assert main(["template", "list", "--path", path]) == 0
    assert "test/usb-like v1  UNVERIFIED  USB-like test block" in capsys.readouterr().out
    assert main(["template", "show", TID, "--path", path]) == 0
    out = capsys.readouterr().out
    assert "R_PD: generic/resistor {r}  (cites doc-a)" in out and "doc-a: Test Spec A rev 1" in out
    args = ["template", "add", TID, "--path", path, "--board", "main", "--instance", "USB"]
    binds = [f"--bind={k}={v}" for k, v in BIND.items()]
    assert main([*args, *binds, "--dry-run"]) == 0
    assert "J1 (J) generic/connector-1x04 TEST-CONN" in capsys.readouterr().out
    assert main([*args, *binds, "--param", "r=10k", "--yes", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["applied"] and payload["proposal"]["template"]["params"]["r"] == "10k"
    assert main(["template", "verify", TID, "--path", path, "--reviewer", "Eli"]) == 0
    assert "verified by Eli" in capsys.readouterr().out
    assert main(["check", path]) == 0
    assert "template-unverified" not in capsys.readouterr().out


def test_cli_works_outside_a_project_on_the_bundled_templates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """`template list/show/verify` with no puffin.yaml in the current folder use Puffin's bundled
    templates: Eli verifies the USB-C template from the repository root. The bundled folder is
    a scratch copy here, so no real template is touched."""
    import puffin.templates.loader as loader

    bundled = tmp_path / "bundled"
    shutil.copytree(FIXTURE, bundled)
    monkeypatch.setattr(loader, "bundled_templates_dir", lambda: bundled)
    elsewhere = tmp_path / "repo-root"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    assert main(["template", "list"]) == 0
    assert "test/usb-like v1  UNVERIFIED" in capsys.readouterr().out
    assert main(["template", "show", TID]) == 0
    assert "status: unverified" in capsys.readouterr().out
    assert main(["template", "verify", TID, "--reviewer", "Eli"]) == 0
    assert "verified by Eli" in capsys.readouterr().out
    assert "status: verified" in (bundled / TID / "template.yaml").read_text()
    # an explicit --path that isn't a project is still an error
    assert main(["template", "list", "--path", str(elsewhere)]) == 2
    assert "puffin.yaml" in capsys.readouterr().err


# --- the bundled USB-C template (under review) ----------------------------------------------
USB = "puffin/usb-c-sink-usb2"
USB_BIND = {"DP": "U1.GPIO20", "DM": "U1.GPIO19", "VBUS": "VBUS", "GND": "GND", "VDD": "+3V3"}


def test_usb_template_is_verified_by_eli_for_its_current_content() -> None:
    """Eli verified the USB-C template on 2026-11-29. The status holds only while the content
    (layout included) still matches the hash he signed off."""
    loaded = TemplateLibrary().get(USB)
    assert loaded is not None
    template = loaded.definition
    assert template.status() == ("verified", "verified by Eli on 2026-11-29")
    assert template.review.content_sha256 == template.content_sha256()
    assert template.pending_citations == []
    assert loaded.layout_checked or find_kicad_cli() is None


def test_pending_citations_block_only_the_options_that_use_them(root: Path) -> None:
    """A pending citation used only by an option not chosen doesn't block instantiation."""
    path = root / "templates" / TID / "template.yaml"
    text = path.read_text()
    old = 'shield-open: {document: "Test Guide B", location: "Section 4.2"}'
    assert old in text
    path.write_text(text.replace(old, old.replace("Section 4.2", "TODO(verify)")))
    template = load(root)
    assert template.pending_citations == ["shield-open"]
    assert template.pending_citations_for({"shield": "gnd"}) == []
    assert template.pending_citations_for({"shield": "open"}) == ["shield-open"]
    project = Project.load(root / "puffin.yaml")
    place(project, root)  # default shield: gnd
    with pytest.raises(TemplateError) as caught:
        place(project, root, params={"shield": "open"})
    assert [i.code for i in caught.value.issues] == ["template-uncited"]


def test_usb_template_proposes_as_one_verified_proposal(example_path: Path) -> None:
    result = PuffinService(example_path).propose_template(USB, "main", "USB", USB_BIND)
    assert result["ok"], result
    assert "template-unverified" not in {w["code"] for w in result["warnings"]}
    assert result["template"]["status"] == "verified"


def test_usb_template_structure_forms_a_valid_batch(example_path: Path) -> None:
    """The full block on the fixture: refs, nets, reserved parts, one valid batch."""
    project = Project.load(example_path)
    loaded = TemplateLibrary().get(USB)
    assert loaded is not None
    placed = instantiate(
        loaded.definition, project.model, project.library, board="main", instance="USB",
        bindings=USB_BIND,
        schematic_refs=("R1", "R2", "R3", "C1", "C2", "C3", "C4", "SW1"),
    )  # fmt: skip
    refs = {c.local: c.ref for c in placed.components}
    assert refs == {"J": "J1", "R_CC1": "R4", "R_CC2": "R5", "U_ESD": "U4", "R_DP": "R6",
                    "R_DM": "R7", "C_DP": "C5", "C_DM": "C6", "C_VBUS": "C7", "D_VBUS": "D1",
                    "R_PU": "R8"}  # fmt: skip
    assert placed.nets["USB_DP"] == ["R6.2", "C5.1", "R8.1", "U1.GPIO20"]
    assert placed.nets["VBUS"] == ["J1.VBUS", "U4.VBUS", "C7.1", "D1.IO"]
    assert "D1.GND" in placed.nets["GND"]
    d1 = next(c for c in placed.components if c.ref == "D1")
    assert (d1.part, d1.value, d1.footprint) == (
        "ti/esd441-dpy",
        "ESD441DPYR",
        "Package_SON:Texas_DPY0002A_0.6x1mm_P0.65mm",
    )
    assert placed.nets["+3V3"] == ["R8.2"]
    assert placed.nets["USB_DP_CONN"] == ["J1.DP", "U4.IO1", "R6.1"]
    j1 = next(c for c in placed.components if c.ref == "J1")
    assert (j1.part, j1.value) == ("gct/usb4105-gf-a", "USB4105-GF-A")
    assert "J1.SHIELD" in placed.nets["GND"]
    assert {c.ref for c in placed.components if c.dnp} == {"C5", "C6", "R8"}
    c7 = next(c for c in placed.components if c.ref == "C7")
    assert (c7.value, c7.params) == ("22u", {"voltage": "16V", "dielectric": "X5R"})
    result = project.batch(placed.ops, dry_run=True)
    assert result.ok, result.errors


def test_usb_rd_tolerance_must_meet_the_spec_level(example_path: Path) -> None:
    project = Project.load(example_path)
    loaded = TemplateLibrary().get(USB)
    assert loaded is not None
    kw: dict[str, Any] = {"board": "main", "instance": "USB", "bindings": USB_BIND}
    with pytest.raises(TemplateError) as caught:
        instantiate(loaded.definition, project.model, project.library, **kw,
                    params={"rd_part_tolerance": "15%"})  # fmt: skip
    problems = [(i.code, i.where) for i in caught.value.issues]
    assert problems == [("template-constraint", "components.R_CC1"),
                        ("template-constraint", "components.R_CC2")]  # fmt: skip
    assert "above the limit of 10% (typec-rd)" in caught.value.issues[0].message
    # 15% parts meet the looser 20% requirement level
    instantiate(loaded.definition, project.model, project.library, **kw,
                params={"rd_part_tolerance": "15%", "rd_tolerance": "20%"})  # fmt: skip


def test_usb_constraints_are_checked_after_placement(example_path: Path) -> None:
    service = PuffinService(example_path)
    proposal = service.propose_template(USB, "main", "USB", USB_BIND)
    assert proposal["ok"], proposal
    service.apply_edit(proposal["proposal_id"])
    project = PuffinService(example_path).project()  # with the template checker
    r4 = project.model.components["R4"]
    result = project.batch([{"op": "set_component", "ref": "R4", "part": r4.part, "board": r4.board,
                             "value": r4.value, "params": {"tolerance": "20%"}}])  # fmt: skip
    assert not result.ok
    assert [(e.code, e.where) for e in result.errors] == [("template-constraint", "components.R4")]


def test_usb_vbus_esd_is_a_chosen_part_that_meets_vsafe5v(example_path: Path) -> None:
    """D1 is the ESD441: a real part (nothing flagged as not chosen) whose 5.5 V stand-off meets
    vSafe5V max (5.5 V) with no rating finding; only U4's VBUS pin keeps its rating-margin."""
    proposal = PuffinService(example_path).propose_template(USB, "main", "USB", USB_BIND)
    assert proposal["ok"], proposal
    esd = next(line for line in proposal["bom"] if "D1" in line["refs"])
    assert esd["flags"] == []
    found = {(w["code"], w["where"]) for w in proposal["warnings"]}
    assert not any(code.startswith("part-unchosen") for code, _ in found)
    assert not any(where.startswith("components.D1") for _, where in found)
    assert ("rating-margin", "components.U4.VBUS") in found
