# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Import rules for the MVC layers, and the AST checker that enforces them.

The suite does not move existing packages around (see the epic spec's
"no mass file moves" non-goal): a layer is a *role* a package plays, and the
rules below say which packages each role may import. Every package is opted in
one at a time, so a layer can be migrated without the gate failing for the
packages that have not been migrated yet.
"""

from __future__ import annotations

import ast
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

#: Repository ``src/atboffice`` directory.
SRC_ROOT = Path(__file__).resolve().parents[2] / "src" / "atboffice"


@dataclass(frozen=True)
class LayerRule:
    """Import rule for one package that plays an MVC layer role.

    Attributes:
        layer: Human-readable layer name, used in failure messages.
        package: Dotted package prefix the rule covers, e.g. ``atboffice.control``.
        forbidden: Dotted module prefixes this package must never import.
        allowed_exceptions: Dotted module prefixes that stay legal even when a
            ``forbidden`` prefix also matches them (the longer prefix wins).
        enabled: Opt-in switch. A package is gated only once it has been migrated;
            ``False`` keeps the rule documented without failing the build.
    """

    layer: str
    package: str
    forbidden: tuple[str, ...]
    allowed_exceptions: tuple[str, ...] = ()
    enabled: bool = True
    exempt_modules: frozenset[str] = field(default_factory=frozenset)


#: ``PySide6`` widget toolkit: never importable from Model, Control or MCP.
QT_WIDGETS = ("PySide6.QtWidgets",)
#: The View layer as a whole.
UI_PACKAGE = ("atboffice.ui",)
#: Per-editor View sub-packages that live under ``modules/``.
EDITOR_VIEWS = (
    "atboffice.modules.writer.views",
    "atboffice.modules.writer.dialogs",
    "atboffice.modules.writer.panes",
    "atboffice.modules.spreadsheet.views",
    "atboffice.modules.spreadsheet.dialogs",
    "atboffice.modules.spreadsheet.panes",
    "atboffice.modules.presentation.views",
    "atboffice.modules.presentation.dialogs",
    "atboffice.modules.presentation.panes",
)

#: Packages a host leaves out of its build when it embeds the editor views (#1345): the
#: ``atboffice`` entries of ``atboffice.embed.NUITKA_EXCLUDES``.
EMBED_EXCLUDED = (
    "atboffice.mcp",
    "atboffice.ui.shell",
    "atboffice.ui.dialogs",
    "atboffice.ui.panes",
    "atboffice.core.updater",
    "atboffice.modules.writer.dialogs",
    "atboffice.modules.writer.panes",
    "atboffice.modules.spreadsheet.dialogs",
    "atboffice.modules.spreadsheet.panes",
    "atboffice.modules.presentation.dialogs",
    "atboffice.modules.presentation.panes",
)

#: Every layer rule the architecture gate knows about.
#:
#: ``atboffice.model`` and ``atboffice.control`` are enabled from the start
#: (C0): they are created empty by C1/C2 and must never regress. A per-editor
#: model/io/commands package stays opted out until its editor epic migrates it:
#: Ledger's commands and io are on (#694), Quire's models, io and commands are
#: on (#704), and Lectern's models, io and commands are on (#713).
LAYER_RULES: tuple[LayerRule, ...] = (
    LayerRule(
        layer="Model",
        package="atboffice.model",
        forbidden=QT_WIDGETS + UI_PACKAGE + ("atboffice.control",) + EDITOR_VIEWS,
    ),
    LayerRule(
        layer="Control",
        package="atboffice.control",
        forbidden=QT_WIDGETS + UI_PACKAGE + EDITOR_VIEWS,
    ),
    LayerRule(
        layer="MCP",
        package="atboffice.mcp",
        forbidden=QT_WIDGETS + EDITOR_VIEWS,
        # show_document is the one tool that needs a window, and windows.py is
        # the one module that may reach the shell for it (epic design, §1).
        exempt_modules=("atboffice.mcp.windows",),
    ),
    LayerRule(
        layer="Model (writer)",
        package="atboffice.modules.writer.models",
        forbidden=QT_WIDGETS + UI_PACKAGE + ("atboffice.control",) + EDITOR_VIEWS,
    ),
    LayerRule(
        layer="Model (spreadsheet)",
        package="atboffice.modules.spreadsheet.models",
        forbidden=QT_WIDGETS + UI_PACKAGE + ("atboffice.control",) + EDITOR_VIEWS,
        enabled=False,
    ),
    LayerRule(
        layer="Model (presentation)",
        package="atboffice.modules.presentation.models",
        forbidden=QT_WIDGETS + UI_PACKAGE + ("atboffice.control",) + EDITOR_VIEWS,
    ),
    LayerRule(
        layer="Model (lectern io)",
        package="atboffice.modules.presentation.io",
        forbidden=QT_WIDGETS + UI_PACKAGE + ("atboffice.control",) + EDITOR_VIEWS,
    ),
    LayerRule(
        layer="Control (ledger commands)",
        package="atboffice.modules.spreadsheet.commands",
        forbidden=QT_WIDGETS + UI_PACKAGE + EDITOR_VIEWS,
    ),
    LayerRule(
        layer="Model (ledger io)",
        package="atboffice.modules.spreadsheet.io",
        forbidden=QT_WIDGETS + UI_PACKAGE + ("atboffice.control",) + EDITOR_VIEWS,
    ),
    LayerRule(
        layer="Control (quire commands)",
        package="atboffice.modules.writer.commands",
        forbidden=QT_WIDGETS + UI_PACKAGE + EDITOR_VIEWS,
    ),
    LayerRule(
        layer="Model (quire io)",
        package="atboffice.modules.writer.io",
        forbidden=QT_WIDGETS + UI_PACKAGE + ("atboffice.control",) + EDITOR_VIEWS,
    ),
    LayerRule(
        layer="Control (lectern commands)",
        package="atboffice.modules.presentation.commands",
        forbidden=QT_WIDGETS + UI_PACKAGE + EDITOR_VIEWS,
    ),
    LayerRule(
        layer="Embed",
        package="atboffice.embed",
        forbidden=EMBED_EXCLUDED,
    ),
)


@dataclass(frozen=True)
class Violation:
    """One forbidden import found in a source file."""

    layer: str
    module: str
    lineno: int
    imported: str

    def __str__(self) -> str:
        return f"{self.layer}: {self.module}:{self.lineno} imports {self.imported}"


def module_name_for(path: Path, *, src_root: Path = SRC_ROOT) -> str:
    """Return the dotted module name a source file under ``src_root`` provides."""
    relative = path.relative_to(src_root.parent)
    parts = list(relative.with_suffix("").parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def containing_package(module: str, *, is_package: bool = False) -> str:
    """Return the package that relative imports inside ``module`` resolve against.

    For ``a.b.c`` that is ``a.b``; for the package ``a.b`` itself (an
    ``__init__.py``, where ``is_package`` is True) it is ``a.b``.
    """
    if is_package:
        return module
    return module.rpartition(".")[0] or module


def imported_modules(
    source: str,
    *,
    module: str,
    is_package: bool = False,
    filename: str = "<unknown>",
) -> Iterator[tuple[str, int]]:
    """Yield ``(imported_module, lineno)`` for every import in ``source``.

    Relative imports are resolved against ``module``'s package so that
    ``from ..views import Grid`` is reported with its absolute name.
    """
    tree = ast.parse(source, filename=filename)
    package_parts = containing_package(module, is_package=is_package).split(".")
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name, node.lineno
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                # ``from . import x`` inside package ``a.b`` resolves against ``a.b``;
                # each extra dot climbs one package further up.
                keep = len(package_parts) - node.level + 1
                base = package_parts[:keep] if keep > 0 else []
                target = ".".join([*base, node.module]) if node.module else ".".join(base)
            else:
                target = node.module or ""
            if target:
                yield target, node.lineno


def _matches(imported: str, prefixes: Iterable[str]) -> str | None:
    """Return the longest prefix in ``prefixes`` that ``imported`` belongs to."""
    best: str | None = None
    for prefix in prefixes:
        if imported == prefix or imported.startswith(prefix + "."):
            if best is None or len(prefix) > len(best):
                best = prefix
    return best


def check_source(
    source: str,
    *,
    module: str,
    rule: LayerRule,
    is_package: bool = False,
    filename: str = "<unknown>",
) -> list[Violation]:
    """Return every forbidden import ``source`` makes under ``rule``."""
    if module in rule.exempt_modules:
        return []
    found: list[Violation] = []
    for imported, lineno in imported_modules(
        source, module=module, is_package=is_package, filename=filename
    ):
        hit = _matches(imported, rule.forbidden)
        if hit is None:
            continue
        exempt = _matches(imported, rule.allowed_exceptions)
        if exempt is not None and len(exempt) >= len(hit):
            continue
        found.append(Violation(rule.layer, module, lineno, imported))
    return found


def package_files(rule: LayerRule, *, src_root: Path = SRC_ROOT) -> list[Path]:
    """Return the source files that ``rule`` covers, oldest path order first."""
    relative = rule.package.split(".")[1:]
    directory = src_root.joinpath(*relative)
    if not directory.is_dir():
        return []
    return sorted(directory.rglob("*.py"))


def check_rule(rule: LayerRule, *, src_root: Path = SRC_ROOT) -> list[Violation]:
    """Return every forbidden import inside the package ``rule`` covers."""
    violations: list[Violation] = []
    for path in package_files(rule, src_root=src_root):
        module = module_name_for(path, src_root=src_root)
        violations.extend(
            check_source(
                path.read_text(encoding="utf-8"),
                module=module,
                rule=rule,
                is_package=path.name == "__init__.py",
                filename=str(path),
            )
        )
    return violations
