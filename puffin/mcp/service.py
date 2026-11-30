"""Tool logic for the MCP server, independent of the protocol (docs/M3_MCP.md).

Every public method returns a JSON-ready dict with `"ok"` at the top, or raises `ToolError`
when the request cannot be carried out (the server turns that into an `isError` result).
"""

from __future__ import annotations

import difflib
import hashlib
import json
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from puffin.core import EditResult, Issue, Op, Project, ProjectLoadError, Severity, sort_issues
from puffin.core.fsio import atomic_write
from puffin.core.models import ProjectModel, split_endpoint
from puffin.core.scope import KICAD_OVERWRITE, schematics
from puffin.core.views import board_view, bom
from puffin.generators import check_generation, generate
from puffin.generators.writer import apply_writes, plan_writes
from puffin.kicad import NetlistError, checkpoint, read_netlist
from puffin.kicad.additions import plan_additions
from puffin.kicad.changes import build_changes
from puffin.kicad.export import KiCadCliError, export_netlist
from puffin.kicad.fields import plan_fields
from puffin.kicad.lint import lint
from puffin.kicad.mapping import map_pin
from puffin.kicad.netlist import Node
from puffin.kicad.place import Move, plan_place
from puffin.kicad.schematic import SchematicError, read_schematic, symbol_graphics
from puffin.kicad.state import drift_issues, record_sync, schematic_hash
from puffin.kicad.writeback import WritebackPlan, lock_file, plan_writeback
from puffin.library import PartDefinition, PartLoadError
from puffin.mcp.blocks import block_view
from puffin.mcp.docs import DocIndex, PathEscape, inside
from puffin.mcp.symbols import generated_symbol
from puffin.mcp.targets import issue_target
from puffin.templates.checks import template_checker
from puffin.templates.instantiate import TemplateError, instantiate
from puffin.templates.loader import LoadedTemplate, TemplateLibrary, TemplateLoadError
from puffin.templates.models import TemplateDefinition

PUFFIN_API = 1
HISTORY_PATH = Path(".puffin") / "history.jsonl"
MAX_PROPOSALS = 64

MCP_CODES: dict[str, Severity] = {
    "internal-error": Severity.ERROR,
    "invalid-argument": Severity.ERROR,
    "invalid-library": Severity.ERROR,
    "invalid-template": Severity.ERROR,
    "addition-uncited": Severity.ERROR,
    "kicad-cli-failed": Severity.ERROR,
    "not-found": Severity.ERROR,
    "output-blocked": Severity.ERROR,
    "path-escape": Severity.ERROR,
    "project-unreadable": Severity.ERROR,
    "proposal-unknown": Severity.ERROR,
    "stale-proposal": Severity.ERROR,
    "writeback-unavailable": Severity.ERROR,
}


_FAMILY_PREFIXES = (("spi", "spi"), ("i2c", "i2c"), ("uart", "uart"), ("adc", "adc"),
                    ("usb", "usb"), ("jtag", "usb"), ("gpio", "gpio"))  # fmt: skip


def pin_family(
    assignments: list[dict[str, str]],
    rail: str | None,
    is_power: bool,
    *,
    connected: bool,
    is_mcu: bool,
    functions: list[str],
) -> str:
    """What a pin does in this design, for colour coding.

    - assigned: the first assignment's peripheral family;
    - power/ground: from the pin's rail;
    - connected, no assignment: a non-MCU part's pin takes its family from its own functions
      (an IMU's `spi.sck` is SPI); an MCU pin is `connected` (on a net, no role assigned);
    - otherwise `unused` (on no net).
    """

    def by_prefix(name: str) -> str | None:
        return next((f for prefix, f in _FAMILY_PREFIXES if name.startswith(prefix)), None)

    if assignments:
        return by_prefix(assignments[0]["peripheral"]) or "gpio"
    if rail == "gnd":
        return "ground"
    if rail or is_power:
        return "power"
    if not connected:
        return "unused"
    if not is_mcu:
        for function in functions:
            family = by_prefix(function)
            if family:
                return family
    return "connected"


class ToolError(Exception):
    """The request could not be carried out. Carries one structured issue."""

    def __init__(self, code: str, where: str, message: str, hint: str) -> None:
        super().__init__(message)
        self.issue = Issue(MCP_CODES[code], code, where, message, hint)


def list_templates(library: TemplateLibrary) -> dict[str, Any]:
    """Every template in `library` with its status; a broken one reports its load error."""
    entries = []
    for template_id in library.ids():
        try:
            loaded = library.get(template_id)
        except TemplateLoadError as exc:
            entries.append({"id": template_id, "error": str(exc)})
            continue
        assert loaded is not None
        entries.append(_template_summary(loaded.definition))
    return {"ok": True, "templates": entries}


def template_detail(template: TemplateDefinition) -> dict[str, Any]:
    return {
        "ok": True,
        **_template_summary(template),
        "definition": template.model_dump(mode="json", by_alias=True, exclude_none=True),
    }


def _template_summary(template: TemplateDefinition) -> dict[str, Any]:
    status, why = template.status()
    return {
        "id": template.id,
        "version": template.version,
        "title": template.title,
        "summary": template.summary,
        "status": status,
        "status_reason": why,
        "pending_citations": template.pending_citations,
        "ports": {
            name: port.model_dump(exclude_none=True) for name, port in template.ports.items()
        },
        "parameters": {
            name: param.model_dump(exclude_none=True) for name, param in template.parameters.items()
        },
    }


def _after_model(project: Project, ops: list[dict[str, Any]]) -> ProjectModel:
    clone = Project(project.path, project.dumps(), project.library)
    clone.batch(ops)
    return clone.model


def issues_json(issues: list[Issue]) -> list[dict[str, str]]:
    return [issue.to_dict() for issue in issues]


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@dataclass
class Proposal:
    proposal_id: str
    kind: str  # "edit" | "import"
    ops: list[dict[str, Any]]
    base_sha256: str
    summary: list[str]
    schematic_hashes: dict[str, str | None] = field(default_factory=dict)
    writeback: list[WritebackPlan] = field(default_factory=list)


class PuffinService:
    """One project, reloaded whenever `puffin.yaml` changes on disk."""

    def __init__(self, path: Path) -> None:
        self.path = path / "puffin.yaml" if path.is_dir() else path
        self.root = self.path.parent
        self._project: Project | None = None
        self._loaded_sha: str | None = None
        self.proposals: dict[str, Proposal] = {}

    # --- loading ------------------------------------------------------------------------

    def project(self) -> Project:
        try:
            source = self.path.read_bytes()
        except OSError as exc:
            raise ToolError(
                "project-unreadable",
                str(self.path),
                f"cannot read {self.path}: {exc}",
                "check the path passed to `puffin mcp`",
            ) from exc
        digest = sha256(source)
        if self._project is None or digest != self._loaded_sha:
            try:
                self._project = Project(self.path, source, checkers=self._checkers())
            except ProjectLoadError as exc:
                raise ToolError(
                    "project-unreadable", self.path.name, str(exc), "fix puffin.yaml"
                ) from exc
            self._loaded_sha = digest
        return self._project

    def _part(self, part_id: str) -> PartDefinition:
        project = self.project()
        for root in project.library.roots:
            candidate = root / f"{part_id}.yaml"
            if candidate.exists() and not inside(candidate, root):
                raise ToolError(
                    "path-escape",
                    part_id,
                    f"part '{part_id}' resolves outside its library",
                    "part files must live inside parts/ or the bundled library, not link out",
                )
        try:
            part = project.library.get(part_id)
        except PartLoadError as exc:
            raise ToolError(
                "not-found",
                part_id,
                f"part '{part_id}' failed to load: {exc}",
                "fix the part definition file",
            ) from exc
        if part is None:
            raise ToolError(
                "not-found",
                part_id,
                f"no part '{part_id}' in the part library",
                "get_project lists the part ids the project uses",
            )
        return part

    def _docs(self) -> DocIndex:
        return DocIndex(list(self.project().library.roots))

    def _component(self, ref: str) -> tuple[Project, PartDefinition]:
        project = self.project()
        component = project.model.components.get(ref)
        if component is None:
            known = ", ".join(sorted(project.model.components)) or "none"
            raise ToolError("not-found", ref, f"no component '{ref}'", f"components: {known}")
        return project, self._part(component.part)

    # --- read tools ---------------------------------------------------------------------

    def get_project(self, board: str | None = None) -> dict[str, Any]:
        model = self.project().model
        if board is not None and board not in model.boards:
            known = ", ".join(sorted(model.boards)) or "none"
            raise ToolError("not-found", board, f"no board '{board}'", f"boards: {known}")
        view = board_view(model, board)
        return {"ok": True, "puffin_api": PUFFIN_API, "schema": view.pop("puffin"), **view}

    def _assignments_by_pin(self, project: Project, ref: str) -> dict[str, list[dict[str, str]]]:
        found: dict[str, list[dict[str, str]]] = defaultdict(list)
        for peripheral, signals in project.model.assignments.get(ref, {}).items():
            for signal, pin in signals.items():
                found[pin].append({"peripheral": peripheral, "signal": signal})
        return found

    def _net_of(self, project: Project) -> dict[str, str]:
        return {e: net for net, endpoints in project.model.nets.items() for e in endpoints}

    def query_pins(
        self, component: str, pins: list[str] | None = None, used_only: bool = False
    ) -> dict[str, Any]:
        project, part = self._component(component)
        variant = project.model.components[component].variant
        if pins:
            unknown = [p for p in pins if p not in part.pins]
            if unknown:
                raise ToolError(
                    "not-found",
                    f"{component}.{unknown[0]}",
                    f"{part.id} has no pin '{unknown[0]}'",
                    "omit pins to list every pin of the part",
                )
        assigned = self._assignments_by_pin(project, component)
        net_of = self._net_of(project)
        issues = project.check()
        result = []
        for name, pin in part.pins.items():
            if pins and name not in pins:
                continue
            endpoint = f"{component}.{name}"
            if used_only and endpoint not in net_of and name not in assigned:
                continue
            flags = sorted(part.effective_flags(name, variant))
            sources = {
                f: "part" if f in pin.flags else f"variant:{variant or 'any'}" for f in flags
            }
            wheres = {endpoint} | {
                f"assignments.{component}.{a['peripheral']}.{a['signal']}" for a in assigned[name]
            }
            result.append(
                {
                    "pin": name,
                    "numbers": pin.numbers,
                    "datasheet_name": pin.datasheet_name,
                    "description": pin.description,
                    "description_cite": part.description_cite(name),
                    "type": pin.type,
                    "rail": pin.rail,
                    "functions": pin.functions,
                    "flags": flags,
                    "flags_source": sources,
                    "net": net_of.get(endpoint),
                    "assignments": assigned[name],
                    "overrides": [
                        {"allow": o.allow, "note": o.note}
                        for o in project.model.overrides
                        if o.pin == endpoint
                    ],
                    "issues": issues_json([i for i in issues if i.where in wheres]),
                    "family": pin_family(
                        assigned[name],
                        pin.rail,
                        pin.is_power,
                        connected=endpoint in net_of,
                        is_mcu=part.kind == "mcu",
                        functions=pin.functions,
                    ),
                }
            )
        return {"ok": True, "component": component, "part": part.id, "variant": variant,
                "pins": result}  # fmt: skip

    def query_net(self, net: str) -> dict[str, Any]:
        project = self.project()
        model = project.model
        if net not in model.nets:
            raise ToolError("not-found", net, f"no net '{net}'", "query get_project for net names")
        endpoints = []
        for endpoint in model.nets[net]:
            ref, pin = split_endpoint(endpoint)
            component = model.components.get(ref)
            definition = None
            if component is not None:
                try:
                    part = project.library.get(component.part)
                except PartLoadError:
                    part = None
                definition = part.pins.get(pin) if part else None
            endpoints.append(
                {
                    "endpoint": endpoint,
                    "component": ref,
                    "board": component.board if component else None,
                    "pin": pin,
                    "type": definition.type if definition else None,
                    "rail": definition.rail if definition else None,
                    "assignments": self._assignments_by_pin(project, ref)[pin],
                }
            )
        boards = sorted({e["board"] for e in endpoints if e["board"]})
        constraints = [
            c.model_dump(exclude={"net"}, exclude_none=True)
            for c in model.constraints
            if c.net == net
        ]
        wheres = {f"nets.{net}"}
        return {
            "ok": True,
            "net": net,
            "endpoints": endpoints,
            "boards": boards,
            "cross_board": len(boards) > 1,
            "constraints": constraints,
            "intent": model.intent.get(net),
            "issues": issues_json([i for i in project.check() if i.where in wheres]),
        }

    def legal_pins(self, component: str, peripheral: str, signal: str) -> dict[str, Any]:
        project, part = self._component(component)
        block = part.peripherals.get(peripheral)
        if block is None:
            raise ToolError(
                "not-found", f"{component}.{peripheral}", f"{part.id} has no peripheral "
                f"'{peripheral}'", "peripherals: " + ", ".join(part.peripherals)
            )  # fmt: skip
        base = signal.split(".", 1)[0]
        if base not in block.signals:
            raise ToolError(
                "not-found", f"{peripheral}.{signal}", f"{peripheral} has no signal '{base}'",
                "signals: " + ", ".join(block.signals),
            )  # fmt: skip
        model = project.model
        variant = model.components[component].variant
        current = model.assignments.get(component, {}).get(peripheral, {}).get(signal)
        assigned = self._assignments_by_pin(project, component)
        net_of = self._net_of(project)
        overrides = {(o.pin, o.allow) for o in model.overrides}
        candidates = []
        for pin in part.legal_pins(peripheral, base):
            endpoint = f"{component}.{pin}"
            flags = sorted(part.effective_flags(pin, variant))
            needs = [
                f
                for f in flags
                if peripheral not in (part.flag_policy[f].exempt_peripherals
                                      if f in part.flag_policy else [])
                and (endpoint, f) not in overrides
            ]  # fmt: skip
            others = [
                a for a in assigned[pin] if (a["peripheral"], a["signal"]) != (peripheral, signal)
            ]
            if pin == current:
                status = "current"
            elif others:
                status = "in_use"
            elif endpoint in net_of:
                status = "connected"
            elif needs:
                status = "needs_override"
            else:
                status = "free"
            candidates.append(
                {"pin": pin, "status": status, "flags": flags, "needs_override": needs,
                 "net": net_of.get(endpoint), "assigned": others}
            )  # fmt: skip
        return {
            "ok": True,
            "component": component,
            "peripheral": peripheral,
            "signal": signal,
            "base": base,
            "routing": block.routable,
            "current_pin": current,
            "candidates": candidates,
        }

    def get_part(self, part: str) -> dict[str, Any]:
        definition = self._part(part)
        sections = self._docs().by_part.get(part, [])
        return {
            "ok": True,
            "part": definition.model_dump(mode="json", exclude_none=True),
            "library_id": f"PRT-{definition.id}",
            "has_datasheet": bool(sections or definition.docs.datasheet),
            "sources": definition.sources,
            "doc_sections": sections,
        }

    def search_docs(self, query: str, part: str | None = None, limit: int = 8) -> dict[str, Any]:
        return {"ok": True, "results": self._docs().search(query, part, limit)}

    def read_doc_section(self, section_id: str) -> dict[str, Any]:
        try:
            section = self._docs().get(section_id)
        except PathEscape as exc:
            raise ToolError(
                "path-escape", section_id, "section ids never contain '..' or extra '/'",
                "use an id from search_docs or get_part",
            ) from exc  # fmt: skip
        if section is None:
            raise ToolError(
                "not-found", section_id, f"no doc section '{section_id}'",
                "use an id from search_docs or get_part",
            )  # fmt: skip
        try:
            sources = self._part(section.part).sources
        except ToolError:
            sources = []
        return {
            "ok": True,
            "part": section.part,
            "doc": section.doc,
            "section_id": section.section_id,
            "heading": section.heading,
            "sources": sources,
            "text": section.text,
            "citation": f"{section.part} #{section.slug}",
        }

    def check(self) -> dict[str, Any]:
        project = self.project()
        issues = sort_issues([*project.check(), *drift_issues(self.root, project.model)])
        errors = sum(i.severity is Severity.ERROR for i in issues)
        return {"ok": errors == 0, "errors": errors, "warnings": len(issues) - errors,
                "issues": issues_json(issues)}  # fmt: skip

    # --- proposals ----------------------------------------------------------------------

    def _preview(
        self, project: Project, ops: list[dict[str, Any]], from_kicad: bool = False
    ) -> dict[str, Any]:
        """Apply `ops` to a copy: the result, the YAML diff, and each header's diff."""
        before = project.dumps()
        clone = Project(project.path, before, project.library, project.checkers)
        result = clone.batch(ops, from_kicad=from_kicad)
        after = clone.dumps() if result.ok else before
        diff = "".join(
            difflib.unified_diff(
                before.decode().splitlines(keepends=True),
                after.decode().splitlines(keepends=True),
                "puffin.yaml",
                "puffin.yaml",
            )
        )
        generated = []
        if result.ok:
            old = {f.path: f for f in generate(project.model, project.library).files}
            for new in generate(clone.model, clone.library).files:
                previous = old.get(new.path)
                if previous is None or previous.content != new.content:
                    generated.append(
                        {
                            "board": new.board,
                            "path": new.path,
                            "diff": "".join(
                                difflib.unified_diff(
                                    (previous.content if previous else b"")
                                    .decode()
                                    .splitlines(keepends=True),
                                    new.content.decode().splitlines(keepends=True),
                                    new.path,
                                    new.path,
                                )
                            ),
                        }
                    )
        return {"result": result, "diff": diff, "generated": generated, "model": clone.model}

    def _register(self, proposal: Proposal) -> None:
        self.proposals.pop(proposal.proposal_id, None)
        self.proposals[proposal.proposal_id] = proposal
        while len(self.proposals) > MAX_PROPOSALS:
            self.proposals.pop(next(iter(self.proposals)))

    @staticmethod
    def _proposal_id(kind: str, base: str, ops: list[dict[str, Any]], extra: str = "") -> str:
        canonical = json.dumps([kind, base, ops, extra], sort_keys=True)
        return "p_" + sha256(canonical.encode())[:12]

    def propose_edit(
        self,
        ops: list[dict[str, Any]],
        writeback: bool = False,
        additions: str | None = None,
        agent: bool = False,
    ) -> dict[str, Any]:
        """Dry-run `ops`. With `writeback`, also plan and verify the schematic edit: pin moves
        by default, or, with `additions` (the note to write), new parts placed by the additions
        writer. `place` ops move parts Puffin added while their write-back is pending.

        `agent` (the MCP path): every `add_component` needs a `rationale` and `cites` that
        resolve (Library IDs or doc section ids); each is flagged `unverified-addition`, and with
        `writeback` the new parts go through the additions writer."""
        if any(op.get("op") == "place" for op in ops):
            return self._propose_place(ops)
        flagged: list[Issue] = []
        if agent:
            flagged = self._agent_additions(ops)
            if writeback and additions is None and any(o.get("op") == "add_component"
                                                       for o in ops):  # fmt: skip
                additions = "Added by Puffin: AI proposal, unverified (no template)"
        ops = [{k: v for k, v in op.items() if k not in ("rationale", "cites")} for op in ops]
        project = self.project()
        base = sha256(project.dumps())
        preview = self._preview(project, ops)
        result = preview["result"]
        summary = [Op.from_dict(op).label if "op" in op else "invalid op" for op in ops]
        warnings = list(result.warnings) + flagged
        response: dict[str, Any] = {
            "ok": result.ok,
            "proposal_id": None,
            "base_sha256": base,
            "summary": summary,
            "diff": preview["diff"],
            "introduced_errors": [] if result.ok else issues_json(result.errors),
            "warnings": [],
            "generated": preview["generated"],
        }
        overwrite = [w for w in warnings if w.code == KICAD_OVERWRITE]
        plans: list[WritebackPlan] = []
        if result.ok and writeback and additions is not None:
            touched = sorted({b.kicad_schematic for name, b in preview["model"].boards.items()
                              if b.kicad_schematic and any(
                                  c.board == name and r not in project.model.components
                                  for r, c in preview["model"].components.items())})  # fmt: skip
            plans = [plan_additions(self.root, s, project.model, preview["model"],
                                    project.library, note=additions,
                                    templates=self._templates()) for s in touched]  # fmt: skip
        elif result.ok and (writeback or overwrite):
            parsed = [Op.from_dict(op) for op in ops]
            plans = plan_writeback(
                self.root, project.model, preview["model"], parsed, project.library,
                verify_with=export_netlist if writeback else None,
            )  # fmt: skip
            if not writeback:
                warnings = [self._offer_writeback(w, plans) for w in warnings]
        if writeback and result.ok:
            response["writeback"] = [plan.to_dict() for plan in plans]
            unavailable = [plan for plan in plans if not plan.available]
            if not plans:
                unavailable_reason = "this proposal changes no KiCad-managed net"
            else:
                unavailable_reason = "; ".join(f"{p.schematic}: {p.reason}" for p in unavailable)
            if not plans or unavailable:
                response["ok"] = False
                response["errors"] = [
                    Issue(MCP_CODES["writeback-unavailable"], "writeback-unavailable",
                          "writeback", unavailable_reason,
                          "propose without writeback, or make the change in KiCad").to_dict()
                ]  # fmt: skip
                response["warnings"] = issues_json(warnings)
                return response
            warnings = [w for w in warnings if w.code != KICAD_OVERWRITE] + [
                Issue(
                    Severity.WARNING,
                    "kicad-writeback",
                    f"kicad_schematic {plan.schematic}",
                    "applying also writes "
                    + ", ".join([plan.schematic, *sorted(plan.extra_files)])
                    + ": "
                    + "; ".join(plan.edits)
                    + " (verified with kicad-cli)",
                    "review it in KiCad afterwards, then run `puffin writeback confirm`",
                )
                for plan in plans
            ]
        response["warnings"] = issues_json(warnings)
        if result.ok:
            extra = json.dumps({"writeback": writeback, "sch": [p.original_sha256 for p in plans]})
            kind = "edit+writeback" if writeback else "edit"
            proposal_id = self._proposal_id(kind, base, ops, extra)
            self._register(Proposal(proposal_id, kind, ops, base, summary,
                                    writeback=plans if writeback else []))  # fmt: skip
            response["proposal_id"] = proposal_id
        return response

    @staticmethod
    def _offer_writeback(warning: Issue, plans: list[WritebackPlan]) -> Issue:
        """Rewrite a kicad-overwrite hint to say whether write-back can apply the change."""
        if warning.code != KICAD_OVERWRITE:
            return warning
        schematic = warning.where.removeprefix("kicad_schematic ")
        plan = next((p for p in plans if p.schematic == schematic), None)
        if plan is not None and plan.available:
            hint = (
                f"write-back can apply this to {schematic}: propose again with writeback "
                "(or make the same change in KiCad, then run `puffin import kicad`)"
            )
        else:
            reason = plan.reason if plan is not None else "it is not a pin move"
            hint = (f"write-back can't apply this ({reason}); make the same change in "
                    f"{schematic}, then run `puffin import kicad`")  # fmt: skip
        return Issue(warning.severity, warning.code, warning.where, warning.message, hint)

    def _checkers(self) -> list[Any]:
        return [check_generation, template_checker(self.root)]

    # --- templates ------------------------------------------------------------------------

    def _templates(self) -> TemplateLibrary:
        return TemplateLibrary.for_project(self.root)

    def _template(self, template_id: str) -> LoadedTemplate:
        try:
            loaded = self._templates().get(template_id)
        except TemplateLoadError as exc:
            raise ToolError("invalid-template", template_id, str(exc),
                            "fix the template file") from exc  # fmt: skip
        if loaded is None:
            raise ToolError("not-found", template_id, f"no template '{template_id}'",
                            "call list_templates for the available ids")  # fmt: skip
        return loaded

    # --- the Library (PROTOCOL.md §5) ---------------------------------------------------

    def _library_index(self) -> Any:
        from puffin.cli.library import library_index
        from puffin.evidence import IndexError_

        try:
            return library_index(self.root)
        except IndexError_ as exc:
            raise ToolError("invalid-library", "library", str(exc),
                            "give one of the items a different ID") from exc  # fmt: skip

    def library_search(self, query: str, limit: int = 10) -> dict[str, Any]:
        """Library items matching an ID or words, best first, each with a snippet."""
        if not query.strip():
            raise ToolError(
                "invalid-argument", "query", "the query is empty",
                "pass an ID like DEC-11.4 or words like 'USB-C VBUS diode'",
            )  # fmt: skip
        limit = max(1, min(int(limit), 50))
        hits = self._library_index().search(query, limit)
        return {"ok": True, "query": query, "results": [h.to_dict() for h in hits]}

    def library_get(self, item_id: str) -> dict[str, Any]:
        """One Library item in full: where it lives, its source and status, and its text."""
        item = self._library_index().get(item_id)
        if item is None:
            raise ToolError("not-found", item_id, f"no Library item {item_id}",
                            "call library_search to find IDs")  # fmt: skip
        return {"ok": True, **item.to_dict()}

    # --- agent additions and place ops --------------------------------------------------

    def _cite_resolves(self, cite: str) -> bool:
        if self._library_index().get(cite) is not None:
            return True
        try:
            self.read_doc_section(cite)
        except ToolError:
            return False
        return True

    def _agent_additions(self, ops: list[dict[str, Any]]) -> list[Issue]:
        """`unverified-addition` warnings for an agent's add_component ops; ToolError when one
        lacks a rationale or a resolving citation."""
        warnings: list[Issue] = []
        for op in ops:
            if op.get("op") != "add_component":
                continue
            ref = str(op.get("ref", "?"))
            rationale = str(op.get("rationale") or "").strip()
            cites = [str(c) for c in op.get("cites") or []]
            if not rationale or not cites:
                raise ToolError(
                    "addition-uncited", f"components.{ref}",
                    f"{ref} comes from no template: it needs a rationale and at least one citation",
                    "add rationale (why it's needed) and cites (Library IDs from library_search, "
                    "or doc section ids), or use a verified template",
                )  # fmt: skip
            unresolved = [c for c in cites if not self._cite_resolves(c)]
            if unresolved:
                raise ToolError(
                    "addition-uncited", f"components.{ref}",
                    f"{ref}: citation(s) {', '.join(unresolved)} resolve to nothing",
                    "cite Library IDs (library_search) or doc section ids (search_docs)",
                )  # fmt: skip
            warnings.append(Issue(
                Severity.WARNING, "unverified-addition", f"components.{ref}",
                f"{ref} ({op.get('part')}) is an AI addition from no template: {rationale} "
                f"(cites {', '.join(cites)})",
                "the engineer reviews the reason and citations; a verified template is preferred",
            ))  # fmt: skip
        return warnings

    def _propose_place(self, ops: list[dict[str, Any]]) -> dict[str, Any]:
        """Schematic-only moves of items added since the last confirm, verified by kicad-cli."""
        from decimal import Decimal

        project = self.project()
        base = sha256(project.dumps())
        if not all(op.get("op") == "place" for op in ops):
            raise ToolError("invalid-argument", "ops", "place ops can't be mixed with graph edits",
                            "apply the graph edit first, then propose the place ops")  # fmt: skip
        by_schematic: dict[str, list[Move]] = defaultdict(list)
        for op in ops:
            ref, name = op.get("ref"), op.get("instance")
            if bool(ref) == bool(name):
                raise ToolError("invalid-argument", "ops", "a place op names a ref or an instance",
                                "give exactly one of ref and instance")  # fmt: skip
            if ref:
                refs = [ref]
            else:
                spec = project.model.instances.get(str(name))
                refs = list(spec.components.values()) if spec else []
            if not refs or any(r not in project.model.components for r in refs):
                raise ToolError(
                    "not-found", str(ref or name), f"no component or instance '{ref or name}'",
                    "call get_project for refs and instances",
                )  # fmt: skip
            board = project.model.components[refs[0]].board
            sch = project.model.boards[board].kicad_schematic
            if not sch:
                raise ToolError(
                    "invalid-argument", str(ref or name),
                    f"board {board} has no KiCad schematic", "nothing to place",
                )  # fmt: skip
            by_schematic[sch].append(Move(Decimal(str(op["dx"])), Decimal(str(op["dy"])),
                                          ref=ref, instance=name))  # fmt: skip
        plans = [plan_place(self.root, sch, moves, project.model)
                 for sch, moves in sorted(by_schematic.items())]  # fmt: skip
        summary = [f"place {op.get('ref') or 'instance ' + str(op.get('instance'))} by "
                   f"({op['dx']}, {op['dy']}) mm" for op in ops]  # fmt: skip
        response: dict[str, Any] = {
            "ok": all(p.available for p in plans), "proposal_id": None, "base_sha256": base,
            "summary": summary, "diff": "", "introduced_errors": [], "generated": [],
            "writeback": [p.to_dict() for p in plans], "warnings": [],
        }  # fmt: skip
        if not response["ok"]:
            reason = "; ".join(f"{p.schematic}: {p.reason}" for p in plans if not p.available)
            response["errors"] = [Issue(MCP_CODES["writeback-unavailable"],
                                        "writeback-unavailable", "place", reason,
                                        "place only items Puffin added since the last confirm")
                                  .to_dict()]  # fmt: skip
            return response
        response["warnings"] = issues_json([Issue(
            Severity.WARNING, "kicad-writeback", f"kicad_schematic {p.schematic}",
            "applying also writes " + p.schematic + ": " + "; ".join(p.edits)
            + " (verified with kicad-cli)",
            "review it in KiCad afterwards, then run `puffin writeback confirm`",
        ) for p in plans])  # fmt: skip
        extra = json.dumps({"sch": [p.original_sha256 for p in plans]})
        proposal_id = self._proposal_id("place", base, ops, extra)
        self._register(Proposal(proposal_id, "place", [], base, summary, writeback=plans))
        response["proposal_id"] = proposal_id
        return response

    # --- schematic renders and lint -------------------------------------------------------

    def _render_refs(self, svg: str, png: bytes, stem: str) -> dict[str, Any]:
        folder = self.root / ".puffin" / "renders"
        folder.mkdir(parents=True, exist_ok=True)
        digest = sha256(svg.encode())[:12]
        svg_path, png_path = folder / f"{stem}-{digest}.svg", folder / f"{stem}-{digest}.png"
        svg_path.write_text(svg, encoding="utf-8")
        png_path.write_bytes(png)
        return {"svg": svg_path.relative_to(self.root).as_posix(),
                "png": png_path.relative_to(self.root).as_posix()}  # fmt: skip

    def _schematic_of(self, schematic: str | None) -> str:
        names = schematics(self.project().model)
        if schematic is None:
            if not names:
                raise ToolError("not-found", "schematic", "the project has no KiCad schematic",
                                "set boards.<name>.kicad_schematic")  # fmt: skip
            return sorted(names)[0]
        if schematic not in names:
            raise ToolError("not-found", schematic, f"no schematic '{schematic}' in the project",
                            "schematics: " + ", ".join(sorted(names)))  # fmt: skip
        return schematic

    def render_schematic(
        self,
        proposal_id: str | None = None,
        schematic: str | None = None,
        region: list[float] | None = None,
    ) -> dict[str, Any]:
        """SVG and PNG of a schematic: the current file, or a proposal's written result (cropped
        to its incoming area unless `region` [x0, y0, x1, y1] mm is given). Files go to
        .puffin/renders/; the paths are returned."""
        from puffin.kicad.render import crop, export_svg, to_png

        text: bytes | None = None
        area: list[float] | None = list(region) if region else None
        if proposal_id is not None:
            proposal = self.proposals.get(proposal_id)
            if proposal is None:
                raise ToolError("proposal-unknown", proposal_id, "no such proposal",
                                "propose again; proposals live in memory")  # fmt: skip
            plans = [p for p in proposal.writeback if p.available]
            if not plans:
                raise ToolError("not-found", proposal_id, "this proposal writes no schematic",
                                "propose with writeback")  # fmt: skip
            plan = plans[0] if schematic is None else next(
                (p for p in plans if p.schematic == schematic), plans[0])  # fmt: skip
            schematic, text = plan.schematic, plan.modified
            plan_area = getattr(plan, "area", None)
            if area is None and plan_area:
                area = list(plan_area)
        name = self._schematic_of(schematic)
        try:
            svg = export_svg(self.root / name, text)
        except KiCadCliError as exc:
            raise ToolError("kicad-cli-failed", name, str(exc), "install KiCad 9") from exc
        if area is not None:
            if len(area) != 4:
                raise ToolError("invalid-argument", "region", "region is [x0, y0, x1, y1] in mm",
                                "pass four numbers")  # fmt: skip
            svg = crop(svg, (area[0], area[1], area[2], area[3]))
        refs = self._render_refs(svg, to_png(svg), Path(name).stem)
        return {"ok": True, "schematic": name, "proposal_id": proposal_id, "region": area, **refs}

    def lint_layout(self, proposal_id: str | None = None) -> dict[str, Any]:
        """Layout lint findings: a proposal's planned schematic, or, with no proposal, the items
        added since the last confirm (the pending write-back) in each schematic."""
        results: list[dict[str, Any]] = []
        if proposal_id is not None:
            proposal = self.proposals.get(proposal_id)
            if proposal is None:
                raise ToolError("proposal-unknown", proposal_id, "no such proposal",
                                "propose again; proposals live in memory")  # fmt: skip
            for plan in proposal.writeback:
                findings = getattr(plan, "lint", None)
                if findings is None and plan.available:
                    findings = lint(plan.modified.decode(), plan.original.decode())
                results.append({"schematic": plan.schematic,
                                "findings": [f.to_dict() for f in findings or []]})  # fmt: skip
            return {"ok": True, "proposal_id": proposal_id, "schematics": results}
        saved = checkpoint.read(self.root)
        for name in sorted(schematics(self.project().model)):
            copy = saved.files.get(name) if saved else None
            path = self.root / name
            if copy is None or not path.is_file():
                results.append({"schematic": name, "findings": [], "pending": False})
                continue
            before = (self.root / checkpoint.BACKUP_DIR / copy).read_text(encoding="utf-8")
            findings = lint(path.read_text(encoding="utf-8"), before)
            results.append({"schematic": name, "pending": True,
                            "findings": [f.to_dict() for f in findings]})  # fmt: skip
        return {"ok": True, "proposal_id": None, "schematics": results}

    # --- parts and templates ----------------------------------------------------------------

    def list_parts(self, kind: str | None = None) -> dict[str, Any]:
        """Every part file: id, kind, prefix, the symbol Puffin places, and its parameters."""
        project = self.project()
        entries: list[dict[str, Any]] = []
        for part_id in project.library.ids():
            try:
                part = project.library.get(part_id)
            except PartLoadError as exc:
                entries.append({"id": part_id, "error": str(exc)})
                continue
            if part is None or (kind is not None and part.kind != kind):
                continue
            entries.append({
                "id": part.id, "kind": part.kind, "prefix": part.prefix, "symbol": part.symbol,
                "parameters": sorted(part.parameters), "pin_ratings": sorted(part.pin_ratings),
                "library_id": f"PRT-{part.id}",
            })  # fmt: skip
        return {"ok": True, "parts": entries}

    def list_templates(self, query: str | None = None, status: str | None = None) -> dict[str, Any]:
        found = list_templates(self._templates())
        entries = found["templates"]
        if status is not None:
            entries = [e for e in entries if e.get("status") == status]
        if query:
            words = query.lower().split()
            entries = [e for e in entries if all(
                w in json.dumps(e).lower() for w in words)]  # fmt: skip
        for entry in entries:
            if "error" not in entry:
                entry["library_id"] = f"TPL-{entry['id']}"
        return {"ok": True, "templates": entries}

    def get_template(self, template_id: str) -> dict[str, Any]:
        """The definition, each citation with its Library ID, and the stored layout rendered."""
        loaded = self._template(template_id)
        detail = template_detail(loaded.definition)
        detail["library_id"] = f"TPL-{template_id}"
        detail["citation_ids"] = {key: f"SRC-{template_id}#{key}"
                                  for key in loaded.definition.citations}  # fmt: skip
        detail["layout"] = None
        if loaded.definition.layout:
            from puffin.kicad.render import render

            layout = loaded.folder / loaded.definition.layout
            detail["layout"] = {"file": loaded.definition.layout,
                                "checked": loaded.layout_checked}  # fmt: skip
            try:
                svg, png = render(layout)
                detail["layout"].update(self._render_refs(svg, png,
                                        template_id.replace("/", "-") + "-layout"))  # fmt: skip
            except KiCadCliError as exc:
                detail["layout"]["render_error"] = str(exc)
        return detail

    def propose_template(
        self,
        template: str,
        board: str,
        instance: str,
        bindings: dict[str, str],
        params: dict[str, Any] | None = None,
        writeback: bool = False,
    ) -> dict[str, Any]:
        """Instantiate a template as one proposal. With `writeback`, the block is also written
        into the board's schematic by the additions writer, verified by kicad-cli."""
        project = self.project()
        loaded = self._template(template)
        refs: set[str] = set()
        schematic = project.model.boards.get(board)
        if schematic is not None and schematic.kicad_schematic:
            path = self.root / schematic.kicad_schematic
            try:
                refs = set(read_schematic(path.read_text(encoding="utf-8")).instances)
            except (OSError, SchematicError):
                refs = set()
        try:
            placed = instantiate(loaded.definition, project.model, project.library, board=board,
                                 instance=instance, bindings=bindings, params=params,
                                 schematic_refs=refs)  # fmt: skip
        except TemplateError as exc:
            return {"ok": False, "proposal_id": None, "errors": issues_json(exc.issues),
                    "warnings": []}  # fmt: skip
        note = (f"Added by Puffin: {instance} ({template} v{loaded.definition.version}, "
                f"{loaded.definition.status()[0]})")  # fmt: skip
        response = self.propose_edit(placed.ops, writeback=writeback,
                                     additions=note if writeback else None)  # fmt: skip
        response["template"] = placed.to_dict()
        response["template"]["citation_ids"] = {
            key: f"SRC-{template}#{key}" for key in loaded.definition.citations}  # fmt: skip
        if writeback and response.get("proposal_id"):
            try:
                rendered = self.render_schematic(response["proposal_id"])
                response["render"] = {"svg": rendered["svg"], "png": rendered["png"]}
            except ToolError as exc:
                response["render"] = {"error": exc.issue.message}
        response["bom"] = [
            line for line in bom(_after_model(project, placed.ops), library=project.library)
            if any(ref in line["refs"] for ref in (c.ref for c in placed.components))
        ]  # fmt: skip
        return response

    def propose_import_kicad(self, adopt: bool | None = None) -> dict[str, Any]:
        """Propose the KiCad import. `adopt` (default: settings.adopt_passives) adopts
        unmanaged passives; their symbols get a hidden Puffin_Part field, written with the
        import and verified by kicad-cli (the one sanctioned edit to existing symbols)."""
        project = self.project()
        names = schematics(project.model)
        if not names:
            raise ToolError(
                "not-found",
                "boards",
                "no board sets kicad_schematic; nothing to import",
                "set boards.<name>.kicad_schematic in puffin.yaml",
            )
        change_sets = []
        hashes: dict[str, str | None] = {}
        for name in names:
            path = self.root / name
            if not inside(path, self.root):
                raise ToolError(
                    "path-escape",
                    name,
                    f"schematic {name} is outside the project",
                    "kicad_schematic must be a path inside the project directory",
                )
            hashes[name] = schematic_hash(self.root, name)
            try:
                netlist = read_netlist(export_netlist(path))
            except (KiCadCliError, NetlistError) as exc:
                raise ToolError(
                    "kicad-cli-failed",
                    name,
                    str(exc),
                    "install KiCad 8+ or set PUFFIN_KICAD_CLI to its kicad-cli",
                ) from exc
            change_sets.append(
                build_changes(project.model, project.library, netlist, name, adopt=adopt)
            )
        ops = [op.to_dict() for changes in change_sets for op in changes.ops]
        import_errors = [issue for changes in change_sets for issue in changes.errors]
        preview = self._preview(project, ops, from_kicad=True)
        result = preview["result"]
        introduced = import_errors + ([] if result.ok else result.errors)
        plans: list[WritebackPlan] = []
        if not introduced:
            for changes in change_sets:
                if changes.adopted:
                    plan = plan_fields(self.root, changes.schematic, changes.adopted,
                                       after=(preview["model"], project.library))  # fmt: skip
                    plans.append(plan)
                    if not plan.available:
                        introduced.append(Issue(
                            MCP_CODES["writeback-unavailable"], "writeback-unavailable",
                            changes.schematic, f"cannot mark adopted symbols: {plan.reason}",
                            "fix that, or import without adopting passives",
                        ))  # fmt: skip
        base = sha256(project.dumps())
        proposal_id = None
        kind = "import+fields" if plans else "import"
        if not introduced:
            extra = json.dumps({"sch": hashes, "fields": [p.original_sha256 for p in plans]},
                               sort_keys=True)  # fmt: skip
            proposal_id = self._proposal_id(kind, base, ops, extra)
            summary = [Op.from_dict(op).label for op in ops] or ["record KiCad sync (in sync)"]
            summary += [f"{p.schematic}: {edit}" for p in plans for edit in p.edits]
            self._register(Proposal(proposal_id, kind, ops, base, summary, hashes, plans))
        return {
            "ok": not introduced,
            "proposal_id": proposal_id,
            "base_sha256": base,
            "in_sync": not ops and not import_errors,
            "schematics": [changes.to_dict() for changes in change_sets],
            "fields": [plan.to_dict() | {"edits": plan.edits} for plan in plans],
            "diff": preview["diff"],
            "introduced_errors": issues_json(introduced),
            "generated": preview["generated"],
        }

    def apply_edit(self, proposal_id: str) -> dict[str, Any]:
        proposal = self.proposals.pop(proposal_id, None)
        if proposal is None:
            raise ToolError(
                "proposal-unknown", proposal_id, f"no open proposal '{proposal_id}'",
                "proposals are single-use and end on server restart; call propose_edit again",
            )  # fmt: skip
        project = self.project()
        if sha256(project.dumps()) != proposal.base_sha256:
            raise ToolError(
                "stale-proposal", proposal_id, "puffin.yaml changed since this proposal",
                "propose again and show the engineer the new diff",
            )  # fmt: skip
        for name, recorded in proposal.schematic_hashes.items():
            if schematic_hash(self.root, name) != recorded:
                raise ToolError(
                    "stale-proposal", proposal_id, f"{name} changed since this proposal",
                    "call propose_import_kicad again",
                )  # fmt: skip
        for plan in proposal.writeback:
            path = self.root / plan.schematic
            if not path.is_file() or sha256(path.read_bytes()) != plan.original_sha256:
                raise ToolError(
                    "stale-proposal", proposal_id, f"{plan.schematic} changed since this proposal",
                    "propose again with writeback",
                )  # fmt: skip
            if lock_file(path).exists():
                raise ToolError(
                    "writeback-unavailable", proposal_id, f"{path.name} is open in KiCad",
                    "close it in KiCad, then propose again",
                )  # fmt: skip
            for rel, (before, _) in plan.extra_files.items():
                target = self.root / rel
                now = target.read_bytes() if target.is_file() else None
                if now != before:
                    raise ToolError(
                        "stale-proposal", proposal_id, f"{rel} changed since this proposal",
                        "propose again with writeback",
                    )  # fmt: skip
        undo = project.inverse(proposal.ops)
        if proposal.writeback:
            result = self._apply_with_writeback(project, proposal)
        else:
            result = project.batch(proposal.ops, from_kicad=proposal.kind.startswith("import"))
            if not result.ok:  # cannot happen for an unchanged file; kept as a guard
                return {"ok": False, "applied": False, "errors": issues_json(result.errors)}
            if proposal.ops:
                project.save()
            if proposal.kind == "import":
                for name in proposal.schematic_hashes:
                    record_sync(self.root, name, project.model)
        self._loaded_sha = sha256(project.dumps())
        self._append_history(proposal, self._loaded_sha, undo)
        changed = [self.path.name] if proposal.ops else []
        changed += [plan.schematic for plan in proposal.writeback]
        changed += [rel for plan in proposal.writeback for rel in sorted(plan.extra_files)]
        return {
            "ok": True,
            "applied": True,
            "proposal_id": proposal_id,
            "changed_artifacts": changed,
            "warnings": issues_json([w for w in result.warnings if w.code != KICAD_OVERWRITE]),
        }

    def _apply_with_writeback(self, project: Project, proposal: Proposal) -> EditResult:
        """Schematic(s), puffin.yaml and state.json together, or none of them."""
        schematics_touched = [plan.schematic for plan in proposal.writeback]
        extras = [rel for plan in proposal.writeback for rel in sorted(plan.extra_files)]
        targets = checkpoint.files_for(self.path.name, schematics_touched) + extras
        originals = {rel: (self.root / rel).read_bytes() if (self.root / rel).is_file() else None
                     for rel in targets}  # fmt: skip
        source_before = project.dumps()
        checkpoint.save(self.root, targets)
        try:
            for plan in proposal.writeback:
                atomic_write(self.root / plan.schematic, plan.modified)
                for rel, (_, content) in plan.extra_files.items():
                    atomic_write(self.root / rel, content)
            result = project.batch(proposal.ops, from_kicad=proposal.kind.startswith("import"))
            if not result.ok:
                raise RuntimeError("the edit no longer validates")
            project.save()
            for name in sorted(set(schematics_touched) | set(proposal.schematic_hashes)):
                record_sync(self.root, name, project.model)
            checkpoint.bump(self.root)
        except Exception:
            for rel, data in originals.items():
                if data is None:
                    (self.root / rel).unlink(missing_ok=True)
                else:
                    atomic_write(self.root / rel, data)
            self._project = Project(self.path, source_before, checkers=self._checkers())
            checkpoint.discard_if_unused(self.root)
            raise
        return result

    def _append_history(
        self, proposal: Proposal, file_hash: str, undo: list[dict[str, Any]] | None
    ) -> None:
        entry = {
            "undo": undo,
            "time": datetime.now(UTC).isoformat(timespec="seconds"),
            "tool": "apply_edit",
            "proposal_id": proposal.proposal_id,
            "kind": proposal.kind,
            "ops": proposal.ops,
            "summary": proposal.summary,
            "sha256": file_hash,
        }
        path = self.root / HISTORY_PATH
        path.parent.mkdir(exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, sort_keys=True) + "\n")

    # --- history and undo ---------------------------------------------------------------

    def history(self, limit: int = 10) -> dict[str, Any]:
        """The most recent applied proposals, newest first."""
        path = self.root / HISTORY_PATH
        entries: list[dict[str, Any]] = []
        if path.is_file():
            for line in path.read_text(encoding="utf-8").splitlines():
                try:
                    entries.append(json.loads(line))
                except ValueError:
                    continue
        recent = list(reversed(entries))[: max(1, limit)]
        return {
            "ok": True,
            "entries": [
                {"time": e.get("time"), "kind": e.get("kind"), "summary": e.get("summary", []),
                 "proposal_id": e.get("proposal_id"), "can_undo": e.get("undo") is not None}
                for e in recent
            ],
        }  # fmt: skip

    def propose_undo(self, writeback: bool = False) -> dict[str, Any]:
        """Propose the inverse of the most recent applied proposal, as a normal proposal."""
        path = self.root / HISTORY_PATH
        lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
        if not lines:
            raise ToolError("not-found", "history", "nothing to undo", "apply an edit first")
        entry = json.loads(lines[-1])
        if entry.get("undo") is None:
            raise ToolError(
                "not-found", "history", "the last change was recorded before undo support",
                "make the inverse change by hand",
            )  # fmt: skip
        result = self.propose_edit(entry["undo"], writeback=writeback)
        result["undo_of"] = {"proposal_id": entry.get("proposal_id"),
                             "summary": entry.get("summary", [])}  # fmt: skip
        result["changed_since"] = sha256(self.project().dumps()) != entry.get("sha256")
        return result

    # --- views for the UI ---------------------------------------------------------------

    def fingerprint(self) -> dict[str, Any]:
        """Hashes of every file a proposal depends on; the UI compares them for staleness."""
        project = self.project()
        return {
            "ok": True,
            "project": sha256(project.dumps()),
            "schematics": {
                name: schematic_hash(self.root, name) for name in schematics(project.model)
            },
        }

    def symbol_view(self, component: str) -> dict[str, Any]:
        """The component as drawable primitives, from its KiCad symbol when the schematic has
        it (the same geometry write-back uses), else a generated two-sided box."""
        project, part = self._component(component)
        board = project.model.boards.get(project.model.components[component].board)
        schematic = board.kicad_schematic if board else None
        view: dict[str, Any] | None = None
        source = "generated"
        if schematic and (self.root / schematic).is_file():
            try:
                sch = read_schematic((self.root / schematic).read_text(encoding="utf-8"))
                if component in sch.instances:
                    view = symbol_graphics(sch, component)
                    source = "schematic"
            except SchematicError:
                view = None
        if view is None:
            view = generated_symbol(component, part)
        pin_by_number = {}
        for pin in view["pins"]:
            name = map_pin(part, Node(component, pin["number"], pin["name"] or None, None))
            if name:
                pin_by_number[pin["number"]] = name
        return {"ok": True, "component": component, "part": part.id, "source": source,
                "symbol": view, "pin_by_number": pin_by_number}  # fmt: skip

    def block_view(self) -> dict[str, Any]:
        project = self.project()
        return block_view(project.model, project.library)

    def diagnostics(self) -> dict[str, Any]:
        """check() plus, per issue, what it points at (pin, net, component, ...)."""
        result = self.check()
        model = self.project().model
        result["targets"] = [issue_target(model, issue["where"]) for issue in result["issues"]]
        return result

    def writeback_status(self) -> dict[str, Any]:
        pending = checkpoint.read(self.root)
        return {"ok": True, "pending": pending.pending if pending else 0,
                "files": sorted(pending.files) if pending else []}  # fmt: skip

    def writeback_confirm(self) -> dict[str, Any]:
        """The engineer accepts every pending write-back (never exposed over MCP)."""
        return {"ok": True, "confirmed": checkpoint.confirm(self.root)}

    def writeback_restore(self) -> dict[str, Any]:
        """Undo every pending write-back (never exposed over MCP)."""
        restored = checkpoint.restore(self.root)
        self._project = None  # puffin.yaml may have changed underneath us
        return {"ok": True, "restored": restored}

    # --- generate -----------------------------------------------------------------------

    def generate(self, board: str | None = None, check_only: bool = False) -> dict[str, Any]:
        project = self.project()
        result = generate(project.model, project.library, board)
        if not result.ok:
            return {"ok": False, "files": [], "issues": issues_json(result.issues),
                    "errors": issues_json([i for i in result.issues
                                           if i.severity is Severity.ERROR])}  # fmt: skip
        plans = plan_writes(self.root, result.files)
        files = []
        for plan in plans:
            added, removed = plan.line_changes()
            entry: dict[str, Any] = {"board": plan.file.board, "path": plan.file.path,
                                     "action": plan.action, "lines_added": added,
                                     "lines_removed": removed}  # fmt: skip
            if plan.action == "blocked":
                entry["reason"] = plan.reason
            files.append(entry)
        blocked = [
            Issue(MCP_CODES["output-blocked"], "output-blocked", p.file.path, p.reason, p.hint)
            for p in plans
            if p.action == "blocked"
        ]
        if not blocked and not check_only:
            apply_writes(plans)
        response: dict[str, Any] = {
            "ok": not blocked,
            "check_only": check_only,
            "files": files,
            "issues": issues_json(result.issues),
        }
        if blocked:
            response["errors"] = issues_json(blocked)
        return response
