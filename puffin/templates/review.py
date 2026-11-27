"""`puffin template verify`: the engineer's sign-off, written into template.yaml.

There is deliberately no MCP tool for this: only a person marks a template verified.
"""

from __future__ import annotations

from datetime import UTC, datetime

from ruamel.yaml.comments import CommentedMap

from puffin.core import yamlio
from puffin.core.fsio import atomic_write
from puffin.templates.loader import LoadedTemplate, parse_template


class VerifyRefused(Exception):
    """The template cannot be marked verified yet."""


def verify_template(
    loaded: LoadedTemplate, reviewer: str, notes: str = "", today: str | None = None
) -> str:
    """Mark the template verified for its current content. Returns the content hash."""
    template = loaded.definition
    if not reviewer.strip():
        raise VerifyRefused("a reviewer name is required")
    pending = template.pending_citations
    if pending:
        raise VerifyRefused(
            f"{len(pending)} citation(s) are still TODO(verify): {', '.join(pending)}"
        )
    document = yamlio.parse(loaded.path.read_bytes())
    digest = template.content_sha256()
    review = CommentedMap()
    review["status"] = "verified"
    review["version"] = template.version
    review["reviewer"] = reviewer.strip()
    review["date"] = today or datetime.now(UTC).date().isoformat()
    review["content_sha256"] = digest
    review["notes"] = notes
    document["review"] = review
    data = yamlio.dump(document)
    template_id = template.id
    atomic_write(loaded.path, data)
    check = parse_template(template_id, loaded.path)
    if check.status()[0] != "verified":  # the write must not have changed the content
        raise VerifyRefused("internal: the template does not read back as verified")
    return digest
