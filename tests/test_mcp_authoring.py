"""M5 Run A: the authoring MCP tools (docs/M5_PLAN.md), through the in-memory MCP client."""

from __future__ import annotations

import shutil
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from mcp import Client

from puffin.cli.main import main
from puffin.kicad.export import find_kicad_cli
from puffin.mcp.server import build_server
from puffin.mcp.service import PuffinService
from tests.test_mcp import call, error_code, ok

pytestmark = pytest.mark.anyio
needs_kicad = pytest.mark.skipif(find_kicad_cli() is None, reason="kicad-cli not installed")
USB = "puffin/usb-c-sink-usb2"
BIND = {"VBUS": "VBUS", "GND": "GND", "DP": "U1.GPIO20", "DM": "U1.GPIO19", "VDD": "+3V3"}
SCH = "hw/robot/robot.kicad_sch"
CITE = "SRC-puffin/usb-c-sink-usb2#esp-power"


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
async def client(example_path: Path) -> AsyncIterator[Client]:
    async with Client(build_server(example_path)) as connected:
        yield connected


async def test_no_tool_verifies_confirms_restores_or_approves(client: Client) -> None:
    names = {t.name for t in (await client.list_tools()).tools}
    for forbidden in ("verify", "confirm", "restore", "approve", "sign"):
        assert not [n for n in names if forbidden in n], forbidden


async def test_list_and_get_templates(client: Client) -> None:
    listed = await ok(client, "list_templates", status="verified")
    entry = next(e for e in listed["templates"] if e["id"] == USB)
    assert entry["status"] == "verified" and "Eli" in entry["status_reason"]
    assert entry["library_id"] == f"TPL-{USB}" and "DP" in entry["ports"]
    assert (await ok(client, "list_templates", query="nothing-like-this"))["templates"] == []
    detail = await ok(client, "get_template", id=USB)
    assert detail["citation_ids"]["pd-vsafe5v"] == f"SRC-{USB}#pd-vsafe5v"
    assert detail["definition"]["components"]["D_VBUS"]["part"] == "ti/esd441-dpy"


async def test_list_parts_and_get_part(client: Client) -> None:
    parts = await ok(client, "list_parts", kind="protection")
    ids = {p["id"] for p in parts["parts"]}
    assert {"ti/esd441-dpy", "st/usblc6-2sc6"} <= ids
    esd = next(p for p in parts["parts"] if p["id"] == "ti/esd441-dpy")
    assert esd["pin_ratings"] == ["IO"] and esd["library_id"] == "PRT-ti/esd441-dpy"
    part = await ok(client, "get_part", part="ti/esd441-dpy")
    assert part["library_id"] == "PRT-ti/esd441-dpy"
    assert part["part"]["pin_ratings"]["IO"]["standoff_v"] == 5.5


async def test_illegal_binding_names_the_port_and_rule(client: Client) -> None:
    bad = {**BIND, "DP": "U1.GPIO4"}
    data, _ = await call(client, "propose_template", template=USB, board="main",
                         instance="USB", bindings=bad)  # fmt: skip
    assert not data["ok"] and data["proposal_id"] is None
    text = " ".join(e["message"] for e in data["errors"])
    assert "DP" in text and "usb_serial_jtag.dp" in text


async def test_agent_additions_need_a_reason_and_resolving_citations(client: Client) -> None:
    base = {"op": "add_component", "ref": "R20", "part": "generic/resistor", "board": "main",
            "value": "10k", "footprint": "Resistor_SMD:R_0402_1005Metric"}  # fmt: skip
    assert await error_code(client, "propose_edit", ops=[base]) == "addition-uncited"
    fake = {**base, "rationale": "pull-up", "cites": ["SRC-made-up"]}
    assert await error_code(client, "propose_edit", ops=[fake]) == "addition-uncited"
    good = {**base, "rationale": "EN pull-up per the guideline", "cites": [CITE]}
    result = await ok(client, "propose_edit", ops=[good])
    [flag] = [w for w in result["warnings"] if w["code"] == "unverified-addition"]
    assert "EN pull-up" in flag["message"] and CITE in flag["message"]
    assert "rationale" not in result["diff"]  # the reason lives in the proposal, not the graph


async def test_the_ui_path_is_not_flagged(example_path: Path) -> None:
    """The engineer's own edits (the UI and CLI) don't need citations (PROTOCOL.md §7)."""
    op = {"op": "add_component", "ref": "R20", "part": "generic/resistor", "board": "main",
          "value": "10k", "footprint": "Resistor_SMD:R_0402_1005Metric"}  # fmt: skip
    result = PuffinService(example_path).propose_edit([op])
    assert result["ok"] and "unverified-addition" not in {w["code"] for w in result["warnings"]}


@needs_kicad
async def test_propose_template_over_mcp_matches_the_cli(
    client: Client, example_path: Path, tmp_path: Path
) -> None:
    """The MCP path and `puffin template add` write the same puffin.yaml and schematic bytes."""
    other = tmp_path / "cli-copy"
    shutil.copytree(example_path.parent, other)
    proposal = await ok(client, "propose_template", template=USB, board="main", instance="USB",
                        bindings=BIND, writeback=True)  # fmt: skip
    assert proposal["template"]["citation_ids"]["typec-rd"] == f"SRC-{USB}#typec-rd"
    assert (example_path.parent / proposal["render"]["png"]).is_file()
    [plan] = proposal["writeback"]
    assert plan["verified"] and not [f for f in plan["lint"] if f["severity"] == "error"]
    lint = await ok(client, "lint_layout", proposal_id=proposal["proposal_id"])
    assert lint["schematics"][0]["schematic"] == SCH
    rendered = await ok(client, "render_schematic", proposal_id=proposal["proposal_id"])
    assert rendered["png"].endswith(".png") and rendered["region"]
    await ok(client, "apply_edit", proposal_id=proposal["proposal_id"])
    binds = [f"--bind={k}={v}" for k, v in BIND.items()]
    args = ["template", "add", USB, "--board", "main", "--instance", "USB", "--path",
            str(other), "--writeback", "--yes", *binds]  # fmt: skip
    assert main(args) == 0
    for rel in ("puffin.yaml", SCH):
        assert (example_path.parent / rel).read_bytes() == (other / rel).read_bytes(), rel


@needs_kicad
async def test_place_moves_only_new_items(client: Client, example_path: Path) -> None:
    """After a pending write-back, a whole instance can move; an existing part can't, nor a
    part wired to others in its block; lint and kicad-cli check every move."""
    proposal = await ok(client, "propose_template", template=USB, board="main", instance="USB",
                        bindings=BIND, writeback=True)  # fmt: skip
    await ok(client, "apply_edit", proposal_id=proposal["proposal_id"])
    pending = await ok(client, "lint_layout")
    assert pending["schematics"][0]["pending"] is True
    moved = await ok(client, "propose_edit",
                     ops=[{"op": "place", "instance": "USB", "dx": 0, "dy": 12.7}])  # fmt: skip
    [plan] = moved["writeback"]
    assert plan["verified"]
    [note] = [w["message"] for w in moved["warnings"] if w["code"] == "kicad-writeback"]
    assert "instance USB moved by (0, 12.7) mm with its wiring" in note
    before = (example_path.parent / SCH).read_text()
    await ok(client, "apply_edit", proposal_id=moved["proposal_id"])
    after = (example_path.parent / SCH).read_text()
    assert before != after
    existing, _ = await call(client, "propose_edit",
                             ops=[{"op": "place", "ref": "U1", "dx": 2.54, "dy": 0}])  # fmt: skip
    assert not existing["ok"] and "existed before the pending write-back" in str(existing)
    wired, _ = await call(client, "propose_edit",
                          ops=[{"op": "place", "ref": "R6", "dx": 2.54, "dy": 0}])  # fmt: skip
    assert not wired["ok"] and "is wired to" in str(wired)
    nudge = [{"op": "place", "instance": "USB", "dx": 1, "dy": 0}]
    off_grid, _ = await call(client, "propose_edit", ops=nudge)
    assert not off_grid["ok"] and "multiples of 1.27" in str(off_grid)


@needs_kicad
async def test_an_agent_addition_with_writeback_and_a_single_part_place(
    client: Client, example_path: Path
) -> None:
    """A cited addition goes through the additions writer; afterwards that part alone (with its
    own markers) can move."""
    op = {"op": "add_component", "ref": "R20", "part": "generic/resistor", "board": "main",
          "value": "10k", "footprint": "Resistor_SMD:R_0402_1005Metric",
          "rationale": "spare pull-up for bring-up", "cites": [CITE]}  # fmt: skip
    proposal = await ok(client, "propose_edit", ops=[op], writeback=True)
    [plan] = proposal["writeback"]
    assert plan["verified"]
    assert "unverified-addition" in {w["code"] for w in proposal["warnings"]}
    await ok(client, "apply_edit", proposal_id=proposal["proposal_id"])
    moved = await ok(client, "propose_edit",
                     ops=[{"op": "place", "ref": "R20", "dx": -5.08, "dy": 2.54}])  # fmt: skip
    [note] = [w["message"] for w in moved["warnings"] if w["code"] == "kicad-writeback"]
    assert "R20 moved by (-5.08, 2.54) mm" in note
    await ok(client, "apply_edit", proposal_id=moved["proposal_id"])
