"""`puffin library new`: a new Library item with front matter (PROTOCOL.md §5).

IDs are `PREFIX-YYYY-MM-DD-slug` (decision D1): they need no central counter, so two agents on
parallel branches can't take the same number. Items go under `library/` at the repository root
(decision D2). Only the types with no other home are created here: decisions stay in
DECISIONS.md (the engineer's), reviews and run reports in the channel files.
"""

from __future__ import annotations

import datetime as dt
import re
from pathlib import Path

from ruamel.yaml import YAML

from puffin.evidence.index import build_index
from puffin.evidence.items import PREFIXES, slug

NEW_TYPES = {"SRC": "sources", "TST": "tests", "BRD": "boards"}
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class NewItemError(Exception):
    """The item can't be created; the message says why."""


def new_item(
    root: Path,
    prefix: str,
    title: str,
    author: str,
    *,
    date: str | None = None,
    links: list[str] | None = None,
    document: str | None = None,
    location: str | None = None,
    url: str | None = None,
    body: str = "",
) -> Path:
    """Write `library/<folder>/<ID>.md` and return its path. NewItemError if the type isn't
    one created here, the title or author is blank, or the ID already exists."""
    prefix = prefix.upper()
    if prefix not in NEW_TYPES:
        allowed = ", ".join(f"{p} ({PREFIXES[p]})" for p in NEW_TYPES)
        raise NewItemError(f"'{prefix}' items aren't created here; use one of: {allowed}")
    if not title.strip() or not author.strip():
        raise NewItemError("a Library item needs a title and an author")
    day = date or dt.date.today().isoformat()
    if not _DATE.match(day):
        raise NewItemError(f"date '{day}' must look like YYYY-MM-DD")
    item_id = f"{prefix}-{day}-{slug(title)}"
    path = root / "library" / NEW_TYPES[prefix] / f"{item_id}.md"
    if path.exists() or build_index(root).get(item_id) is not None:
        raise NewItemError(f"{item_id} already exists; choose a different title")
    meta: dict[str, object] = {"id": item_id, "title": title.strip(), "author": author.strip(),
                               "date": day, "links": list(links or [])}  # fmt: skip
    if prefix == "SRC":
        source = {k: v for k, v in (("document", document), ("location", location),
                                    ("url", url)) if v}  # fmt: skip
        meta["source"] = source
        meta["status"] = "TODO(verify)"  # read and cite the source, then mark it read
    path.parent.mkdir(parents=True, exist_ok=True)
    from io import StringIO

    out = StringIO()
    yaml = YAML()
    yaml.default_flow_style = False
    yaml.dump(meta, out)
    text = f"---\n{out.getvalue()}---\n\n# {title.strip()}\n\n{body.strip()}\n".rstrip() + "\n"
    path.write_text(text, encoding="utf-8")
    return path
