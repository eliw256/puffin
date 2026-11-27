"""Read-only views of the project graph shared by the CLI and the MCP server."""

from __future__ import annotations

import re
from typing import Any

from puffin.core.models import ProjectModel, split_endpoint
from puffin.core.validate import part_unchosen
from puffin.library import PartLibrary, PartLoadError


def board_view(model: ProjectModel, board: str | None) -> dict[str, Any]:
    """The project as plain data, optionally limited to one board (`puffin show --json`)."""
    if board is None:
        return _plain(model)
    refs = {ref for ref, item in model.components.items() if item.board == board}
    data = _plain(model)
    data["boards"] = {board: data["boards"][board]}
    data["components"] = {k: v for k, v in data["components"].items() if k in refs}
    data["nets"] = {
        net: endpoints
        for net, endpoints in data["nets"].items()
        if any(split_endpoint(endpoint)[0] in refs for endpoint in endpoints)
    }
    data["assignments"] = {k: v for k, v in data["assignments"].items() if k in refs}
    data["overrides"] = [o for o in data["overrides"] if split_endpoint(o["pin"])[0] in refs]
    data["constraints"] = [c for c in data["constraints"] if c["net"] in data["nets"]]
    data["intent"] = {k: v for k, v in data["intent"].items() if k in refs}
    return data


def _plain(model: ProjectModel) -> dict[str, Any]:
    """The model as data without defaults nobody wrote (empty params, dnp false, no rails)."""
    data = model.model_dump(exclude_none=True)
    for item in data["components"].values():
        if not item.get("params"):
            item.pop("params", None)
        if not item.get("dnp"):
            item.pop("dnp", None)
    for key in ("rails", "instances"):
        if not data[key]:
            data.pop(key)
    if data["settings"] == {"adopt_passives": False}:
        data.pop("settings")
    return data


def _natural(ref: str) -> tuple[str, int, str]:
    match = re.match(r"^([A-Za-z_]*)(\d*)(.*)$", ref)
    assert match is not None  # the pattern matches every string
    head, number, tail = match.groups()
    return head, int(number) if number else -1, tail


def bom(
    model: ProjectModel, board: str | None = None, library: PartLibrary | None = None
) -> list[dict[str, Any]]:
    """Bill of materials from the graph: one line per identical (part, value, params,
    footprint, dnp), with its refs in natural order. No sourcing or pricing (spec §3)."""
    lines: dict[tuple[Any, ...], dict[str, Any]] = {}
    for ref, item in model.components.items():
        if board is not None and item.board != board:
            continue
        params = dict(sorted(item.params.items()))
        key = (item.part, str(item.value), tuple(params.items()), item.footprint, item.dnp)
        line = lines.setdefault(
            key,
            {
                "part": item.part,
                "value": item.value,
                "params": params,
                "footprint": item.footprint,
                "dnp": item.dnp,
                "refs": [],
            },
        )
        line["refs"].append(ref)
    result = []
    for line in lines.values():
        line["refs"].sort(key=_natural)
        line["quantity"] = len(line["refs"])
        line["flags"] = []
        if library is not None:
            try:
                part = library.get(line["part"])
            except PartLoadError:
                part = None
            if part is not None and part_unchosen(part, line["value"], line["dnp"]):
                line["flags"].append("part not chosen")
        result.append(line)
    result.sort(key=lambda line: (line["part"], str(line["value"]), _natural(line["refs"][0])))
    return result
