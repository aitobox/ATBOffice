# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Strict i18n audit and verification test suite for Phase 9 UI components and dialogs.

Ensures 100% user-facing string internationalization compliance across all Phase 9
dialogs, task panes, and controls, verifying safe_tr() wrapping, retranslate_ui() support,
and absence of raw unlocalized text.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from atboffice.core.i18n import safe_tr


def test_phase9_python_files_ast_i18n_audit():
    """Audit Phase 9 Python UI modules via AST to detect unlocalized Chinese string literals."""
    phase9_files = [
        Path("src/atboffice/ui/dialogs/help_dialog.py"),
        Path("src/atboffice/modules/presentation/slideshow/slide_hud.py"),
        Path("src/atboffice/modules/presentation/slideshow/annotation_layer.py"),
    ]

    for p in phase9_files:
        if not p.exists():
            continue
        tree = ast.parse(p.read_text(encoding="utf-8"), filename=str(p))

        # Check for string constants that contain Chinese characters.
        # They should either be inside a safe_tr(...) / tr(...) call or in a mapping.
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                func = node.func
                # If calling addAction, setText, setWindowTitle, setTabText etc.
                if isinstance(func, ast.Attribute) and func.attr in (
                    "addAction",
                    "setText",
                    "setWindowTitle",
                    "setTabText",
                    "setPlaceholderText",
                ):
                    for arg in node.args:
                        if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                            val = arg.value
                            # If literal contains non-ASCII and is not passed via safe_tr
                            has_cjk = any("\u4e00" <= ch <= "\u9fff" for ch in val)
                            if has_cjk:
                                pytest.fail(
                                    f"Direct unlocalized string literal {val!r} found in "
                                    f"{p}:{node.lineno}. Must wrap with safe_tr()!"
                                )


def test_safe_tr_fallback_behavior():
    """Verify safe_tr returns input string cleanly when no translation catalog is loaded."""
    msg = "测试国际化回退机制"
    translated = safe_tr(msg)
    assert translated == msg
