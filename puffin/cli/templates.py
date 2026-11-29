"""`puffin template list|show|verify|add` (docs/M5_AUTHORING.md §b)."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable
from typing import Any

from puffin.cli.edit import _print_issues
from puffin.core import Project
from puffin.mcp.service import PuffinService, ToolError, list_templates, template_detail
from puffin.templates.loader import TemplateLibrary, TemplateLoadError
from puffin.templates.review import VerifyRefused, verify_template


def _pairs(items: list[str], what: str) -> dict[str, str]:
    result: dict[str, str] = {}
    for item in items:
        key, sep, value = item.partition("=")
        if not sep or not key:
            raise ValueError(f"{what} '{item}' must look like NAME=VALUE")
        result[key] = value
    return result


def _library(project: Project | None) -> TemplateLibrary:
    """The project's templates (then the bundled ones), or only the bundled ones when the
    command runs outside a project."""
    if project is None:
        return TemplateLibrary()
    return TemplateLibrary.for_project(project.path.parent)


def cmd_list(project: Project | None, args: argparse.Namespace) -> int:
    data = list_templates(_library(project))["templates"]
    if args.json:
        print(json.dumps(data, indent=2))
        return 0
    for entry in data:
        if "error" in entry:
            print(f"{entry['id']}: failed to load: {entry['error']}")
            continue
        pending = len(entry["pending_citations"])
        print(
            f"{entry['id']} v{entry['version']}  {entry['status'].upper()}  {entry['title']}"
            + (f"  ({pending} citation(s) TODO(verify))" if pending else "")
        )
    return 0


def cmd_show(project: Project | None, args: argparse.Namespace) -> int:
    try:
        loaded = _library(project).get(args.template)
    except TemplateLoadError as exc:
        print(f"puffin template: {exc}", file=sys.stderr)
        return 2
    if loaded is None:
        print(f"puffin template: no template '{args.template}'", file=sys.stderr)
        return 2
    data = template_detail(loaded.definition)
    if args.json:
        print(json.dumps(data, indent=2))
        return 0
    definition = data["definition"]
    print(f"{data['id']} v{data['version']}: {data['title']}")
    print(f"status: {data['status']} ({data['status_reason']})")
    print(f"summary: {data['summary']}")
    print("ports:")
    for name, port in data["ports"].items():
        print(
            f"  {name}: {port['kind']}"
            + (f", {port['description']}" if "description" in port else "")
        )
    print("parameters:")
    for name, param in data["parameters"].items():
        print(f"  {name} = {param['default']!r}  (cites {', '.join(param['cite'])})")
    print("components:")
    for local, comp in definition["components"].items():
        value = f" {comp['value']}" if "value" in comp else ""
        print(f"  {local}: {comp['part']}{value}  (cites {', '.join(comp['cite'])})")
    print("citations:")
    for name, cite in definition["citations"].items():
        print(f"  {name}: {cite['document']}, {cite['location']}")
    return 0


def cmd_verify(project: Project | None, args: argparse.Namespace) -> int:
    try:
        loaded = _library(project).get(args.template)
    except TemplateLoadError as exc:
        print(f"puffin template: {exc}", file=sys.stderr)
        return 2
    if loaded is None:
        print(f"puffin template: no template '{args.template}'", file=sys.stderr)
        return 2
    try:
        digest = verify_template(loaded, args.reviewer, args.notes or "")
    except VerifyRefused as exc:
        print(f"puffin template: not verified: {exc}", file=sys.stderr)
        return 1
    print(
        f"puffin template: {args.template} v{loaded.definition.version} verified by "
        f"{args.reviewer} (content {digest[:12]}); any later edit makes it unverified again"
    )
    return 0


def cmd_add(
    project: Project, args: argparse.Namespace, prompt: Callable[[str], str] | None = None
) -> int:
    try:
        bindings = _pairs(args.bind, "--bind")
        params = _pairs(args.param, "--param")
    except ValueError as exc:
        print(f"puffin template add: {exc}", file=sys.stderr)
        return 2
    service = PuffinService(project.path)
    try:
        proposal = service.propose_template(
            args.template, args.board, args.instance, bindings, params, writeback=args.writeback
        )
    except ToolError as exc:
        print(f"puffin template add: {exc.issue}", file=sys.stderr)
        return 2
    payload: dict[str, Any] = {"proposal": proposal, "applied": False}

    def done(code: int, message: str = "") -> int:
        if args.json:
            print(json.dumps(payload, indent=2))
        elif message:
            print(message)
        return code

    if not args.json:
        info = proposal.get("template")
        if info:
            print(f"{info['template']} v{info['version']} as {info['instance']}: {info['status']}")
            for comp in info["components"]:
                print(f"  {comp['ref']} ({comp['local']}) {comp['part']} {comp['value'] or ''}"
                      + ("  DNP" if comp["dnp"] else ""))  # fmt: skip
            print("citations:")
            for cite in info["citations"]:
                print(f"  {cite['id']}: {cite['document']}, {cite['location']}")
        print(proposal.get("diff", ""), end="")
        for plan in proposal.get("writeback", []):
            print(
                f"schematic {plan['schematic']}: "
                + ("verified by kicad-cli" if plan.get("verified") else plan.get("reason", ""))
            )
            for edit in plan.get("edits", []):
                print(f"  {edit}")
            for violation in plan.get("erc_new", []):
                print(f"  new ERC: {violation}")
            for finding in plan.get("lint", []):
                print(
                    f"  lint {finding['severity']}[{finding['code']}] {finding['where']}: "
                    f"{finding['message']}"
                )
        if args.preview and proposal.get("writeback"):
            _write_preview(service, proposal, args.preview)
        _print_issues("errors:", proposal.get("errors", []) + proposal.get("introduced_errors", []))
        _print_issues("warnings:", proposal.get("warnings", []))
    if not proposal["ok"]:
        return done(1, "puffin template add: nothing applied")
    if args.dry_run:
        return done(0, "puffin template add: dry run, nothing applied")
    if not args.yes:
        if not sys.stdin.isatty():
            print("puffin template add: refusing to apply without --yes (no terminal)",
                  file=sys.stderr)  # fmt: skip
            return done(1)
        answer = (prompt or input)("apply this change? [y/N] ").strip().lower()
        if answer not in {"y", "yes"}:
            return done(1, "puffin template add: cancelled, nothing applied")
    try:
        payload["result"] = service.apply_edit(proposal["proposal_id"])
    except ToolError as exc:
        print(f"puffin template add: {exc.issue}", file=sys.stderr)
        return done(1)
    payload["applied"] = True
    return done(0, f"puffin template add: placed {args.instance} in {project.path.name}")


def _write_preview(service: PuffinService, proposal: dict[str, Any], target: str) -> None:
    """PNG (and SVG next to it) of the incoming area, from the verified schematic bytes."""
    from pathlib import Path

    from puffin.kicad.render import render

    plan = service.proposals[proposal["proposal_id"]].writeback[0] if proposal["proposal_id"] \
        else None  # fmt: skip
    if plan is None or not plan.modified:
        return
    svg, png = render(service.root / plan.schematic, plan.area, plan.modified)  # type: ignore[attr-defined]
    out = Path(target)
    out.write_bytes(png)
    out.with_suffix(".svg").write_text(svg, encoding="utf-8")
    print(f"preview: {out} ({out.with_suffix('.svg').name} beside it)")


PATH_HELP = (
    "puffin.yaml or its directory (default: the current folder; outside a project, Puffin's "
    "bundled templates)"
)


def add_parser(commands: Any) -> None:
    template = commands.add_parser("template", help="list, inspect, verify and place templates")
    actions = template.add_subparsers(dest="action", required=True)

    listing = actions.add_parser("list", help="templates with their review status")
    listing.add_argument("--path", help=PATH_HELP)
    listing.add_argument("--json", action="store_true")
    listing.set_defaults(func=cmd_list, project_optional=True)

    show = actions.add_parser("show", help="a template's ports, values and citations")
    show.add_argument("template", help="template id, e.g. puffin/usb-c-sink-usb2")
    show.add_argument("--path", help=PATH_HELP)
    show.add_argument("--json", action="store_true")
    show.set_defaults(func=cmd_show, project_optional=True)

    verify = actions.add_parser(
        "verify", help="sign off a template's current content (engineers only; no MCP tool)"
    )
    verify.add_argument("template")
    verify.add_argument("--reviewer", required=True, help="your name, recorded in the template")
    verify.add_argument("--notes", help="what you checked")
    verify.add_argument("--path", help=PATH_HELP)
    verify.set_defaults(func=cmd_verify, project_optional=True)

    add = actions.add_parser("add", help="place a template as one proposal")
    add.add_argument("template")
    add.add_argument("--board", required=True)
    add.add_argument("--instance", required=True, help="instance name, e.g. USB")
    add.add_argument("--bind", action="append", default=[], metavar="PORT=NET_OR_PIN")
    add.add_argument("--param", action="append", default=[], metavar="NAME=VALUE")
    add.add_argument("--path", default=".", help="puffin.yaml or its directory")
    add.add_argument(
        "--writeback",
        action="store_true",
        help="also place the block in the board's KiCad schematic (verified)",
    )
    add.add_argument(
        "--preview",
        metavar="FILE.png",
        help="with --writeback: write a PNG (and SVG) of the incoming area",
    )
    add.add_argument("--dry-run", action="store_true")
    add.add_argument("--yes", action="store_true")
    add.add_argument("--json", action="store_true")
    add.set_defaults(func=cmd_add)
