"""Loads templates from the project's `templates/` and the bundled templates."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from pydantic import ValidationError
from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError

from puffin.templates.models import TemplateDefinition

_TEMPLATE_ID = re.compile(r"^[a-z0-9][a-z0-9_.-]*/[a-z0-9][a-z0-9_.-]*$")


class TemplateLoadError(Exception):
    """A template exists but cannot be used."""


@dataclass(frozen=True)
class LoadedTemplate:
    definition: TemplateDefinition
    path: Path  # the template.yaml
    layout_checked: bool = False  # the stored layout matched the template (kicad-cli)

    @property
    def folder(self) -> Path:
        return self.path.parent


def bundled_templates_dir() -> Path:
    package_root = Path(__file__).resolve().parents[1]
    installed = package_root / "_bundled_templates"
    return installed if installed.is_dir() else package_root.parent / "templates"


class TemplateLibrary:
    """Resolves template ids. Earlier roots take priority over later ones."""

    def __init__(self, roots: Sequence[Path] | None = None) -> None:
        self.roots = list(roots) if roots is not None else [bundled_templates_dir()]
        self._cache: dict[str, LoadedTemplate | None] = {}

    @classmethod
    def for_project(cls, project_dir: Path) -> TemplateLibrary:
        return cls([project_dir / "templates", bundled_templates_dir()])

    def ids(self) -> list[str]:
        found: set[str] = set()
        for root in self.roots:
            for path in root.glob("*/*/template.yaml"):
                found.add(f"{path.parent.parent.name}/{path.parent.name}")
        return sorted(found)

    def get(self, template_id: str) -> LoadedTemplate | None:
        """The template, None if absent, or TemplateLoadError if malformed."""
        if template_id not in self._cache:
            self._cache[template_id] = self._load(template_id)
        return self._cache[template_id]

    def _load(self, template_id: str) -> LoadedTemplate | None:
        if not _TEMPLATE_ID.match(template_id) or ".." in template_id:
            return None
        for root in self.roots:
            path = root / template_id / "template.yaml"
            if path.is_file():
                template = parse_template(template_id, path)
                return LoadedTemplate(template, path, self._check_layout(template, path))
        return None

    def _check_layout(self, template: TemplateDefinition, path: Path) -> bool:
        """A stored layout must match the template; a mismatch fails the load. False when
        there is no layout, or kicad-cli is not available to check it."""
        if template.layout is None:
            return False
        from puffin.library import PartLibrary
        from puffin.library.loader import bundled_parts_dir
        from puffin.templates.layout_check import layout_differences

        parts = [r.parent / "parts" for r in self.roots if (r.parent / "parts").is_dir()]
        library = PartLibrary(list(dict.fromkeys([*parts, bundled_parts_dir()])))
        problems = layout_differences(template, path.parent / template.layout, library)
        if problems is None:
            return False
        if problems:
            raise TemplateLoadError(
                f"{path}: layout {template.layout} does not match the template: "
                + "; ".join(problems)
            )
        return True


def parse_template(template_id: str, path: Path) -> TemplateDefinition:
    try:
        data = YAML(typ="safe").load(path.read_text(encoding="utf-8"))
        template = TemplateDefinition.model_validate(data)
    except (OSError, UnicodeDecodeError, YAMLError, ValidationError) as exc:
        raise TemplateLoadError(f"{path}: {exc}") from exc
    if template.id != template_id:
        raise TemplateLoadError(
            f"{path}: file declares id '{template.id}', expected '{template_id}'"
        )
    if template.layout is not None:
        layout = path.parent / template.layout
        if not layout.resolve().is_relative_to(path.parent.resolve()):
            raise TemplateLoadError(f"{path}: layout {template.layout} is outside the template")
        try:
            template.set_layout_bytes(layout.read_bytes())
        except OSError as exc:
            raise TemplateLoadError(f"{path}: layout {template.layout}: {exc}") from exc
    return template
