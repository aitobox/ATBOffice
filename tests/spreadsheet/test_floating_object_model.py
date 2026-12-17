"""The floating-object model lives in the Model layer (#694)."""

from __future__ import annotations

import ast
from pathlib import Path

from atboffice.modules.spreadsheet.models.floating_object import (
    AnchorType,
    CellAnchorPoint,
    FloatingObject,
)
from atboffice.modules.spreadsheet.views import object_layer

MODULE = (
    Path(__file__).resolve().parents[2]
    / "src/atboffice/modules/spreadsheet/models/floating_object.py"
)


def test_floating_object_model_imports_no_qt() -> None:
    tree = ast.parse(MODULE.read_text(encoding="utf-8"))
    imported: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.append(node.module)
    assert not [name for name in imported if name.startswith("PySide6")]
    assert not [name for name in imported if ".views" in name or ".ui" in name]


def test_view_layer_reexports_the_model_types() -> None:
    assert object_layer.FloatingObject is FloatingObject
    assert object_layer.AnchorType is AnchorType
    assert object_layer.CellAnchorPoint is CellAnchorPoint
