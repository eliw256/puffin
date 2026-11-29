"""Build the Library index from the files where items live, and search it.

Derived IDs (docs/PROTOCOL_IMPLEMENTATION.md §a):

| Artifact | ID |
|---|---|
| a template | `TPL-<template id>` |
| a template citation | `SRC-<template id>#<citation key>` |
| a template extract, `docs/<stem>.md` | `SRC-<template id>/<stem>` |
| a part file | `PRT-<part id>` |
| a part extract, `parts/<vendor>/docs/<stem>.md` | `SRC-parts/<vendor>/<stem>` |
| a DECISIONS.md table row (`| 11.4 |`) or `##` section | `DEC-11.4`, `DEC-<slug>` |
| a RUN_REPORT.md `#` section | `RUN-<YYYY-MM-DD>-<slug>` |
| a REVIEW.md `#` section | `REV-<YYYY-MM-DD>-<slug>` |

Markdown files with front matter carrying an `id` (under `library/` and `docs/`) are items with
that ID. Two items may never share an ID.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError

from puffin.evidence.items import PREFIXES, Item, read_front_matter, slug

_DATE = re.compile(r"(\d{4}-\d{2}-\d{2})")
Rel = Callable[[Path], str]
_TOKEN = re.compile(r"[a-z0-9]+(?:[._+/-][a-z0-9]+)*")


class IndexError_(Exception):
    """The Library has a problem that makes its IDs ambiguous (a duplicate ID)."""


def _tokens(text: str) -> list[str]:
    found = _TOKEN.findall(text.lower())
    out: list[str] = []
    for token in found:
        out.append(token)
        parts = re.split(r"[._+/-]", token)
        if len(parts) > 1:
            out.extend(p for p in parts if p)
    return out


@dataclass
class Hit:
    item: Item
    score: float
    snippet: str

    def to_dict(self) -> dict[str, object]:
        return {**self.item.to_dict(body=False), "score": round(self.score, 3),
                "snippet": self.snippet}  # fmt: skip


@dataclass
class Index:
    root: Path
    items: dict[str, Item] = field(default_factory=dict)

    def get(self, item_id: str) -> Item | None:
        return self.items.get(item_id)

    def counts(self) -> dict[str, int]:
        return dict(sorted(Counter(i.type for i in self.items.values()).items()))

    def search(self, query: str, limit: int = 10) -> list[Hit]:
        """Exact ID first, then BM25 over title (counted twice) and body."""
        query = query.strip()
        hits: list[Hit] = []
        if query in self.items:
            item = self.items[query]
            hits.append(Hit(item, math.inf, _snippet(item.body, [])))
        terms = list(dict.fromkeys(_tokens(query)))
        if not terms:
            return hits[:limit]
        docs = {i.id: _tokens(i.title) * 2 + _tokens(i.body) + _tokens(i.id) for i in
                self.items.values()}  # fmt: skip
        n = len(docs) or 1
        avg = sum(len(d) for d in docs.values()) / n or 1.0
        df = {t: sum(1 for d in docs.values() if t in set(d)) for t in terms}
        k1, b = 1.4, 0.75
        scored: list[tuple[float, str]] = []
        for item_id, words in docs.items():
            counts = Counter(words)
            score = 0.0
            for term in terms:
                tf = counts.get(term, 0)
                if not tf:
                    continue
                idf = math.log(1 + (n - df[term] + 0.5) / (df[term] + 0.5))
                score += idf * tf * (k1 + 1) / (tf + k1 * (1 - b + b * len(words) / avg))
            if score > 0 and item_id != query:
                scored.append((score, item_id))
        scored.sort(key=lambda s: (-s[0], s[1]))
        for score, item_id in scored[: max(0, limit - len(hits))]:
            item = self.items[item_id]
            hits.append(Hit(item, score, _snippet(item.title + "\n" + item.body, terms)))
        return hits


def _snippet(text: str, terms: list[str], width: int = 160) -> str:
    flat = " ".join(text.split())
    lower = flat.lower()
    starts = [lower.find(t) for t in terms if lower.find(t) >= 0]
    start = max(0, min(starts) - 40) if starts else 0
    out = flat[start : start + width]
    return ("…" if start else "") + out + ("…" if start + width < len(flat) else "")


def build_index(
    root: Path, template_roots: Iterable[Path] = (), part_roots: Iterable[Path] = ()
) -> Index:
    """Every item under `root` (its library/, docs/, templates/ and parts/) plus the extra
    template and part folders (Puffin's bundled ones). IndexError_ on a duplicate ID."""
    root = root.resolve()
    index = Index(root)
    seen: dict[str, str] = {}

    def add(item: Item) -> None:
        if item.id in index.items:
            raise IndexError_(
                f"duplicate Library ID {item.id}: {seen[item.id]} and {item.path}"
                + (f" ({item.anchor})" if item.anchor else "")
            )
        index.items[item.id] = item
        seen[item.id] = item.path + (f" ({item.anchor})" if item.anchor else "")

    def rel(path: Path) -> str:
        try:
            return path.resolve().relative_to(root).as_posix()
        except ValueError:
            return path.resolve().as_posix()

    # items with front matter
    for folder in ("library", "docs"):
        for path in sorted((root / folder).rglob("*.md")):
            meta, body = read_front_matter(path.read_text(encoding="utf-8"))
            if not meta or not isinstance(meta.get("id"), str):
                continue
            source = meta.get("source")
            add(Item(meta["id"], str(meta.get("title", "")), body.strip(), rel(path),
                     author=str(meta.get("author", "")), date=str(meta.get("date", "")),
                     links=[str(x) for x in meta.get("links", []) or []],
                     source=source if isinstance(source, dict) else {},
                     status=str(meta.get("status", "")), derived=False))  # fmt: skip

    # templates, their citations and extracts
    folders = [root / "templates", *template_roots]
    done: set[str] = set()
    for base in dict.fromkeys(f.resolve() for f in folders if f.is_dir()):
        for yaml_path in sorted(base.glob("*/*/template.yaml")):
            tid = f"{yaml_path.parent.parent.name}/{yaml_path.parent.name}"
            if tid in done:
                continue  # the project's copy wins over the bundled one
            done.add(tid)
            for item in _template_items(tid, yaml_path, rel):
                add(item)

    # parts and part extracts
    folders = [root / "parts", *part_roots]
    done = set()
    for base in dict.fromkeys(f.resolve() for f in folders if f.is_dir()):
        for yaml_path in sorted(base.glob("*/*.yaml")):
            pid = f"{yaml_path.parent.name}/{yaml_path.stem}"
            if pid in done:
                continue
            done.add(pid)
            add(_part_item(pid, yaml_path, rel))
        for doc in sorted(base.glob("*/docs/*.md")):
            sid = f"SRC-parts/{doc.parent.parent.name}/{doc.stem}"
            if sid not in index.items:
                add(_extract_item(sid, doc, rel))

    # decisions, run reports, reviews
    for item in _decision_items(root / "docs" / "DECISIONS.md", rel):
        add(item)
    for item in _section_items(root / "docs" / "RUN_REPORT.md", "RUN", rel):
        add(item)
    for item in _section_items(root / "docs" / "REVIEW.md", "REV", rel):
        add(item)
    return index


def _yaml(path: Path) -> dict[str, Any]:
    try:
        data = YAML(typ="safe").load(path.read_text(encoding="utf-8"))
    except (OSError, YAMLError):
        return {}
    return data if isinstance(data, dict) else {}


def _extract_item(item_id: str, path: Path, rel: Rel) -> Item:
    text = path.read_text(encoding="utf-8")
    _, body = read_front_matter(text)
    title = next((line.lstrip("# ").strip() for line in body.splitlines()
                  if line.startswith("#")), path.stem)  # fmt: skip
    return Item(item_id, title, body.strip(), rel(path), status="read")


def _template_items(tid: str, path: Path, rel: Rel) -> list[Item]:
    data = _yaml(path)
    where = rel(path)
    comps = data.get("components")
    comps = comps if isinstance(comps, dict) else {}
    roles = [f"{k}: {v.get('part', '')} {v.get('value', '')} {v.get('role', '')}"
             for k, v in comps.items() if isinstance(v, dict)]  # fmt: skip
    review = data.get("review")
    review = review if isinstance(review, dict) else {}
    body = "\n".join([str(data.get("summary", "")), str(data.get("notes", "")), *roles])
    items = [Item(f"TPL-{tid}", str(data.get("title", tid)), body.strip(), where,
                  status=str(review.get("status", "")))]  # fmt: skip
    cites = data.get("citations") or {}
    for key, cite in cites.items() if isinstance(cites, dict) else []:
        if not isinstance(cite, dict):
            continue
        location = str(cite.get("location", ""))
        source = {k: cite[k] for k in ("document", "location", "url") if k in cite}
        items.append(Item(
            f"SRC-{tid}#{key}", f"{cite.get('document', '')}: {location}",
            str(cite.get("note", "")), where, anchor=f"citations.{key}", links=[f"TPL-{tid}"],
            source=source, status="TODO(verify)" if "TODO(verify)" in location else "read",
        ))  # fmt: skip
    for doc in sorted((path.parent / "docs").glob("*.md")):
        item = _extract_item(f"SRC-{tid}/{doc.stem}", doc, rel)
        item.links = [f"TPL-{tid}"]
        items.append(item)
    return items


def _part_item(pid: str, path: Path, rel: Rel) -> Item:
    data = _yaml(path)
    lines = [str(s) for s in data.get("sources", []) or []]
    pins = data.get("pins") or {}
    for name, pin in pins.items() if isinstance(pins, dict) else []:
        if isinstance(pin, dict) and pin.get("description"):
            lines.append(f"{name}: {pin['description']}")
    ratings = data.get("pin_ratings") or {}
    for name, rating in ratings.items() if isinstance(ratings, dict) else []:
        if isinstance(rating, dict):
            lines.append(f"{name}: {rating.get('cite', '')}")
            lines += [f"{name} {k}: {v}" for k, v in (rating.get("cites") or {}).items()]
    header = path.read_text(encoding="utf-8").split("\nid:", 1)[0]
    comment = "\n".join(line.lstrip("# ") for line in header.splitlines() if line.startswith("#"))
    title = comment.splitlines()[0] if comment else pid
    return Item(f"PRT-{pid}", title, (comment + "\n" + "\n".join(lines)).strip(),
                rel(path))  # fmt: skip


def _decision_items(path: Path, rel: Rel) -> list[Item]:
    if not path.is_file():
        return []
    where = rel(path)
    items: list[Item] = []
    section, slugs = "", Counter[str]()
    buffer: list[str] = []

    def flush() -> None:
        if section and buffer:
            base = f"DEC-{slug(section)}"
            slugs[base] += 1
            item_id = base if slugs[base] == 1 else f"{base}-{slugs[base]}"
            items.append(Item(item_id, section, "\n".join(buffer).strip(), where, anchor=section))

    for line in path.read_text(encoding="utf-8").splitlines():
        row = re.match(r"\|\s*(\d+\.\d+)\s*\|\s*([^|]+)\|(.*)\|\s*$", line)
        if row:
            items.append(Item(f"DEC-{row[1]}", f"{row[1]} {row[2].strip()}",
                              re.sub(r"\*\*", "", row[3]).strip(" |"), where,
                              anchor=f"§{row[1]}"))  # fmt: skip
            continue
        if line.startswith("## "):
            flush()
            section, buffer = line[3:].strip(), []
        elif section:
            buffer.append(line)
    flush()
    return items


def _section_items(path: Path, prefix: str, rel: Rel) -> list[Item]:
    if not path.is_file():
        return []
    where = rel(path)
    items: list[Item] = []
    heading = ""
    buffer: list[str] = []
    used: Counter[str] = Counter()

    def flush() -> None:
        if not heading:
            return
        date = _DATE.search(heading)
        words = _DATE.sub("", heading)
        base = f"{prefix}-{date[1] if date else 'undated'}-{slug(words)}"
        used[base] += 1
        item_id = base if used[base] == 1 else f"{base}-{used[base]}"
        items.append(Item(item_id, heading, "\n".join(buffer).strip(), where, anchor=heading,
                          date=date[1] if date else ""))  # fmt: skip

    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("# "):
            flush()
            heading, buffer = line[2:].strip(), []
        elif heading:
            buffer.append(line)
    flush()
    return items


assert set(PREFIXES) >= {"SRC", "DEC", "RUN", "REV", "TPL", "PRT", "BRD"}
