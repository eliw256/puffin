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


# --- the bundled USB-C template (under review) ----------------------------------------------
USB = "puffin/usb-c-sink-usb2"
USB_BIND = {"DP": "U1.GPIO20", "DM": "U1.GPIO19", "VBUS": "VBUS", "GND": "GND"}


def test_usb_template_loads_unverified_with_its_pending_citations() -> None:
    loaded = TemplateLibrary().get(USB)
    assert loaded is not None
    template = loaded.definition
    assert template.status() == ("unverified", "never verified")
    assert "typec-rd" in template.pending_citations and "usblc6-app" in template.pending_citations
    assert "esp-usb" not in template.pending_citations


def test_usb_template_is_refused_until_cited(example_path: Path) -> None:
    result = PuffinService(example_path).propose_template(USB, "main", "USB", USB_BIND)
    assert not result["ok"]
    errors = [(e["code"], e["where"]) for e in result["errors"]]
    assert errors == [("template-uncited", USB), ("template-bad-param", "params.rd_tolerance"),
                      ("template-bad-param", "params.line_c")]  # fmt: skip


def test_usb_template_structure_forms_a_valid_batch(example_path: Path) -> None:
    """Structure only: placeholder values stand in for the TODO(verify) ones."""
    project = Project.load(example_path)
    loaded = TemplateLibrary().get(USB)
    assert loaded is not None
    placed = instantiate(
        loaded.definition, project.model, project.library, board="main", instance="USB",
        bindings=USB_BIND, params={"rd_tolerance": "1%", "line_c": "1p"},
        schematic_refs=("R1", "R2", "R3", "C1", "C2", "C3", "C4", "SW1"), allow_pending=True,
    )  # fmt: skip
    refs = {c.local: c.ref for c in placed.components}
    assert refs == {"J": "J1", "R_CC1": "R4", "R_CC2": "R5", "U_ESD": "U4", "R_DP": "R6",
                    "R_DM": "R7", "C_DP": "C5", "C_DM": "C6", "C_VBUS": "C7"}  # fmt: skip
    assert placed.nets["USB_DP"] == ["R6.2", "C5.1", "U1.GPIO20"]
    assert placed.nets["USB_DP_CONN"] == ["J1.DP", "U4.IO1", "R6.1"]
    assert "J1.SHIELD" in placed.nets["GND"]
    assert {c.ref for c in placed.components if c.dnp} == {"C5", "C6"}
    result = project.batch(placed.ops, dry_run=True)
    assert result.ok, result.errors
