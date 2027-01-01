# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The editor views load and run without the packages an embedding host leaves out (#1346)."""

from __future__ import annotations

import ast
from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.architecture.layer_rules import (
    EMBED_EXCLUDED,
    SRC_ROOT,
    imported_modules,
    module_name_for,
)

VIEW_FILES = sorted(
    [
        *(
            path
            for app in ("writer", "spreadsheet", "presentation")
            for path in (SRC_ROOT / "modules" / app / "views").rglob("*.py")
        ),
        *(SRC_ROOT / "modules" / app / "view.py" for app in ("writer", "spreadsheet")),
        *(SRC_ROOT / "drawing").rglob("*.py"),
    ]
)


def _excluded(name: str) -> bool:
    return any(name == prefix or name.startswith(prefix + ".") for prefix in EMBED_EXCLUDED)


def _unguarded(tree: ast.AST) -> Iterator[ast.stmt]:
    """Import statements outside ``try … except ImportError`` and ``if TYPE_CHECKING``."""
    for node in ast.iter_child_nodes(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            yield node
        elif isinstance(node, ast.If) and "TYPE_CHECKING" in ast.unparse(node.test):
            continue
        elif isinstance(node, ast.Try) and any(
            handler.type is not None and "ImportError" in ast.unparse(handler.type)
            for handler in node.handlers
        ):
            for part in (*node.handlers, *node.orelse, *node.finalbody):
                yield from _unguarded(part)
        else:
            yield from _unguarded(node)


@pytest.mark.parametrize("path", VIEW_FILES, ids=lambda p: str(p.relative_to(SRC_ROOT)))
def test_views_import_excluded_packages_only_behind_a_guard(path: Path) -> None:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    module = module_name_for(path)
    found = [
        f"{module}:{node.lineno} imports {name}"
        for node in _unguarded(tree)
        for name, _ in imported_modules(ast.unparse(node), module=module)
        if _excluded(name)
    ]
    assert found == []


def test_a_guarded_import_at_module_level_is_still_lazy() -> None:
    """A dialog imported while the view module loads would pull the whole package in."""
    top_level = [
        f"{module_name_for(path)}:{node.lineno}"
        for path in VIEW_FILES
        for node in ast.parse(path.read_text(encoding="utf-8")).body
        if isinstance(node, (ast.Import, ast.ImportFrom, ast.Try))
        for name, _ in imported_modules(ast.unparse(node), module=module_name_for(path))
        if _excluded(name)
    ]
    assert top_level == []
