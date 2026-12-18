# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Architecture gate: the MVC layers may not import across their boundaries.

The rules themselves live in :mod:`tests.architecture.layer_rules`; this module
runs them over the tree and proves the checker reports a forbidden import
instead of passing everything silently.
"""

from __future__ import annotations

import pytest

from tests.architecture.layer_rules import (
    LAYER_RULES,
    LayerRule,
    check_rule,
    check_source,
    imported_modules,
    module_name_for,
    package_files,
)

ENABLED_RULES = [rule for rule in LAYER_RULES if rule.enabled]
OPTED_OUT_RULES = [rule for rule in LAYER_RULES if not rule.enabled]


@pytest.mark.parametrize("rule", ENABLED_RULES, ids=lambda r: r.package)
def test_enabled_package_has_no_forbidden_imports(rule: LayerRule) -> None:
    """Every opted-in package stays inside its layer."""
    violations = check_rule(rule)
    assert violations == [], "Layer boundary violated:\n" + "\n".join(str(v) for v in violations)


@pytest.mark.parametrize("rule", LAYER_RULES, ids=lambda r: r.package)
def test_rule_package_prefix_is_well_formed(rule: LayerRule) -> None:
    """A rule must name an ``atboffice`` package and forbid at least one prefix."""
    assert rule.package.startswith("atboffice.")
    assert rule.forbidden, f"{rule.package} forbids nothing"
    assert rule.package not in rule.forbidden


def test_every_layer_rule_package_is_unique() -> None:
    """Two rules must not silently shadow each other."""
    packages = [rule.package for rule in LAYER_RULES]
    assert len(packages) == len(set(packages))


def test_opted_out_rules_are_recorded_for_their_epic() -> None:
    """The opted-out rules stay listed so a later epic can switch them on."""
    opted_out = {rule.package for rule in OPTED_OUT_RULES}
    assert "atboffice.modules.spreadsheet.models" in opted_out


def test_ledger_commands_and_io_are_enforced() -> None:
    """Epic #687 switched Ledger's Control commands and its file io on (#694)."""
    enabled = {rule.package for rule in ENABLED_RULES}
    ledger = "atboffice.modules.spreadsheet"
    assert {f"{ledger}.commands", f"{ledger}.io"} <= enabled


def test_quire_models_io_and_commands_are_enforced() -> None:
    """Epic #695 switched Quire's models, file io and commands on (#704)."""
    enabled = {rule.package for rule in ENABLED_RULES}
    quire = "atboffice.modules.writer"
    assert {f"{quire}.models", f"{quire}.io", f"{quire}.commands"} <= enabled


def test_lectern_models_io_and_commands_are_enforced() -> None:
    """Epic #705 switched Lectern's models, file io and commands on (#713)."""
    enabled = {rule.package for rule in ENABLED_RULES}
    lectern = "atboffice.modules.presentation"
    assert {f"{lectern}.models", f"{lectern}.io", f"{lectern}.commands"} <= enabled


# -- the checker itself ------------------------------------------------------


def test_checker_reports_a_forbidden_import() -> None:
    """A dummy module importing QtWidgets from the Control layer is reported.

    Without this the gate could pass simply because the checker found nothing.
    """
    rule = LayerRule(
        layer="Control",
        package="atboffice.control",
        forbidden=("PySide6.QtWidgets", "atboffice.ui"),
    )
    source = "from PySide6.QtWidgets import QMessageBox\n"
    violations = check_source(source, module="atboffice.control.session", rule=rule)
    assert len(violations) == 1
    assert violations[0].imported == "PySide6.QtWidgets"
    assert violations[0].lineno == 1
    assert "atboffice.control.session" in str(violations[0])


def test_checker_reports_plain_import_statements() -> None:
    """``import atboffice.ui.shell.base_window`` is caught as well as ``from`` imports."""
    rule = LayerRule(layer="Control", package="atboffice.control", forbidden=("atboffice.ui",))
    violations = check_source(
        "import atboffice.ui.shell.base_window\n",
        module="atboffice.control.session",
        rule=rule,
    )
    assert [v.imported for v in violations] == ["atboffice.ui.shell.base_window"]


def test_checker_resolves_relative_imports() -> None:
    """A relative import into a forbidden package is reported by its absolute name."""
    rule = LayerRule(
        layer="Model (spreadsheet)",
        package="atboffice.modules.spreadsheet.models",
        forbidden=("atboffice.modules.spreadsheet.views",),
    )
    violations = check_source(
        "from ..views.grid_viewport import GridViewport\n",
        module="atboffice.modules.spreadsheet.models.workbook_model",
        rule=rule,
    )
    assert [v.imported for v in violations] == ["atboffice.modules.spreadsheet.views.grid_viewport"]


def test_checker_resolves_relative_imports_inside_a_package_init() -> None:
    """In an ``__init__.py`` a single dot means the package itself, not its parent."""
    rule = LayerRule(
        layer="Control",
        package="atboffice.control",
        forbidden=("atboffice.control.session",),
    )
    violations = check_source(
        "from .session import DocumentSession\n",
        module="atboffice.control",
        rule=rule,
        is_package=True,
    )
    assert [v.imported for v in violations] == ["atboffice.control.session"]


def test_checker_accepts_allowed_imports() -> None:
    """Model and QtCore imports stay legal in the Control layer."""
    rule = LayerRule(
        layer="Control",
        package="atboffice.control",
        forbidden=("PySide6.QtWidgets", "atboffice.ui"),
    )
    source = (
        "from PySide6.QtCore import QObject\n"
        "from atboffice.core.undo import UndoService\n"
        "from atboffice.model.formats import FormatRegistry\n"
    )
    assert check_source(source, module="atboffice.control.session", rule=rule) == []


def test_allowed_exception_overrides_a_broader_forbidden_prefix() -> None:
    """A narrower allow-list entry beats the broader forbidden prefix."""
    rule = LayerRule(
        layer="MCP",
        package="atboffice.mcp",
        forbidden=("atboffice.ui",),
        allowed_exceptions=("atboffice.ui.shell.base_window",),
    )
    source = (
        "from atboffice.ui.shell.base_window import BaseOfficeWindow\n"
        "from atboffice.ui.dialogs.options_dialog import OptionsDialog\n"
    )
    violations = check_source(source, module="atboffice.mcp.server", rule=rule)
    assert [v.imported for v in violations] == ["atboffice.ui.dialogs.options_dialog"]


def test_exempt_module_is_skipped() -> None:
    """A module listed in ``exempt_modules`` is not checked."""
    rule = LayerRule(
        layer="Model (writer)",
        package="atboffice.modules.writer.models",
        forbidden=("PySide6.QtGui",),
        exempt_modules=frozenset({"atboffice.modules.writer.models.mailmerge"}),
    )
    source = "from PySide6.QtGui import QTextDocument\n"
    assert check_source(source, module="atboffice.modules.writer.models.mailmerge", rule=rule) == []
    assert check_source(source, module="atboffice.modules.writer.models.document", rule=rule) != []


def test_imported_modules_lists_every_import_once_per_alias() -> None:
    """Both plain and from-imports, including inline ones, are collected."""
    source = (
        "import os\n"
        "from pathlib import Path\n"
        "def f():\n"
        "    from atboffice.ui.shell.base_window import BaseOfficeWindow\n"
        "    return BaseOfficeWindow, Path, os\n"
    )
    found = {name for name, _ in imported_modules(source, module="atboffice.control.session")}
    assert found == {"os", "pathlib", "atboffice.ui.shell.base_window"}


def test_module_name_for_maps_paths_to_dotted_modules() -> None:
    """Package ``__init__`` files map onto the package itself."""
    from tests.architecture.layer_rules import SRC_ROOT

    assert module_name_for(SRC_ROOT / "core" / "undo.py") == "atboffice.core.undo"
    assert module_name_for(SRC_ROOT / "core" / "__init__.py") == "atboffice.core"


def test_package_files_is_empty_for_a_package_that_does_not_exist_yet() -> None:
    """A rule for a package a later task creates does not fail the gate today."""
    rule = LayerRule(
        layer="Future", package="atboffice.not_created_yet", forbidden=("atboffice.ui",)
    )
    assert package_files(rule) == []
    assert check_rule(rule) == []


def test_core_undo_stays_free_of_widget_imports() -> None:
    """``core/undo.py`` is Control-layer code: ``QtGui`` is fine, ``QtWidgets`` is not."""
    from tests.architecture.layer_rules import SRC_ROOT

    rule = LayerRule(
        layer="Control (core/undo)",
        package="atboffice.core",
        forbidden=("PySide6.QtWidgets", "atboffice.ui"),
    )
    path = SRC_ROOT / "core" / "undo.py"
    violations = check_source(
        path.read_text(encoding="utf-8"),
        module="atboffice.core.undo",
        rule=rule,
        filename=str(path),
    )
    assert violations == [], "\n".join(str(v) for v in violations)
