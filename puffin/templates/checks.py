"""Live checks on placed templates: unverified, changed since placed, or missing."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from puffin.core.issues import Issue
from puffin.core.models import ProjectModel
from puffin.library import PartLibrary, PartLoadError
from puffin.templates.instantiate import TEMPLATE_CODES, constraint_problems
from puffin.templates.loader import TemplateLibrary, TemplateLoadError


def _issue(code: str, where: str, message: str, hint: str = "") -> Issue:
    return Issue(TEMPLATE_CODES[code], code, where, message, hint)


def template_checker(project_dir: Path) -> Callable[[ProjectModel, PartLibrary], list[Issue]]:
    """A `Project` checker: `template-unverified`, `template-changed`, `template-missing`.

    Unverified is always reported and cannot be overridden; it clears once the engineer runs
    `puffin template verify` on the exact content the instance was made from.
    """
    library = TemplateLibrary.for_project(project_dir)

    def check(model: ProjectModel, parts: PartLibrary) -> list[Issue]:
        issues: list[Issue] = []
        for name, instance in model.instances.items():
            where = f"instances.{name}"
            try:
                loaded = library.get(instance.template)
            except TemplateLoadError as exc:
                issues.append(_issue("template-missing", where, f"template failed to load: {exc}"))
                continue
            if loaded is None:
                issues.append(_issue("template-missing", where,
                                     f"template {instance.template} is not in the library",
                                     "restore templates/" + instance.template))  # fmt: skip
                continue
            template = loaded.definition
            if template.content_sha256() != instance.content_sha256:
                issues.append(_issue(
                    "template-changed", where,
                    f"{instance.template} changed since {name} was placed from it",
                    "review the template's changes; re-place the block if they matter",
                ))  # fmt: skip
                continue
            for local, ref in instance.components.items():
                component = model.components.get(ref)
                try:
                    part = parts.get(component.part) if component else None
                except PartLoadError:
                    part = None
                if component is None or part is None:
                    continue  # reported by validation
                values: dict[str, object] = dict(component.params)
                if component.value is not None:
                    values["value"] = component.value
                for problem in constraint_problems(template, local, part, values, instance.params):
                    issues.append(_issue("template-constraint", f"components.{ref}",
                                         f"{ref}: {problem}",
                                         "change the part, or re-place the block"))  # fmt: skip
            status, why = template.status()
            if status != "verified":
                issues.append(_issue(
                    "template-unverified", where,
                    f"{name} comes from {instance.template} v{template.version}, which is "
                    f"unverified ({why})",
                    "an engineer reviews the template and runs `puffin template verify`",
                ))  # fmt: skip
        return issues

    return check
