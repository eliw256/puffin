"""The Library (PROTOCOL.md §5): evidence with IDs, one index, one search.

Stages 1 and 2 of docs/PROTOCOL_IMPLEMENTATION.md:
- **index:** every item found where it already lives, with derived IDs for artifacts that have
  no front matter (templates, citations, extracts, parts, decisions, run reports, reviews);
- **search** by ID or content, **show** one item;
- **new** items with front matter under `library/`, IDs `PREFIX-YYYY-MM-DD-slug` (decision D1),
  at the repository root (decision D2).

The index is derived: rebuilt from the files on every call, so it can't go stale.
"""

from puffin.evidence.index import Index, IndexError_, build_index
from puffin.evidence.items import Item
from puffin.evidence.new import NEW_TYPES, NewItemError, new_item

__all__ = [
    "NEW_TYPES",
    "Index",
    "IndexError_",
    "Item",
    "NewItemError",
    "build_index",
    "new_item",
]
