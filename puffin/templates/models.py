"""Template definitions (`templates/<namespace>/<name>/template.yaml`), docs/M5_AUTHORING.md §b.

A template is a reviewed subcircuit: components with values, internal nets, ports that bind to
the rest of the design, parameters, and a citation for every value. Its review status is bound
to a hash of its content, so any edit makes it unverified again.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, field_validator, model_validator

PENDING = "TODO(verify)"
_LOCAL = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")
_EXPR = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")
ParamValue = str | int | float | bool


class _TemplateModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Citation(_TemplateModel):
    """Where a value comes from. A location containing TODO(verify) is pending: the template
    loads (so it can be reviewed) but cannot be instantiated or verified."""

    document: str
    location: str
    url: str | None = None
    note: str | None = None

    @property
    def pending(self) -> bool:
        return PENDING in self.location or PENDING in self.document


class Review(_TemplateModel):
    status: Literal["verified", "unverified"] = "unverified"
    version: int | None = None
    reviewer: str | None = None
    date: str | None = None
    content_sha256: str | None = None
    notes: str = ""


class When(_TemplateModel):
    """Include something only for some parameter values: `{param: shield, in: [gnd]}`."""

    param: str
    in_: list[ParamValue] = Field(alias="in")

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    def holds(self, params: dict[str, ParamValue]) -> bool:
        return params.get(self.param) in self.in_


PARAM_UNITS = {"resistance": "ohm", "capacitance": "F", "voltage": "V", "percent": "%"}


class TemplateParameter(_TemplateModel):
    type: Literal["resistance", "capacitance", "voltage", "percent", "choice", "bool", "text"]
    default: ParamValue
    allowed: list[ParamValue] = Field(default_factory=list)
    cite: list[str] = Field(default_factory=list)
    description: str | None = None
    # per-choice citations: each allowed value of a choice may need its own source
    option_cite: dict[str, list[str]] = Field(default_factory=dict)


class Port(_TemplateModel):
    kind: Literal["power", "ground", "signal"]
    direction: Literal["in", "out", "bidir"] | None = None
    description: str | None = None
    required: bool = True
    requires_function: str | None = None  # the bound pin must offer this function
    must_bind: Literal["pin", "net", "any"] = "any"
    rail: str | None = None  # declared on the bound net if the project lacks it
    nominal_v: float | None = None
    max_v: float | None = None
    cite: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _rail_voltages(self) -> Port:
        if (self.nominal_v is None) != (self.max_v is None):
            raise ValueError("a port declares both nominal_v and max_v, or neither")
        if self.nominal_v is not None and self.rail is None:
            raise ValueError("nominal_v/max_v need a rail name")
        return self


class ParamConstraint(_TemplateModel):
    """A limit a placed component's parameter must meet, e.g. tolerance at most {rd_tolerance}.
    The bounds may use {param}; they are compared in the part parameter's unit."""

    max: ParamValue | None = None
    min: ParamValue | None = None
    cite: list[str] = Field(default_factory=list)


class TemplateComponent(_TemplateModel):
    part: str
    value: ParamValue | None = None  # may use {param}
    params: dict[str, ParamValue] = Field(default_factory=dict)
    footprint: str | None = None
    dnp: bool | str = False  # true, false, or "{param}" naming a bool parameter
    cite: list[str] = Field(default_factory=list)
    when: When | None = None
    role: str | None = None  # what it is for, shown in review ("CC1 pull-down (Rd)")
    constraints: dict[str, ParamConstraint] = Field(default_factory=dict)


class NetEntry(_TemplateModel):
    pin: str  # LOCAL.PIN
    when: When | None = None


class Rule(_TemplateModel):
    same_component: list[str] = Field(default_factory=list)  # ports bound to one component
    description: str | None = None


class TemplateDefinition(_TemplateModel):
    id: str
    version: int = Field(ge=1)
    title: str
    summary: str = ""
    review: Review = Field(default_factory=Review)
    citations: dict[str, Citation] = Field(default_factory=dict)
    parameters: dict[str, TemplateParameter] = Field(default_factory=dict)
    ports: dict[str, Port] = Field(default_factory=dict)
    components: dict[str, TemplateComponent]
    nets: dict[str, list[NetEntry]] = Field(default_factory=dict)  # a port name binds outward
    assignments: dict[str, dict[str, str]] = Field(default_factory=dict)  # periph.signal -> port
    rules: list[Rule] = Field(default_factory=list)
    layout: str | None = None  # stored layout schematic, relative to the template folder
    notes: str | None = None
    # sha256 of the layout file's bytes, set by the loader; part of content_sha256
    _layout_sha256: str | None = PrivateAttr(default=None)

    @field_validator("nets", mode="before")
    @classmethod
    def _plain_entries(cls, value: Any) -> Any:
        if not isinstance(value, dict):
            return value
        return {
            name: [{"pin": item} if isinstance(item, str) else item for item in items or []]
            for name, items in value.items()
        }

    @model_validator(mode="after")
    def _consistent(self) -> TemplateDefinition:
        problems: list[str] = []
        cited = set(self.citations)

        def check_cite(where: str, cites: list[str]) -> None:
            if not cites:
                problems.append(f"{where} has no citation")
            for cite in cites:
                if cite not in cited:
                    problems.append(f"{where} cites unknown citation '{cite}'")

        for name, param in self.parameters.items():
            check_cite(f"parameter {name}", param.cite)
            if param.allowed and param.default not in param.allowed:
                problems.append(f"parameter {name}: default {param.default!r} is not allowed")
            for option, cites in param.option_cite.items():
                check_cite(f"parameter {name} option {option}", cites)
        for local, comp in self.components.items():
            if not _LOCAL.match(local):
                problems.append(f"component name '{local}' must be a plain identifier")
            check_cite(f"component {local}", comp.cite)
            for text in [comp.value, *comp.params.values(), comp.dnp]:
                for name in _EXPR.findall(text) if isinstance(text, str) else []:
                    if name not in self.parameters:
                        problems.append(f"component {local} uses unknown parameter {{{name}}}")
            for name, limit in comp.constraints.items():
                check_cite(f"component {local} constraint {name}", limit.cite)
                if limit.max is None and limit.min is None:
                    problems.append(f"component {local} constraint {name} has no min or max")
                for bound in (limit.max, limit.min):
                    for ref in _EXPR.findall(bound) if isinstance(bound, str) else []:
                        if ref not in self.parameters:
                            problems.append(
                                f"component {local} constraint uses unknown parameter {{{ref}}}"
                            )
            if comp.when and comp.when.param not in self.parameters:
                problems.append(f"component {local}: when uses unknown parameter {comp.when.param}")
        for name, spec in self.ports.items():
            if spec.rail is not None and spec.nominal_v is not None:
                check_cite(f"port {name} rail voltages", spec.cite)
        for net, entries in self.nets.items():
            for entry in entries:
                local = entry.pin.split(".", 1)[0]
                if "." not in entry.pin or local not in self.components:
                    problems.append(f"net {net}: '{entry.pin}' is not LOCAL.PIN of a component")
                if entry.when and entry.when.param not in self.parameters:
                    problems.append(f"net {net}: when uses unknown parameter {entry.when.param}")
        for peripheral, signals in self.assignments.items():
            for signal, port_name in signals.items():
                if port_name not in self.ports:
                    problems.append(
                        f"assignment {peripheral}.{signal} names unknown port {port_name}"
                    )
        for rule in self.rules:
            for port_name in rule.same_component:
                if port_name not in self.ports:
                    problems.append(f"rule names unknown port {port_name}")
        for port_name in self.ports:
            if port_name not in self.nets:
                problems.append(f"port {port_name} is not connected to any net of the template")
        if problems:
            raise ValueError("; ".join(problems))
        return self

    # --- status ------------------------------------------------------------------------

    def set_layout_bytes(self, data: bytes) -> None:
        self._layout_sha256 = hashlib.sha256(data).hexdigest()

    def content_sha256(self) -> str:
        """Hash of everything except `review`, including the layout file's bytes when there is
        one (docs/ extracts are not included)."""
        data = self.model_dump(mode="json", by_alias=True, exclude={"review"})
        if self._layout_sha256 is not None:
            data["layout_sha256"] = self._layout_sha256
        canonical = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    @property
    def pending_citations(self) -> list[str]:
        return sorted(name for name, cite in self.citations.items() if cite.pending)

    def pending_citations_for(self, params: dict[str, ParamValue]) -> list[str]:
        """Pending citations that matter for these parameter values: every pending one except
        those cited only by components left out by `when` or by options not chosen. (Verifying
        the template still needs none pending at all.)"""
        used: set[str] = set()
        inactive: set[str] = set()
        for name, param in self.parameters.items():
            used.update(param.cite)
            for option, cites in param.option_cite.items():
                chosen = str(params.get(name)) == option
                (used if chosen else inactive).update(cites)
        for port in self.ports.values():
            used.update(port.cite)
        for comp in self.components.values():
            comp_cites = set(comp.cite)
            for constraint in comp.constraints.values():
                comp_cites.update(constraint.cite)
            active = comp.when is None or comp.when.holds(params)
            (used if active else inactive).update(comp_cites)
        return [c for c in self.pending_citations if c in used or c not in inactive]

    def status(self) -> tuple[str, str]:
        """("verified" | "unverified", why). Verified only if the recorded hash and version
        match the current content."""
        review = self.review
        if review.status != "verified":
            return "unverified", "never verified"
        if review.content_sha256 != self.content_sha256() or review.version != self.version:
            return "unverified", "changed since it was verified"
        return "verified", f"verified by {review.reviewer} on {review.date}"


def substitute(text: ParamValue | None, params: dict[str, ParamValue]) -> ParamValue | None:
    """Replace `{name}` with a parameter's value; a whole-string reference keeps the type."""
    if not isinstance(text, str):
        return text
    whole = _EXPR.fullmatch(text)
    if whole:
        return params[whole[1]]
    return _EXPR.sub(lambda m: str(params[m[1]]), text)
