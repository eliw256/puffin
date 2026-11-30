"""Loads part definitions from project-local and bundled part directories."""

from __future__ import annotations

import re
from collections.abc import Sequence
from pathlib import Path

from pydantic import ValidationError
from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError

from puffin.library.models import PartDefinition

_PART_ID = re.compile(r"^[a-z0-9][a-z0-9_.-]*/[a-z0-9][a-z0-9_.-]*$")


_CONN_ID = re.compile(r"^generic/connector-1x(0[1-9]|[1-3][0-9]|40)$")
_CONN_LIB_ID = re.compile(r"^Connector_Generic:Conn_01x(0[1-9]|[1-3][0-9]|40)$")


def _synthesized(part_id: str) -> PartDefinition | None:
    """Generic single-row connectors, 1 to 40 pins, numbered like KiCad's Conn_01xNN."""
    match = _CONN_ID.match(part_id)
    if not match:
        return None
    count = int(match[1])
    return PartDefinition.model_validate(
        {
            "id": part_id,
            "kind": "connector",
            "prefix": "J",
            "symbol": f"Connector_Generic:Conn_01x{match[1]}",
            "sources": [
                f"KiCad 9.0.0 symbol library, Connector_Generic:Conn_01x{match[1]}: pins 1-{count}"
            ],
            "parameters": {
                "value": {"description": "part number or description"},
                "pitch": {"description": "e.g. 2.54mm"},
                "rating_a": {"unit": "A", "description": "current per contact"},
            },
            "pins": {str(n): {"numbers": [n], "type": "passive"} for n in range(1, count + 1)},
        }
    )


class PartLoadError(Exception):
    """A part definition exists but cannot be used."""


def bundled_parts_dir() -> Path:
    package_root = Path(__file__).resolve().parents[1]
    installed = package_root / "_bundled_parts"
    return installed if installed.is_dir() else package_root.parent / "parts"


class PartLibrary:
    """Resolves part ids. Earlier roots take priority over later ones."""

    def __init__(self, roots: Sequence[Path] | None = None) -> None:
        self.roots = list(roots) if roots is not None else [bundled_parts_dir()]
        self._cache: dict[str, PartDefinition | None] = {}
        self._adopt: dict[str, str] | None = None

    @classmethod
    def for_project(cls, project_dir: Path) -> PartLibrary:
        return cls([project_dir / "parts", bundled_parts_dir()])

    def get(self, part_id: str) -> PartDefinition | None:
        """Return the part, None if absent, or raise PartLoadError if malformed."""
        if part_id not in self._cache:
            self._cache[part_id] = self._load(part_id) or _synthesized(part_id)
        return self._cache[part_id]

    def ids(self) -> list[str]:
        """Every part file's id across the roots (synthesized parts aren't listed)."""
        found = {f"{path.parent.name}/{path.stem}" for root in self.roots
                 for path in root.glob("*/*.yaml")}  # fmt: skip
        return sorted(found)

    def adopted_part(self, lib_id: str) -> str | None:
        """The part a KiCad symbol of `lib_id` is adopted as on import, or None.

        Part files declare the lib_ids they adopt (`adopt:`); generic single-row connectors
        (`Connector_Generic:Conn_01xNN`) map to the synthesized `generic/connector-1xNN`.
        """
        match = _CONN_LIB_ID.match(lib_id)
        if match:
            return f"generic/connector-1x{match[1]}"
        if self._adopt is None:
            self._adopt = {}
            for root in reversed(self.roots):  # earlier roots win
                for path in sorted(root.glob("*/*.yaml")):
                    part_id = f"{path.parent.name}/{path.stem}"
                    try:
                        part = self.get(part_id)
                    except PartLoadError:
                        continue
                    for item in part.adopt if part else []:
                        self._adopt[item] = part_id
        return self._adopt.get(lib_id)

    def _load(self, part_id: str) -> PartDefinition | None:
        if not _PART_ID.match(part_id) or ".." in part_id:
            return None
        for root in self.roots:
            path = root / f"{part_id}.yaml"
            if path.is_file():
                return self._parse(part_id, path)
        return None

    @staticmethod
    def _parse(part_id: str, path: Path) -> PartDefinition:
        try:
            data = YAML(typ="safe").load(path.read_text(encoding="utf-8"))
            part = PartDefinition.model_validate(data)
        except (OSError, UnicodeDecodeError, YAMLError, ValidationError) as exc:
            raise PartLoadError(f"{path}: {exc}") from exc
        if part.id != part_id:
            raise PartLoadError(f"{path}: file declares id '{part.id}', expected '{part_id}'")
        return part
