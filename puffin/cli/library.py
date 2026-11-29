"""`puffin library index|search|show|new`: the Library (PROTOCOL.md §5)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from puffin.evidence import NEW_TYPES, IndexError_, NewItemError, build_index, new_item
from puffin.evidence.index import Index
from puffin.library.loader import bundled_parts_dir
from puffin.templates.loader import bundled_templates_dir

INDEX_FILE = Path("library") / "index.jsonl"


def library_index(root: Path) -> Index:
    """The Library of `root` plus Puffin's bundled templates and parts."""
    return build_index(root, [bundled_templates_dir()], [bundled_parts_dir()])


def _root(args: argparse.Namespace) -> Path:
    return Path(args.root).resolve()


def cmd_index(_: object, args: argparse.Namespace) -> int:
    try:
        index = library_index(_root(args))
    except IndexError_ as exc:
        print(f"puffin library: {exc}", file=sys.stderr)
        return 1
    counts = index.counts()
    if args.write:
        target = _root(args) / INDEX_FILE
        target.parent.mkdir(parents=True, exist_ok=True)
        header = {"derived": True, "note": "rebuilt by `puffin library index --write`; "
                  "do not edit"}  # fmt: skip
        lines = [json.dumps(header)] + [json.dumps(i.to_dict(body=False), sort_keys=True)
                                        for i in index.items.values()]  # fmt: skip
        target.write_text("\n".join(lines) + "\n", encoding="utf-8")
    if args.json:
        print(json.dumps({"items": len(index.items), "by_type": counts}, indent=2))
    else:
        print(f"{len(index.items)} items: " + ", ".join(f"{k} {v}" for k, v in counts.items()))
        if args.write:
            print(f"wrote {INDEX_FILE} (derived)")
    return 0


def cmd_search(_: object, args: argparse.Namespace) -> int:
    try:
        hits = library_index(_root(args)).search(args.query, args.limit)
    except IndexError_ as exc:
        print(f"puffin library: {exc}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps([h.to_dict() for h in hits], indent=2))
        return 0
    if not hits:
        print("no matches")
    for hit in hits:
        print(f"{hit.item.id}  {hit.item.title}")
        print(f"    {hit.snippet}")
    return 0


def cmd_show(_: object, args: argparse.Namespace) -> int:
    try:
        item = library_index(_root(args)).get(args.id)
    except IndexError_ as exc:
        print(f"puffin library: {exc}", file=sys.stderr)
        return 1
    if item is None:
        print(f"puffin library: no item {args.id}; try `puffin library search`", file=sys.stderr)
        return 2
    data: dict[str, Any] = item.to_dict()
    if args.json:
        print(json.dumps(data, indent=2))
        return 0
    print(f"{item.id}: {item.title}")
    where = item.path + (f" ({item.anchor})" if item.anchor else "")
    print(f"where: {where}" + ("  [derived ID]" if item.derived else ""))
    for key in ("author", "date", "status"):
        if data.get(key):
            print(f"{key}: {data[key]}")
    if item.links:
        print("links: " + ", ".join(item.links))
    if item.source:
        print("source: " + "; ".join(f"{k}: {v}" for k, v in item.source.items()))
    if item.body:
        print()
        print(item.body)
    return 0


def cmd_new(_: object, args: argparse.Namespace) -> int:
    try:
        path = new_item(_root(args), args.type, args.title, args.author, date=args.date,
                        links=args.link or [], document=args.document,
                        location=args.location, url=args.url)  # fmt: skip
    except (NewItemError, IndexError_) as exc:
        print(f"puffin library: {exc}", file=sys.stderr)
        return 1
    print(f"created {path.relative_to(_root(args)).as_posix()} ({path.stem})")
    return 0


def add_parser(commands: Any) -> None:
    library = commands.add_parser("library", help="search and add Library evidence (IDs)")
    actions = library.add_subparsers(dest="action", required=True)

    def common(parser: argparse.ArgumentParser) -> None:
        parser.add_argument("--root", default=".", help="repository or project folder")
        parser.set_defaults(no_project=True, path=None)

    index = actions.add_parser("index", help="build the index; report counts and duplicate IDs")
    index.add_argument("--write", action="store_true", help=f"also write {INDEX_FILE} (derived)")
    index.add_argument("--json", action="store_true")
    common(index)
    index.set_defaults(func=cmd_index)

    search = actions.add_parser("search", help="find items by ID or content")
    search.add_argument("query")
    search.add_argument("--limit", type=int, default=10)
    search.add_argument("--json", action="store_true")
    common(search)
    search.set_defaults(func=cmd_search)

    show = actions.add_parser("show", help="one item, by ID")
    show.add_argument("id")
    show.add_argument("--json", action="store_true")
    common(show)
    show.set_defaults(func=cmd_show)

    new = actions.add_parser("new", help="a new item with front matter under library/")
    new.add_argument("type", choices=sorted(NEW_TYPES), help="SRC, TST or BRD")
    new.add_argument("--title", required=True)
    new.add_argument("--author", required=True, help="a person or an agent")
    new.add_argument("--date", help="YYYY-MM-DD (default: today)")
    new.add_argument("--link", action="append", help="a related ID; repeatable")
    new.add_argument("--document", help="SRC: the source document")
    new.add_argument("--location", help="SRC: section, table or page")
    new.add_argument("--url", help="SRC: where the document is published")
    common(new)
    new.set_defaults(func=cmd_new)
