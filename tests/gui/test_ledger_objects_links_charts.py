# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Issue 607 (L30, L35-L37): drawing objects, hyperlinks, chart types and grid drops."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt, QUrl
from PySide6.QtGui import QColor, QDropEvent, QImage, QKeyEvent, QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QMessageBox

from atboffice.modules.presentation.chart.io import chart_to_xml
from atboffice.modules.presentation.chart.model import ChartData
from atboffice.modules.presentation.chart.painter import ChartPainter
from atboffice.modules.spreadsheet.tools.chart_builder import chart_kind
from atboffice.modules.spreadsheet.views.object_layer import AnchorType, FloatingObject
from atboffice.ui.shell.ledger_window import LedgerWindow


@pytest.fixture
def win(qapp: QApplication) -> Iterator[LedgerWindow]:
    w = LedgerWindow()
    w.resize(900, 600)
    w.show()
    w.set_modified(False)
    yield w
    w.set_modified(False)
    w.close()
    w.deleteLater()


def _shape(oid: int, rect: tuple[int, int, int, int], **kw) -> FloatingObject:
    return FloatingObject(
        id=oid, name=f"S{oid}", anchor_type=AnchorType.ABSOLUTE, abs_rect=rect, **kw
    )


def _layer_with(win: LedgerWindow, *objs: FloatingObject):
    view = win.spreadsheet_view
    view.model.drawings = list(objs)
    layer = view.object_layer
    layer.set_model(view.model)
    return layer


def test_hit_testing_follows_rotation(win: LedgerWindow) -> None:
    layer = _layer_with(win, _shape(1, (100, 100, 200, 20), rotation=90))
    rect = layer.get_object_rect(layer.objects[0])
    centre = rect.center()
    # The unrotated corner area is empty once the bar stands upright.
    assert layer.hit_test(rect.left() + 5, centre.y())[0] is None
    assert layer.hit_test(centre.x(), centre.y() - 80)[0] is not None


def test_arrow_keys_nudge_and_shift_click_multi_selects(win: LedgerWindow) -> None:
    a, b = _shape(1, (10, 10, 40, 40)), _shape(2, (100, 10, 40, 40))
    layer = _layer_with(win, a, b)
    layer.select_object(a)
    layer.add_to_selection(b)
    assert layer.selected_objects == [a, b]
    layer.keyPressEvent(
        QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Right, Qt.KeyboardModifier.NoModifier)
    )
    assert a.abs_rect[0] == 11 and b.abs_rect[0] == 101
    win.spreadsheet_view.grid.undo()
    assert win.spreadsheet_view.model.drawings[0].abs_rect[0] == 10
    layer.select_object(win.spreadsheet_view.model.drawings[0])
    layer.add_to_selection(win.spreadsheet_view.model.drawings[1])
    layer.delete_selected()
    assert win.spreadsheet_view.model.drawings == []


def test_text_box_formatting(win: LedgerWindow) -> None:
    box = _shape(1, (10, 10, 120, 60), kind="textbox", text="Hi")
    layer = _layer_with(win, box)
    layer.select_object(box)
    reg = win.action_registry
    reg.trigger_action("bold")
    reg.trigger_action("italic")
    reg.trigger_action("alignCenter")
    assert box.text_bold and box.text_italic and box.text_align == "center"
    assert FloatingObject.from_dict(box.to_dict()).text_align == "center"


def test_drag_to_draw_a_shape(win: LedgerWindow) -> None:
    view = win.spreadsheet_view
    layer = view.object_layer
    win.action_registry.trigger_action("insertShape")
    win.insert_shape("oval", draw=True)
    assert layer.pending_insert is not None
    start, end = QPoint(120, 120), QPoint(260, 200)
    layer.begin_insert_drag(start)
    layer.finish_insert_drag(end)
    obj = view.model.drawings[-1]
    assert obj.kind == "oval"
    rect = layer.get_object_rect(obj)
    assert abs(rect.width() - 140) <= 2 and abs(rect.height() - 80) <= 2
    view.grid.undo()
    assert obj not in view.model.drawings


def test_context_cut_equals_ctrl_x(win: LedgerWindow) -> None:
    a = _shape(1, (10, 10, 40, 40))
    layer = _layer_with(win, a)
    layer.select_object(a)
    layer.run_context_command("cut")
    pasted = layer.paste()
    assert pasted is not None and pasted.name == a.name and pasted.abs_rect == a.abs_rect


def test_hyperlink_whole_selection_one_undo_and_theme_style(win: LedgerWindow) -> None:
    grid = win.spreadsheet_view.grid
    m = grid.model
    for r in range(3):
        m.set_cell_value(r, 0, f"v{r}")
    grid.select_at(0, 0)
    grid.extend_selection_to(2, 0)
    steps = len(grid.history)
    grid.apply_hyperlink({"target": "https://example.com"})
    assert len(grid.history) == steps + 1
    assert all(grid.link_at(r, 0) for r in range(3))
    colour = grid.hyperlink_color()
    assert m.get_cell(1, 0).fg_color == colour and m.get_cell(1, 0).underline
    m.get_cell(1, 0).fg_color = "#FF0000"  # the person recoloured it
    grid.select_at(1, 0)
    grid.remove_hyperlink(1, 0)
    assert grid.link_at(1, 0) is None and m.get_cell(1, 0).fg_color == "#FF0000"
    grid.select_at(0, 0)
    grid.remove_hyperlink(0, 0)
    assert m.get_cell(0, 0).fg_color is None and not m.get_cell(0, 0).underline


def test_opening_a_local_file_link_asks_first(
    win: LedgerWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    from atboffice.modules.spreadsheet.views import grid_cell_commands as gcc

    opened: list[str] = []
    asked: list[str] = []
    monkeypatch.setattr(gcc, "open_url", lambda url: opened.append(url) or True)
    monkeypatch.setattr(
        QMessageBox,
        "question",
        staticmethod(lambda *a, **k: asked.append(a[2]) or QMessageBox.StandardButton.No),
    )
    grid = win.spreadsheet_view.grid
    grid.model.links = [
        {"ref": "A1", "target": "https://example.com"},
        {"ref": "A2", "target": "file:///etc/hosts"},
        {"ref": "A3", "target": "ftp-weird:payload"},
    ]
    assert grid.open_hyperlink(0, 0) and opened == ["https://example.com"]
    assert not grid.open_hyperlink(1, 0)
    assert not grid.open_hyperlink(2, 0)
    assert len(asked) == 2 and opened == ["https://example.com"]


@pytest.mark.parametrize(
    ("type_id", "sub", "kind"),
    [
        ("stock", "hlc", "stock"),
        ("surface", "contour", "surface"),
        ("bubble", "bubble", "bubble"),
        ("cone", "cone_col", "col"),
        ("cylinder", "cylinder_col", "col"),
        ("pyramid", "pyramid_col", "col"),
        ("combo", "col_line_secondary", "combo"),
    ],
)
def test_new_chart_types_render_and_save(type_id: str, sub: str, kind: str) -> None:
    from atboffice.modules.spreadsheet.dialogs.chart_wizard import CHART_TYPES

    assert any(t["id"] == type_id for t in CHART_TYPES)
    assert chart_kind(type_id, sub) == kind
    data = ChartData.create_sample()
    data.kind = kind
    if type_id in ("cone", "cylinder", "pyramid"):
        data.bar_shape = type_id
    if kind == "combo":
        data.series[-1].secondary = True
    img = QImage(320, 240, QImage.Format.Format_ARGB32)
    img.fill(QColor("white"))
    p = QPainter(img)
    ChartPainter.paint_chart(p, data, img.rect().toRectF())
    p.end()
    xml = chart_to_xml(data.to_dict())
    expected = {
        "stock": "<c:stockChart>",
        "surface": "<c:surfaceChart>",
        "bubble": "<c:bubbleChart>",
        "combo": "<c:lineChart>",
    }.get(kind, f'<c:shape val="{type_id}"/>')
    assert expected in xml
    assert ChartData.from_dict(data.to_dict()).kind == kind


def test_scatter_smooth_and_lines_are_saved_distinctly() -> None:
    data = ChartData.create_sample()
    data.kind = "scatter"
    data.series[0].smooth = True
    data.series[0].line = {"type": "solid"}
    data.series[1].line = None
    xml = chart_to_xml(data.to_dict())
    assert '<c:smooth val="1"/>' in xml
    assert "<a:ln><a:noFill/></a:ln>" in xml


def test_grid_accepts_dropped_text_files_and_images(win: LedgerWindow, tmp_path: Path) -> None:
    grid = win.spreadsheet_view.grid
    assert grid.acceptDrops() or grid.viewport().acceptDrops()

    def drop(mime: QMimeData) -> None:
        ev = QDropEvent(
            QPointF(80, 60),
            Qt.DropAction.CopyAction,
            mime,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        grid.handle_drop(ev)

    mime = QMimeData()
    mime.setText("a\tb\n1\t2")
    drop(mime)
    r, c = grid.selection.active_cell
    assert grid.model.get_cell_value(r, c) == "a" and grid.model.get_cell_value(r + 1, c + 1) == 2

    # Dragged files are left to the window, which opens or inserts them.
    files = QMimeData()
    files.setUrls([QUrl.fromLocalFile(str(tmp_path / "d.csv"))])
    ev = QDropEvent(
        QPointF(80, 60),
        Qt.DropAction.CopyAction,
        files,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    assert not grid.handle_drop(ev)

    pix = QPixmap(10, 10)
    pix.fill(QColor("blue"))
    mime = QMimeData()
    mime.setImageData(pix.toImage())
    before = len(grid.model.drawings)
    drop(mime)
    assert len(grid.model.drawings) == before + 1


@pytest.mark.parametrize(
    ("kind", "shape"), [("combo", "box"), ("col", "cone"), ("stock", "box"), ("surface", "box")]
)
def test_new_chart_kinds_round_trip_through_chart_xml(kind: str, shape: str) -> None:
    from atboffice.modules.presentation.chart.io import parse_chart_xml

    data = ChartData.create_sample()
    data.kind, data.bar_shape = kind, shape
    if kind == "combo":
        data.series[-1].secondary = True
    back = parse_chart_xml(chart_to_xml(data))
    assert (back.kind, back.bar_shape) == (kind, shape)
    assert [s.secondary for s in back.series] == [s.secondary for s in data.series]


def test_dragging_a_secondary_selected_object_leads_the_drag(win: LedgerWindow) -> None:
    from PySide6.QtGui import QMouseEvent

    a, b = _shape(1, (10, 10, 40, 40)), _shape(2, (200, 10, 40, 40))
    layer = _layer_with(win, a, b)
    layer.select_object(a)
    layer.add_to_selection(b)
    centre = layer.get_object_rect(b).center()
    press = QMouseEvent(
        QMouseEvent.Type.MouseButtonPress,
        QPointF(centre),
        QPointF(centre),
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    layer.mousePressEvent(press)
    assert layer.selected_object is b and layer.selected_objects == [b, a]
