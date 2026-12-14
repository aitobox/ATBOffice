# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#620: right-click selection, target-aware context menu, align/distribute, grouping."""

from __future__ import annotations

import re

import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from atboffice.modules.presentation.models.shape import PlaceholderInfo, Shape
from atboffice.ui.shell.lectern_window import LecternWindow


@pytest.fixture
def win(qapp):
    window = LecternWindow()
    window.resize(1200, 800)
    window.show()
    ws = window.presentation_view.workspace
    slide = ws.current_slide
    slide.shapes[:] = [
        Shape(id="a", type="shape", geom="rect", x=100, y=100, w=80, h=60),
        Shape(id="b", type="shape", geom="ellipse", x=300, y=150, w=80, h=60),
        Shape(id="c", type="shape", geom="rect", x=500, y=220, w=80, h=60),
    ]
    ws.scene.load_slide(slide)
    window.history.reset()
    window.set_modified(False)
    yield window
    window.set_modified(False)
    window.close()


def _scene(win):
    return win.presentation_view.workspace.scene


def _view(win):
    return win.presentation_view.workspace.canvas_view


def _select(win, *ids: str) -> None:
    scene = _scene(win)
    scene.clearSelection()
    for sid in ids:
        scene.get_shape_item(sid).setSelected(True)


def _add_connector(win) -> Shape:
    scene = _scene(win)
    a = scene.get_shape_item("a")
    b = scene.get_shape_item("b")
    s_pt = a.get_connection_sites_scene()[3]
    e_pt = b.get_connection_sites_scene()[1]
    conn = Shape(
        id="k",
        type="line",
        geom="straightConnector1",
        x=min(s_pt[0], e_pt[0]),
        y=min(s_pt[1], e_pt[1]),
        w=abs(e_pt[0] - s_pt[0]) or 1.0,
        h=abs(e_pt[1] - s_pt[1]) or 1.0,
        cxn_start={"id": "a", "idx": 3},
        cxn_end={"id": "b", "idx": 1},
        adj={"p1": list(s_pt), "p2": list(e_pt)},
    )
    slide = win.presentation_view.workspace.current_slide
    slide.shapes.append(conn)
    scene.load_slide(slide)
    return conn


def _endpoint_on_site(win, conn: Shape, key: str, shape_id: str, idx: int) -> bool:
    site = _scene(win).get_shape_item(shape_id).get_connection_sites_scene()[idx]
    pt = conn.adj[key]
    return abs(pt[0] - site[0]) < 0.6 and abs(pt[1] - site[1]) < 0.6


# -- P8: right-click selection and the context menu ---------------------------------


def _label(text: str) -> str:
    return re.sub(r"\(&\w\)", "", text).replace("&", "")


def _menu_texts(menu) -> dict[str, bool]:
    found: dict[str, bool] = {}

    def walk(m):
        for act in m.actions():
            if act.menu() is not None:
                found[_label(act.text())] = act.isEnabled()
                walk(act.menu())
            elif not act.isSeparator():
                found[_label(act.text())] = act.isEnabled()

    walk(menu)
    return found


def test_right_click_selects_the_shape_under_the_pointer(win):
    _select(win, "a")
    menu = _view(win).build_context_menu(QPointF(340, 180))
    assert [it.model.id for it in _scene(win).selected_shape_items()] == ["b"]
    menu.deleteLater()


def test_right_click_on_a_selected_shape_keeps_the_selection(win):
    _select(win, "a", "b")
    menu = _view(win).build_context_menu(QPointF(340, 180))
    assert {it.model.id for it in _scene(win).selected_shape_items()} == {"a", "b"}
    menu.deleteLater()


def test_shape_menu_has_clipboard_and_format_items_and_disables_ungroup(win):
    menu = _view(win).build_context_menu(QPointF(140, 130))
    items = _menu_texts(menu)
    for label in ("剪切", "复制", "粘贴", "编辑文本", "设置自选图形格式…", "超链接..."):
        assert label in items, (label, items)
    assert items["取消组合"] is False
    assert items["组合"] is False  # one shape cannot be grouped
    assert items["横向分布"] is False
    menu.deleteLater()


def test_background_menu_offers_slide_commands_and_clears_selection(win):
    _select(win, "a")
    menu = _view(win).build_context_menu(QPointF(900, 500))
    items = _menu_texts(menu)
    assert not _scene(win).selected_shape_items()
    for label in ("粘贴", "幻灯片版式...", "幻灯片设计...", "背景..."):
        assert label in items, (label, items)
    assert "剪切" not in items
    assert "组合" not in items
    menu.deleteLater()


def test_group_menu_item_enabled_for_two_shapes_and_ungroup_for_a_group(win):
    _select(win, "a", "b")
    menu = _view(win).build_context_menu(QPointF(140, 130))
    items = _menu_texts(menu)
    assert items["组合"] is True
    assert items["取消组合"] is False
    menu.deleteLater()
    _scene(win).group_selected()
    menu = _view(win).build_context_menu(QPointF(140, 130))
    assert _menu_texts(menu)["取消组合"] is True
    menu.deleteLater()


# -- P9: align, distribute and nudge ---------------------------------------------------


def test_align_updates_attached_connector(win):
    conn = _add_connector(win)
    _select(win, "a", "b")
    _scene(win).align_shapes("T")
    assert _endpoint_on_site(win, conn, "p1", "a", 3)
    assert _endpoint_on_site(win, conn, "p2", "b", 1)


def test_distribute_updates_attached_connector(win):
    conn = _add_connector(win)
    slide = win.presentation_view.workspace.current_slide
    slide.shapes[1].x = 200  # b off centre so distributing moves it
    _scene(win).load_slide(slide)
    _select(win, "a", "b", "c")
    _scene(win).distribute_shapes("h")
    assert _endpoint_on_site(win, conn, "p2", "b", 1)


def test_nudge_updates_attached_connector(win):
    conn = _add_connector(win)
    _select(win, "b")
    view = _view(win)
    view.setFocus()
    QTest.keyClick(view, Qt.Key.Key_Down)
    QTest.keyClick(view, Qt.Key.Key_Right)
    assert _endpoint_on_site(win, conn, "p2", "b", 1)


def test_distribute_needs_three_shapes(win):
    slide = win.presentation_view.workspace.current_slide
    _select(win, "a", "b")
    before = [(s.x, s.y) for s in slide.shapes]
    _scene(win).distribute_shapes("h")
    assert [(s.x, s.y) for s in slide.shapes] == before


def test_distribute_spaces_three_shapes_evenly(win):
    slide = win.presentation_view.workspace.current_slide
    slide.shapes[1].x = 200
    _scene(win).load_slide(slide)
    _select(win, "a", "b", "c")
    _scene(win).distribute_shapes("h")
    a, b, c = slide.shapes
    assert b.x - (a.x + a.w) == pytest.approx(c.x - (b.x + b.w), abs=0.05)


def test_align_uses_the_rotated_outline(win):
    slide = win.presentation_view.workspace.current_slide
    a, b = slide.shapes[0], slide.shapes[1]
    b.rot = 90.0  # 80 x 60 turned upright: its visible left edge is at x + 10
    _scene(win).load_slide(slide)
    _select(win, "a", "b")
    _scene(win).align_shapes("L")
    assert b.x + 10 == pytest.approx(a.x, abs=0.05)


# -- P10: group and Select All -------------------------------------------------------


def test_group_keeps_z_order(win):
    slide = win.presentation_view.workspace.current_slide
    _select(win, "a", "b")
    grp = _scene(win).group_selected()
    assert grp is not None
    assert [s.id for s in slide.shapes] == [grp.model.id, "c"]
    assert [k.id for k in grp.model.kids] == ["a", "b"]


def test_group_bounds_are_the_unrotated_member_rects(win):
    slide = win.presentation_view.workspace.current_slide
    slide.shapes[1].rot = 30.0
    _scene(win).load_slide(slide)
    _select(win, "a", "b")
    grp = _scene(win).group_selected().model
    assert (grp.x, grp.y, grp.w, grp.h) == (100, 100, 280, 110)


def test_placeholders_are_not_grouped(win):
    slide = win.presentation_view.workspace.current_slide
    slide.shapes[0].placeholder = PlaceholderInfo(type="body", idx=1)
    _scene(win).load_slide(slide)
    _select(win, "a", "b")
    assert _scene(win).group_selected() is None
    _select(win, "a", "b", "c")
    grp = _scene(win).group_selected()
    assert grp is not None
    assert [k.id for k in grp.model.kids] == ["b", "c"]
    assert "a" in [s.id for s in slide.shapes]


def test_select_all_selects_top_level_shapes_only(win):
    _select(win, "a", "b")
    _scene(win).group_selected()
    win.select_all()
    QApplication.processEvents()
    scene = _scene(win)
    selected = scene.selectedItems()
    assert selected
    assert all(it.parentItem() is None for it in selected)
    assert {it.model.id for it in scene.selected_shape_items()} == {
        s.id for s in win.presentation_view.workspace.current_slide.shapes
    }
    assert len(selected) == len(scene.selected_shape_items())
