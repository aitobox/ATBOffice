# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#626: view checks, ruler, font shortcuts, duplicate handlers/labels, wording, status bar."""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest
from PySide6.QtGui import QKeySequence

from atboffice.core.i18n import load_locale, safe_tr
from atboffice.modules.presentation.models.shape import Shape
from atboffice.ui.shell import lectern_commands, lectern_window
from atboffice.ui.shell.lectern_toolbars import _LECTERN_KNOWN_ITEM_AIDS, _LECTERN_LABEL_TO_AID
from atboffice.ui.shell.lectern_window import LecternWindow
from atboffice.ui.shell.mac_menu import MacMenuBar


@pytest.fixture
def win(qapp):
    load_locale("zh-CN")
    window = LecternWindow()
    window.resize(1200, 800)
    window.show()
    window.set_modified(False)
    yield window
    window.set_modified(False)
    window.close()


def _act(win, aid: str):
    act = win.action_registry.get_action(aid)
    assert act is not None, aid
    return act


def test_view_normal_check_follows_the_view(win) -> None:
    assert _act(win, "view_normal").isChecked()
    win.set_view_mode("sorter")
    assert not _act(win, "view_normal").isChecked()
    assert _act(win, "viewSorter").isChecked()
    win.set_view_mode("normal")
    assert _act(win, "view_normal").isChecked()
    assert not _act(win, "viewSorter").isChecked()


def test_ruler_check_matches_the_canvas(win) -> None:
    canvas = win.presentation_view.workspace.canvas_view
    act = _act(win, "view_ruler")
    assert act.isChecked() == canvas.show_rulers is False
    win.action_registry.trigger_action("view_ruler")
    assert canvas.show_rulers is True
    assert act.isChecked()
    win.action_registry.trigger_action("view_ruler")
    assert canvas.show_rulers is False
    assert not act.isChecked()


def test_grow_and_shrink_font_shortcuts(win) -> None:
    assert _act(win, "growFont").shortcut() == QKeySequence("Ctrl+Shift+>")
    assert _act(win, "shrinkFont").shortcut() == QKeySequence("Ctrl+Shift+<")


def test_grow_font_changes_selected_text(win) -> None:
    from atboffice.modules.presentation.models.text import Paragraph, TextBody, TextRun

    ws = win.presentation_view.workspace
    shape = Shape(id="t1", type="text", x=100, y=100, w=200, h=60)
    shape.text = TextBody(paragraphs=[Paragraph(runs=[TextRun(text="Hi", size=18.0)])])
    ws.current_slide.shapes[:] = [shape]
    ws.scene.load_slide(ws.current_slide)
    ws.scene.get_shape_item("t1").setSelected(True)
    _act(win, "growFont").trigger()
    assert shape.text.paragraphs[0].runs[0].size == 20.0


def _window_handler_ids() -> list[str]:
    src = Path(lectern_window.__file__).read_text(encoding="utf-8")
    return re.findall(r'set_handler\(\s*"([^"]+)"', src)


def _commands_handler_ids() -> set[str]:
    tree = ast.parse(Path(lectern_commands.__file__).read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "bind":
            for sub in ast.walk(node):
                if isinstance(sub, ast.Dict) and len(sub.keys) > 10:
                    return {k.value for k in sub.keys if isinstance(k, ast.Constant)}
    raise AssertionError("LecternCommands.bind handler table not found")


def test_no_duplicate_window_handlers() -> None:
    ids = _window_handler_ids()
    dupes = sorted({aid for aid in ids if ids.count(aid) > 1})
    assert dupes == []
    # A window handler that LecternCommands.bind replaces later is dead code.
    assert sorted(set(ids) & _commands_handler_ids()) == []


def test_label_lookup_has_no_ambiguous_labels() -> None:
    by_label: dict[str, set[str]] = {}
    for aid, label, _enabled, _checkable in _LECTERN_KNOWN_ITEM_AIDS.values():
        by_label.setdefault(label, set()).add(aid)
    ambiguous = {label for label, aids in by_label.items() if len(aids) > 1}
    assert not ambiguous & set(_LECTERN_LABEL_TO_AID)


def test_picture_color_menu_runs_picture_commands(win) -> None:
    tb = win.toolbars["picture"]
    from atboffice.ui.components.toolbar_buttons import OfficeDropDownButton

    menus = [b.menu() for b in tb.findChildren(OfficeDropDownButton)]
    color = next(m for m in menus if m and m.property("drop_label") == "颜色(&C)")
    actions = list(color.actions())
    for aid in ("pic_color_auto", "pic_color_gray", "pic_color_bw", "pic_color_washout"):
        assert _act(win, aid) in actions
    assert _act(win, "view_grayscale") not in actions


@pytest.mark.parametrize("app_type", ["quire", "ledger", "lectern"])
def test_menu_label_table_has_one_entry_per_action(qapp, app_type) -> None:
    bar = MacMenuBar(None, app_type=app_type)
    seen: dict[int, str] = {}
    dupes = []
    for key in bar._label_table():
        act = bar.action_map.get(key)
        if act is None:
            continue
        if id(act) in seen:
            dupes.append((seen[id(act)], key))
        seen[id(act)] = key
    assert dupes == []
    bar.deleteLater()


_SPREADSHEET_WORDS = ("单元格", "工作表", "工作簿", "电子表格", "选定数据", "图表向导")


def test_lectern_tooltips_use_presentation_wording(win) -> None:
    bar = win.menu_bar
    shown = {
        key: tip
        for key, (_text, tip) in bar._label_table().items()
        if key in bar.action_map and bar.action_map[key].isVisible()
    }
    offenders = {k: t for k, t in shown.items() if any(w in t for w in _SPREADSHEET_WORDS)}
    assert offenders == {}


def test_status_bar_shows_the_current_design(win) -> None:
    pres = win.presentation_view.presentation
    ws = win.presentation_view.workspace
    design = pres.get_design_for_slide(ws.current_slide)
    assert win.lbl_status_design.text() == safe_tr(design.name)

    win._on_apply_design_template("night", apply_to_all=True)
    assert pres.get_design_for_slide(ws.current_slide).name == "Night Sky"
    assert win.lbl_status_design.text() == safe_tr("Night Sky")


def test_status_messages_use_display_names(win, monkeypatch) -> None:
    seen: list[str] = []
    monkeypatch.setattr(win, "show_status_message", lambda msg, *a, **k: seen.append(msg))

    win.set_view_color_mode("grayscale")
    win._on_apply_slide_layout("twoContent")
    win._on_apply_design_template("azure", apply_to_all=True)

    ws = win.presentation_view.workspace
    pic = Shape(id="p1", type="image", x=10, y=10, w=50, h=50)
    ws.current_slide.shapes.append(pic)
    ws.scene.load_slide(ws.current_slide)
    ws.scene.clearSelection()
    ws.scene.get_shape_item("p1").setSelected(True)
    win.set_picture_color_mode("washout")

    raw = ("grayscale", "twoContent", "azure", "washout")
    for msg in seen:
        assert not any(re.search(rf"\b{code}\b", msg) for code in raw), msg
    assert any("灰度" in m for m in seen)
    assert any("冲蚀" in m for m in seen)
