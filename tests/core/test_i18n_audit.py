# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Codebase-wide i18n regression guards.

Covers: unwrapped CJK literals in UI calls, catalog completeness for every string
the UI uses, placeholder parity, Qt standard button localization, ``retranslate_ui``
coverage, and the four original English-leakage screenshots.
"""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path

import pytest
from PySide6.QtWidgets import QDialogButtonBox, QMessageBox

from atboffice.core.i18n import (
    SUPPORTED_LOCALES,
    get_i18n_manager,
    load_locale,
    plain_key,
    safe_tr,
    source_to_english,
)

ROOT = Path(__file__).resolve().parents[2] / "src" / "atboffice"
LOCALE_DIR = ROOT / "resources" / "locale"
CJK_RE = re.compile(r"[\u4e00-\u9fff]")
PH_RE = re.compile(r"\{([0-9]+|[A-Za-z_][A-Za-z0-9_]*)\}")
PRIMARY = ["zh-CN", "zh-Hant", "ja", "ko", "fr", "de", "es", "ru"]

#: Source strings whose "translation" is intentionally the same text.
CJK_SELF_MAPPED = {"日本語 (Japanese)"}


@pytest.fixture(autouse=True)
def _reset_locale(qapp):
    load_locale("zh-CN")
    yield
    load_locale("zh-CN")


def _call_name(node: ast.Call) -> str | None:
    if isinstance(node.func, ast.Name):
        return node.func.id
    if isinstance(node.func, ast.Attribute):
        return node.func.attr
    return None


def test_all_ui_modules_ast_no_unwrapped_literals():
    widget_calls = {
        "setText",
        "setWindowTitle",
        "setTabText",
        "setPlaceholderText",
        "setToolTip",
        "addAction",
        "addItem",
        "addItems",
        "QLabel",
        "QPushButton",
        "QCheckBox",
        "QRadioButton",
        "QGroupBox",
        "information",
        "warning",
        "critical",
        "question",
    }
    hits = []
    for sub in ("ui", "modules"):
        for path in sorted((ROOT / sub).rglob("*.py")):
            tree = ast.parse(path.read_text("utf-8"), filename=str(path))
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and _call_name(node) in widget_calls:
                    for arg in node.args:
                        if (
                            isinstance(arg, ast.Constant)
                            and isinstance(arg.value, str)
                            and CJK_RE.search(arg.value)
                        ):
                            hits.append(f"{path.relative_to(ROOT)}:{node.lineno} {arg.value!r}")
    assert not hits, "Unwrapped CJK UI literals:\n" + "\n".join(hits)


def _collect_static_keys() -> set[str]:
    keys: set[str] = set()
    for path in sorted(ROOT.rglob("*.py")):
        tree = ast.parse(path.read_text("utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            name = _call_name(node)
            if name in ("safe_tr", "tr", "_tr") and node.args:
                a0 = node.args[0]
                if isinstance(a0, ast.Constant) and isinstance(a0.value, str):
                    keys.add(a0.value)
            elif name == "ActionSpec":
                for kw in node.keywords:
                    if (
                        kw.arg in ("label", "tip")
                        and isinstance(kw.value, ast.Constant)
                        and isinstance(kw.value.value, str)
                    ):
                        keys.add(kw.value.value)
    return {k for k in keys if k.strip()}


def _collect_runtime_keys(qtbot) -> set[str]:
    from atboffice.ui.components.toolbar_buttons import OfficeDropDownButton, OfficeSplitButton
    from atboffice.ui.shell.lectern_window import LecternWindow
    from atboffice.ui.shell.ledger_window import LedgerWindow
    from atboffice.ui.shell.quire_window import QuireWindow

    keys: set[str] = set()
    for cls in (QuireWindow, LedgerWindow, LecternWindow):
        win = cls()
        qtbot.addWidget(win)
        for spec in win.action_registry._specs.values():
            keys.update(s for s in (spec.label, spec.tip) if s)
        for btn in win.findChildren(OfficeDropDownButton) + win.findChildren(OfficeSplitButton):
            raw = (getattr(btn, "_raw_text", ""), getattr(btn, "_raw_tip", ""))
            keys.update(s for s in raw if s)
        win.close()
    return {k for k in keys if k.strip()}


def test_all_safe_tr_keys_resolved_in_primary_locales(qtbot):
    keys = _collect_static_keys() | _collect_runtime_keys(qtbot)
    en_catalog = json.loads((LOCALE_DIR / "en.json").read_text("utf-8"))

    english: set[str] = set()
    unmapped = []
    for key in sorted(keys):
        if CJK_RE.search(key):
            en = source_to_english(key)
            if en is None:
                unmapped.append(key)
            elif en not in CJK_SELF_MAPPED:
                english.add(en)
        else:
            english.add(key)
    assert not unmapped, f"CJK keys missing from zh-CN_to_en.json: {unmapped[:20]}"

    missing_en = sorted(
        k for k in english if k not in en_catalog and plain_key(k) not in en_catalog
    )
    assert not missing_en, f"Missing from en.json: {missing_en[:20]}"

    for loc in PRIMARY:
        load_locale(loc)
        catalog = get_i18n_manager()._catalog
        missing = sorted(k for k in english if catalog._lookup(k) is None)
        assert not missing, f"{loc}: {len(missing)} keys missing, e.g. {missing[:15]}"


def test_catalog_placeholder_consistency():
    problems = []
    source = json.loads((LOCALE_DIR / "source" / "zh-CN_to_en.json").read_text("utf-8"))
    for k, v in source.items():
        if set(PH_RE.findall(k)) != set(PH_RE.findall(v)) and k != "{无}":
            problems.append(("zh-CN_to_en", k, v))
    for loc in PRIMARY:
        data = json.loads((LOCALE_DIR / f"{loc}.json").read_text("utf-8"))
        for k, v in data.items():
            if isinstance(v, str) and set(PH_RE.findall(k)) != set(PH_RE.findall(v)):
                if k == "{none}":
                    continue
                problems.append((loc, k, v))
    assert not problems, f"Placeholder mismatches: {problems[:10]}"


EXPECTED_BUTTONS = {
    "zh-CN": {"OK": "确定", "Cancel": "取消", "Apply": "应用"},
    "zh-Hant": {"OK": "確定", "Cancel": "取消", "Apply": "套用"},
}


@pytest.mark.parametrize("locale", SUPPORTED_LOCALES)
def test_qt_standard_buttons_localized_with_and_without_qm(locale, qtbot):
    mgr = get_i18n_manager()
    for disable_qm in (False, True):
        load_locale("en")
        load_locale(locale)
        if disable_qm and mgr._qt_translator is not None:
            from PySide6.QtCore import QCoreApplication

            QCoreApplication.instance().removeTranslator(mgr._qt_translator)
        box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel
            | QDialogButtonBox.StandardButton.Apply
        )
        qtbot.addWidget(box)
        texts = {
            "OK": box.button(QDialogButtonBox.StandardButton.Ok).text(),
            "Cancel": box.button(QDialogButtonBox.StandardButton.Cancel).text(),
            "Apply": box.button(QDialogButtonBox.StandardButton.Apply).text(),
        }
        if locale in EXPECTED_BUTTONS:
            for key, want in EXPECTED_BUTTONS[locale].items():
                assert texts[key].replace("&", "") == want, (locale, disable_qm, texts)
        elif locale != "en":
            for key in ("Cancel", "Apply"):
                assert texts[key].replace("&", "") != key, (locale, disable_qm, texts)

    load_locale("zh-CN")
    load_locale("en")
    load_locale("ja")
    load_locale("zh-CN")
    box = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
    qtbot.addWidget(box)
    assert box.button(QDialogButtonBox.StandardButton.Cancel).text().replace("&", "") == "取消"


def test_all_dialogs_and_windows_implement_retranslate_ui():
    defs: dict[str, tuple[str, list[str], bool]] = {}
    for path in sorted(ROOT.rglob("*.py")):
        if path.name == "__main__.py":
            continue
        tree = ast.parse(path.read_text("utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                bases = [
                    b.id if isinstance(b, ast.Name) else b.attr
                    for b in node.bases
                    if isinstance(b, (ast.Name, ast.Attribute))
                ]
                has = any(
                    isinstance(s, ast.FunctionDef) and s.name == "retranslate_ui" for s in node.body
                )
                defs[node.name] = (str(path.relative_to(ROOT)), bases, has)

    def ancestors(name: str, seen: set[str] | None = None) -> set[str]:
        seen = seen if seen is not None else set()
        for b in defs.get(name, ("", [], False))[1]:
            if b not in seen:
                seen.add(b)
                ancestors(b, seen)
        return seen

    missing = []
    for name, (f, _bases, has) in sorted(defs.items()):
        anc = ancestors(name)
        if not anc & {"QDialog", "QMainWindow"}:
            continue
        if has or any(defs.get(a, ("", [], False))[2] for a in anc):
            continue
        missing.append(f"{name} ({f})")
    assert not missing, f"Missing retranslate_ui(): {missing}"


def test_four_screenshot_regression_scenarios(qtbot):
    # 1. Unsaved-changes confirmation buttons.
    load_locale("zh-CN")
    box = QMessageBox()
    qtbot.addWidget(box)
    box.setStandardButtons(
        QMessageBox.StandardButton.Save
        | QMessageBox.StandardButton.Discard
        | QMessageBox.StandardButton.Cancel
    )
    labels = {b.text().replace("&", "") for b in box.buttons()}
    assert labels.isdisjoint({"Save", "Discard", "Cancel", "Don't Save"}), labels

    # 2. Theme dialog.
    from atboffice.ui.dialogs.theme_dialog import ThemeDialog

    theme = ThemeDialog()
    qtbot.addWidget(theme)
    assert theme.windowTitle() == "外观主题选择器"
    ok = theme.button_box.button(QDialogButtonBox.StandardButton.Ok).text().replace("&", "")
    cancel = theme.button_box.button(QDialogButtonBox.StandardButton.Cancel).text().replace("&", "")
    assert (ok, cancel) == ("确定", "取消")
    load_locale("en")
    theme.retranslate_ui()
    assert theme.windowTitle() == "Themes"

    # 3. Options dialog buttons, with live switching.
    from atboffice.ui.dialogs.options_dialog import OptionsDialog

    load_locale("zh-CN")
    opts = OptionsDialog()
    qtbot.addWidget(opts)
    got = {b.text().replace("&", "") for b in opts.button_box.buttons()}
    assert got == {"确定", "取消", "应用"}, got

    # 4. Ledger borders drop-down.
    from atboffice.ui.components.toolbar_buttons import OfficeDropDownButton, OfficeSplitButton
    from atboffice.ui.shell.ledger_window import LedgerWindow

    load_locale("zh-CN")
    win = LedgerWindow()
    qtbot.addWidget(win)
    wanted = {"下框线", "上框线", "左框线", "右框线", "无框线", "所有框线", "粗匣框线", "双下框线"}
    found = False
    for btn in win.findChildren(OfficeDropDownButton) + win.findChildren(OfficeSplitButton):
        menu = btn.menu()
        if menu is None:
            continue
        texts = {a.text().replace("&", "") for a in menu.actions()}
        if wanted <= texts:
            found = True
            break
    assert found, "Borders drop-down with all 8 Chinese items not found"
    assert safe_tr("Bottom Border") == "下框线"
