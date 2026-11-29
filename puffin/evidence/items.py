"""One Library item and the front-matter format (PROTOCOL.md §5)."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from typing import Any

from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError

PREFIXES = {
    "SRC": "source extract",
    "DEC": "decision",
    "REV": "review",
    "RUN": "run report",
    "TST": "test report",
    "MSG": "channel message",
    "PRP": "proposal",
    "BRD": "design board",
    "TPL": "template",
    "PRT": "part",
}
_FRONT = re.compile(r"\A---\n(.*?)\n---\n", re.S)


@dataclass
class Item:
    id: str
    title: str
    body: str
    path: str  # repository-relative file the item lives in
    anchor: str = ""  # where in the file: a heading, a citation key
    author: str = ""
    date: str = ""
    links: list[str] = field(default_factory=list)
    source: dict[str, Any] = field(default_factory=dict)  # facts: document, location, url
    status: str = ""  # facts: "read" or "TODO(verify)"
    derived: bool = True  # True: the ID is derived from where the item lives

    @property
    def type(self) -> str:
        return self.id.split("-", 1)[0]

    @property
    def sha256(self) -> str:
        return hashlib.sha256((self.title + "\n" + self.body).encode("utf-8")).hexdigest()

    def to_dict(self, body: bool = True) -> dict[str, Any]:
        data: dict[str, Any] = {
            "id": self.id,
            "type": PREFIXES.get(self.type, self.type),
            "title": self.title,
            "path": self.path,
            "derived": self.derived,
            "sha256": self.sha256,
        }
        for key in ("anchor", "author", "date", "status"):
            if getattr(self, key):
                data[key] = getattr(self, key)
        if self.links:
            data["links"] = self.links
        if self.source:
            data["source"] = self.source
        if body:
            data["body"] = self.body
        return data


def read_front_matter(text: str) -> tuple[dict[str, Any] | None, str]:
    """(front matter, body) of a Markdown file; (None, text) when it has none."""
    match = _FRONT.match(text)
    if match is None:
        return None, text
    try:
        data = YAML(typ="safe").load(match[1])
    except YAMLError:
        return None, text
    return (data if isinstance(data, dict) else None), text[match.end() :]


def slug(text: str, limit: int = 48) -> str:
    """Lower-case words joined by hyphens: "Run 2 report (evening)" -> "run-2-report-evening"."""
    words = re.findall(r"[a-z0-9]+", text.lower())
    out = "-".join(words)
    return out[:limit].rstrip("-") or "item"
