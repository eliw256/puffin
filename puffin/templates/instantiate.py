"""Turn a template into one batch of ops (docs/M5_AUTHORING.md §b, "Instantiation").

Deterministic: the same template, graph, schematic refs, bindings and parameters always give
the same ops. Nothing here writes; the ops go through the normal propose/apply pipeline.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from puffin.core.issues import Issue, Severity
from puffin.core.models import ProjectModel, split_endpoint
from puffin.core.units import parse_quantity
from puffin.library import PartDefinition, PartLibrary, PartLoadError
from puffin.templates.models import (
    PARAM_UNITS,
    ParamValue,
    TemplateDefinition,
    substitute,
)

TEMPLATE_CODES: dict[str, Severity] = {
    "template-bad-binding": Severity.ERROR,
    "template-bad-param": Severity.ERROR,
    "template-changed": Severity.WARNING,
    "template-constraint": Severity.ERROR,
    "template-function": Severity.ERROR,
    "template-missing": Severity.WARNING,
    "template-name": Severity.ERROR,
    "template-part": Severity.ERROR,
    "template-port-unbound": Severity.ERROR,
    "template-rule": Severity.ERROR,
    "template-uncited": Severity.ERROR,
    "template-unverified": Severity.WARNING,
}

_INSTANCE = re.compile(r"^[A-Z][A-Z0-9_]*$")
_REF = re.compile(r"^([A-Za-z#_]+)(\d+)$")


class TemplateError(Exception):
    """The template cannot be instantiated as asked. Carries the issues."""

    def __init__(self, issues: list[Issue]) -> None:
        super().__init__("; ".join(issue.message for issue in issues))
        self.issues = issues


def _issue(code: str, where: str, message: str, hint: str = "") -> Issue:
    return Issue(TEMPLATE_CODES[code], code, where, message, hint)


@dataclass
class Placed:
    local: str
    ref: str
    part: str
    value: ParamValue | None
    params: dict[str, ParamValue]
    footprint: str | None
    dnp: bool
    role: str | None
    cite: list[str]


@dataclass
class Instantiation:
    template: TemplateDefinition
    instance: str
    params: dict[str, ParamValue]
    components: list[Placed] = field(default_factory=list)
    nets: dict[str, list[str]] = field(default_factory=dict)  # net -> endpoints added
    joined: list[str] = field(default_factory=list)  # existing nets the block joins
    bindings: dict[str, str] = field(default_factory=dict)
    ops: list[dict[str, Any]] = field(default_factory=list)

    def citations(self) -> list[dict[str, Any]]:
        """Every citation the instance relies on, with what uses it."""
        used: dict[str, list[str]] = {}
        for comp in self.components:
            for cite in comp.cite:
                used.setdefault(cite, []).append(f"{comp.ref} ({comp.local})")
        for name, param in self.template.parameters.items():
            for cite in param.cite + param.option_cite.get(str(self.params[name]), []):
                used.setdefault(cite, []).append(f"parameter {name} = {self.params[name]}")
        for name, port in self.template.ports.items():
            for cite in port.cite:
                used.setdefault(cite, []).append(f"port {name}")
        return [
            {"id": cite, **self.template.citations[cite].model_dump(exclude_none=True),
             "used_by": sorted(set(users))}
            for cite, users in sorted(used.items())
        ]  # fmt: skip

    def to_dict(self) -> dict[str, Any]:
        status, why = self.template.status()
        return {
            "template": self.template.id,
            "version": self.template.version,
            "title": self.template.title,
            "status": status,
            "status_reason": why,
            "instance": self.instance,
            "params": self.params,
            "bindings": self.bindings,
            "components": [vars(c) for c in self.components],
            "nets": self.nets,
            "joined_nets": self.joined,
            "citations": self.citations(),
        }


def resolve_params(
    template: TemplateDefinition, given: Mapping[str, Any]
) -> tuple[dict[str, ParamValue], list[Issue]]:
    issues: list[Issue] = []
    params: dict[str, ParamValue] = {}
    for name in given:
        if name not in template.parameters:
            issues.append(_issue("template-bad-param", f"params.{name}",
                                 f"{template.id} has no parameter '{name}'",
                                 "use one of: " + ", ".join(template.parameters)))  # fmt: skip
    for name, spec in template.parameters.items():
        value = given.get(name, spec.default)
        if spec.type == "bool":
            if isinstance(value, str) and value.lower() in ("true", "false"):
                value = value.lower() == "true"
            if not isinstance(value, bool):
                issues.append(_issue("template-bad-param", f"params.{name}",
                                     f"{name} must be true or false, not {value!r}"))  # fmt: skip
        elif spec.type in PARAM_UNITS:
            try:
                parse_quantity(value, PARAM_UNITS[spec.type])
            except ValueError as exc:
                issues.append(_issue("template-bad-param", f"params.{name}", f"{name}: {exc}"))
        if spec.allowed and value not in spec.allowed:
            choices = ", ".join(str(a) for a in spec.allowed)
            issues.append(_issue("template-bad-param", f"params.{name}",
                                 f"{name} is {value!r}, not one of {choices}",
                                 f"choose one of: {choices}"))  # fmt: skip
        params[name] = value
    return params, issues


def constraint_problems(
    template: TemplateDefinition,
    local: str,
    part: PartDefinition,
    values: Mapping[str, Any],
    params: Mapping[str, ParamValue],
) -> list[str]:
    """Each way the component's parameter `values` break the template's constraints."""
    comp = template.components.get(local)
    problems: list[str] = []
    for name, limit in comp.constraints.items() if comp else []:
        spec = part.parameters.get(name)
        unit = spec.unit if spec else None
        raw = values.get(name)
        if unit is None:
            problems.append(f"{local}.{name}: {part.id} has no {name} with a unit to compare")
            continue
        if raw is None:
            problems.append(f"{local}.{name} is not set; the template requires it")
            continue
        pairs = (("min", limit.min), ("max", limit.max))
        bounds = {key: substitute(bound, dict(params)) for key, bound in pairs if bound is not None}
        try:
            actual = parse_quantity(raw, unit)
            parsed = {key: parse_quantity(bound, unit) for key, bound in bounds.items()
                      if bound is not None}  # fmt: skip
        except ValueError as exc:
            problems.append(f"{local}.{name}: {exc}")
            continue
        cited = ", ".join(limit.cite)
        if "max" in parsed and actual > parsed["max"]:
            problems.append(
                f"{local}.{name} is {raw}, above the limit of {bounds['max']} ({cited})"
            )
        if "min" in parsed and actual < parsed["min"]:
            problems.append(
                f"{local}.{name} is {raw}, below the limit of {bounds['min']} ({cited})"
            )
    return problems


def allocate(prefix: str, taken: set[str]) -> str:
    """The lowest free reference with this prefix (R1, R2, ...)."""
    n = 1
    while f"{prefix}{n}" in taken:
        n += 1
    return f"{prefix}{n}"


def instantiate(
    template: TemplateDefinition,
    model: ProjectModel,
    library: PartLibrary,
    *,
    board: str,
    instance: str,
    bindings: Mapping[str, str],
    params: Mapping[str, Any] | None = None,
    schematic_refs: Iterable[str] = (),
    allow_pending: bool = False,
) -> Instantiation:
    """The ops that place `template` as `instance` on `board`, or TemplateError.

    `schematic_refs` are every reference already used in the board's schematic, managed or
    not, so a new R4 never collides with an unmanaged R4 in KiCad.
    """
    issues: list[Issue] = []
    if not _INSTANCE.match(instance):
        issues.append(_issue("template-name", "instance",
                             f"instance name '{instance}' must be upper case, e.g. USB",
                             "use letters, digits and _; start with a letter"))  # fmt: skip
    if instance in model.instances:
        issues.append(_issue("template-name", "instance", f"instance '{instance}' already exists",
                             "choose another instance name"))  # fmt: skip
    if board not in model.boards:
        issues.append(_issue("template-bad-binding", "board", f"board '{board}' is not defined",
                             "use one of: " + ", ".join(model.boards)))  # fmt: skip
    for port_name in bindings:
        if port_name not in template.ports:
            issues.append(_issue("template-bad-binding", f"bindings.{port_name}",
                                 f"{template.id} has no port '{port_name}'",
                                 "ports: " + ", ".join(template.ports)))  # fmt: skip
    resolved, param_issues = resolve_params(template, params or {})
    issues += param_issues
    pending = template.pending_citations_for(resolved)
    if pending and not allow_pending:
        issues.append(_issue(
            "template-uncited", template.id,
            f"{template.id} has {len(pending)} citation(s) still marked TODO(verify) for these "
            "parameters: " + ", ".join(pending),
            "fill in each citation's location from the source document first",
        ))  # fmt: skip
    if issues:
        raise TemplateError(issues)

    result = Instantiation(template, instance, resolved)
    taken = set(model.components) | set(schematic_refs)
    parts: dict[str, PartDefinition] = {}
    for local, comp in template.components.items():
        if comp.when is not None and not comp.when.holds(resolved):
            continue
        try:
            part = library.get(comp.part)
        except PartLoadError as exc:
            part = None
            issues.append(_issue("template-part", f"components.{local}", str(exc)))
            continue
        if part is None:
            issues.append(_issue("template-part", f"components.{local}",
                                 f"part '{comp.part}' is not in the library",
                                 f"add parts/{comp.part}.yaml"))  # fmt: skip
            continue
        parts[local] = part
        ref = allocate(part.prefix or "U", taken)
        taken.add(ref)
        dnp = substitute(comp.dnp, resolved) if isinstance(comp.dnp, str) else comp.dnp
        result.components.append(Placed(
            local, ref, comp.part, substitute(comp.value, resolved),
            {k: v for k, v in ((k, substitute(v, resolved)) for k, v in comp.params.items())
             if v is not None},
            comp.footprint, bool(dnp), comp.role, list(comp.cite),
        ))  # fmt: skip
    for placed in result.components:
        values = dict(placed.params)
        if placed.value is not None:
            values["value"] = placed.value
        for problem in constraint_problems(template, placed.local, parts[placed.local], values,
                                           resolved):  # fmt: skip
            issues.append(_issue("template-constraint", f"components.{placed.local}", problem))
    ref_of = {p.local: p.ref for p in result.components}
    if issues:
        raise TemplateError(issues)

    net_of: dict[str, str] = {e: n for n, eps in model.nets.items() for e in eps}
    bound_endpoint: dict[str, str] = {}
    connects: list[dict[str, Any]] = []
    rails: dict[str, dict[str, Any]] = {}
    for net, entries in template.nets.items():
        endpoints: list[str] = []
        for entry in entries:
            if entry.when is not None and not entry.when.holds(resolved):
                continue
            local, pin = entry.pin.split(".", 1)
            if local not in ref_of:
                continue  # the component is left out by its own `when`
            if pin not in parts[local].pins:
                missing = f"{entry.pin}: {parts[local].id} has no pin '{pin}'"
                issues.append(_issue("template-part", f"nets.{net}", missing))
                continue
            endpoints.append(f"{ref_of[local]}.{pin}")
        spec = template.ports.get(net)
        if spec is None:
            name = f"{instance}_{net}"
            if name in model.nets:
                issues.append(_issue("template-name", f"nets.{net}", f"net {name} already exists",
                                     "choose another instance name"))  # fmt: skip
        else:
            binding = bindings.get(net)
            target_ref = binding.split(".", 1)[0] if binding and "." in binding else None
            is_endpoint = target_ref is not None and target_ref in model.components
            if binding is None:
                if spec.required:
                    issues.append(_issue("template-port-unbound", f"bindings.{net}",
                                         f"port {net} ({spec.kind}) is not bound",
                                         "bind it to a net or a COMPONENT.PIN"))  # fmt: skip
                    continue
                name = f"{instance}_{net}"
            elif is_endpoint:
                assert binding is not None
                ref, pin = split_endpoint(binding)
                try:
                    part = library.get(model.components[ref].part)
                except PartLoadError:
                    part = None
                if part is None or pin not in part.pins:
                    issues.append(_issue("template-bad-binding", f"bindings.{net}",
                                         f"{binding} is not a pin of {ref}"))  # fmt: skip
                    continue
                if (
                    spec.requires_function
                    and spec.requires_function not in part.pins[pin].functions
                ):
                    issues.append(_issue(
                        "template-function", f"bindings.{net}",
                        f"port {net} needs a pin with {spec.requires_function}; {binding} has "
                        + (", ".join(part.pins[pin].functions) or "no functions"),
                        "pins that offer it: " + ", ".join(
                            f"{ref}.{p}" for p, d in part.pins.items()
                            if spec.requires_function in d.functions) or "none on this part",
                    ))  # fmt: skip
                    continue
                bound_endpoint[net] = binding
                name = net_of.get(binding, f"{instance}_{net}")
                if binding not in net_of:
                    endpoints.append(binding)
            else:
                assert binding is not None
                if spec.must_bind == "pin":
                    issues.append(_issue("template-bad-binding", f"bindings.{net}",
                                         f"port {net} must bind to a COMPONENT.PIN, not a net",
                                         "e.g. U1.GPIO20"))  # fmt: skip
                    continue
                name = binding
                if spec.requires_function and not any(
                    _has_function(model, library, e, spec.requires_function)
                    for e in model.nets.get(binding, [])
                ):
                    lacking = f"net {binding} has no pin with {spec.requires_function}"
                    issues.append(_issue("template-function", f"bindings.{net}", lacking))
                    continue
            result.bindings[net] = binding or name
            if name in model.nets and name not in result.joined:
                result.joined.append(name)
            if spec.rail is not None and spec.nominal_v is not None and spec.max_v is not None:
                declared = model.rails.get(spec.rail)
                listed = list(declared.nets) if declared else []
                rail_entry = rails.setdefault(spec.rail, {
                    "nominal_v": declared.nominal_v if declared else spec.nominal_v,
                    "max_v": declared.max_v if declared else spec.max_v,
                    "nets": listed,
                })  # fmt: skip
                if name not in rail_entry["nets"]:
                    rail_entry["nets"].append(name)
        if endpoints:
            result.nets[name] = endpoints
            connects.append({"op": "connect", "net": name, "endpoints": endpoints})

    for rule in template.rules:
        refs = {split_endpoint(bound_endpoint[p])[0] for p in rule.same_component
                if p in bound_endpoint}  # fmt: skip
        if len(refs) > 1:
            issues.append(_issue("template-rule", "bindings",
                                 f"ports {', '.join(rule.same_component)} must bind to one "
                                 f"component, got {', '.join(sorted(refs))}",
                                 rule.description or ""))  # fmt: skip

    assigns: list[dict[str, Any]] = []
    for peripheral, signals in template.assignments.items():
        for signal, port_name in signals.items():
            if port_name not in result.bindings:
                continue  # unbound or invalid: already reported
            endpoint = bound_endpoint.get(port_name)
            if endpoint is None:
                bound_net = result.bindings.get(port_name)
                token = f"{peripheral}.{signal}"
                found = [e for e in model.nets.get(bound_net or "", [])
                         if _has_function(model, library, e, token)]  # fmt: skip
                if len(found) != 1:
                    issues.append(_issue("template-bad-binding", f"bindings.{port_name}",
                                         f"cannot tell which pin carries {token} on {bound_net}",
                                         "bind the port to that pin directly"))  # fmt: skip
                    continue
                endpoint = found[0]
            component, pin = split_endpoint(endpoint)
            current = model.assignments.get(component, {}).get(peripheral, {}).get(signal)
            if current != pin:
                assigns.append({"op": "assign_pin", "component": component,
                                "peripheral": peripheral, "signal": signal,
                                "pin": pin})  # fmt: skip
    if issues:
        raise TemplateError(issues)

    status, _ = template.status()
    ops: list[dict[str, Any]] = []
    for placed in result.components:
        op: dict[str, Any] = {"op": "add_component", "ref": placed.ref, "part": placed.part,
                              "board": board}  # fmt: skip
        if placed.value is not None:
            op["value"] = placed.value
        if placed.params:
            op["params"] = placed.params
        if placed.footprint is not None:
            op["footprint"] = placed.footprint
        if placed.dnp:
            op["dnp"] = True
        ops.append(op)
    for rail, rail_spec in sorted(rails.items()):
        ops.append({"op": "set_rail", "name": rail, **rail_spec})
    ops += connects + assigns
    ops.append({
        "op": "add_instance", "name": instance, "template": template.id,
        "version": template.version, "content_sha256": template.content_sha256(),
        "review": status, "params": resolved, "bindings": result.bindings,
        "components": ref_of,
    })  # fmt: skip
    result.ops = ops
    return result


def _has_function(model: ProjectModel, library: PartLibrary, endpoint: str, token: str) -> bool:
    ref, pin = split_endpoint(endpoint)
    component = model.components.get(ref)
    if component is None:
        return False
    try:
        part = library.get(component.part)
    except PartLoadError:
        return False
    return part is not None and pin in part.pins and token in part.pins[pin].functions
