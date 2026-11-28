"""Check a template's stored layout against the template itself (docs/M5_AUTHORING.md §c).

kicad-cli exports the layout's netlist. Its components must be exactly the template's (by local
name), and its nets exactly the template's nets and ports: the same name, the same pads. Every
component is compared, including those an option leaves out (`when`), so one drawing covers all
options. A template pin on no net must be unconnected in the layout too.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from puffin.kicad.export import KiCadCliError, export_netlist, find_kicad_cli
from puffin.kicad.netlist import NetlistError, read_netlist
from puffin.library import PartLibrary, PartLoadError
from puffin.templates.models import TemplateDefinition

_CACHE: dict[str, list[str]] = {}


def _name(net: str) -> str:
    return net[1:] if net.startswith("/") else net


def layout_differences(
    template: TemplateDefinition, layout: Path, library: PartLibrary
) -> list[str] | None:
    """How the layout differs from the template ([] when it matches), or None when kicad-cli
    is not available to check it."""
    if find_kicad_cli() is None:
        return None
    key = hashlib.sha256(
        (template.content_sha256() + ":" + str(layout.resolve())).encode()
    ).hexdigest()
    if key not in _CACHE:
        _CACHE[key] = _differences(template, layout, library)
    return list(_CACHE[key])


def _differences(template: TemplateDefinition, layout: Path, library: PartLibrary) -> list[str]:
    try:
        netlist = read_netlist(export_netlist(layout))
    except (KiCadCliError, NetlistError) as exc:
        return [f"kicad-cli could not read the layout: {exc}"]
    problems: list[str] = []
    drawn = set(netlist.components)
    wanted = set(template.components)
    problems += [f"{local} is not drawn" for local in sorted(wanted - drawn)]
    problems += [
        f"{ref} is drawn but is not a template component" for ref in sorted(drawn - wanted)
    ]

    # template: net name -> pads, from the part definitions (every pad of a pin)
    pads_of: dict[tuple[str, str], list[str]] = {}
    for local, comp in template.components.items():
        try:
            part = library.get(comp.part)
        except PartLoadError as exc:
            problems.append(f"{local}: {exc}")
            continue
        if part is None:
            problems.append(f"{local}: part {comp.part} is not in the library")
            continue
        for pin, definition in part.pins.items():
            pads_of[(local, pin)] = [str(n) for n in definition.numbers]
    expected: dict[str, set[tuple[str, str]]] = {}
    on_net: set[tuple[str, str]] = set()
    for net, entries in template.nets.items():
        nodes = expected.setdefault(net, set())
        for entry in entries:
            local, pin = entry.pin.split(".", 1)
            for pad in pads_of.get((local, pin), []):
                nodes.add((local, pad))
                on_net.add((local, pad))

    actual: dict[str, set[tuple[str, str]]] = {}
    unconnected: set[tuple[str, str]] = set()
    for kicad_net in netlist.nets:
        found = {(n.ref, n.pin) for n in kicad_net.nodes}
        if kicad_net.kind == "unconnected":
            unconnected |= found
        else:
            actual.setdefault(_name(kicad_net.name), set()).update(found)

    for net in sorted(set(expected) | set(actual)):
        want, got = expected.get(net, set()), actual.get(net, set())
        if net not in actual:
            problems.append(f"net {net} is not in the layout (label it, or use its power symbol)")
        elif net not in expected:
            pads = ", ".join(f"{r}.{p}" for r, p in sorted(got))
            problems.append(f"the layout's net {net} ({pads}) is not a template net or port")
        elif want != got:
            missing = ", ".join(f"{r}.{p}" for r, p in sorted(want - got))
            extra = ", ".join(f"{r}.{p}" for r, p in sorted(got - want))
            detail = "; ".join(x for x in (missing and f"missing {missing}",
                                           extra and f"extra {extra}") if x)  # fmt: skip
            problems.append(f"net {net} differs: {detail}")
    free = {node for node in pads_of_all(pads_of) if node not in on_net and node[0] in drawn}
    wired = sorted(free - unconnected - {n for nodes in actual.values() for n in nodes})
    problems += [f"{r}.{p} is missing from the layout's netlist" for r, p in wired]
    return problems


def pads_of_all(pads_of: dict[tuple[str, str], list[str]]) -> set[tuple[str, str]]:
    return {(local, pad) for (local, _), pads in pads_of.items() for pad in pads}
