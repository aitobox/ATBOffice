# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#625: Reset Picture, diagram targets, picture aspect lock, Insert Table, toolbar context."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPointF, Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QDialog

from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.tools.pictures import picture_shape_from_bytes
from atboffice.modules.presentation.views.shape_item import HandleType
from atboffice.ui.components.toolbar_buttons import OfficeDropDownButton
from atboffice.ui.shell.lectern_window import LecternWindow


def _png(w: int, h: int) -> bytes:
    img = QImage(w, h, QImage.Format.Format_ARGB32)
    img.fill(QColor("#3366cc"))
    data = QByteArray()
    buf = QBuffer(data)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    return bytes(data.data())


def _diagram(sid: str = "sa1") -> Shape:
    return Shape(
        id=sid,
        type="shape",
        name="Diagram",
        x=100.0,
        y=100.0,
        w=400.0,
        h=240.0,
        sa={
            "layout": "orgChart",
            "items": [
                {"id": "n1", "text": "Root", "level": 0},
                {"id": "n2", "text": "Child", "level": 1, "parent_id": "n1"},
            ],
        },
    )


@pytest.fixture
def win(qapp):
    window = LecternWindow()
    window.resize(1200, 800)
    window.set_ui_style("classic")
    window.show()
    ws = window.presentation_view.workspace
    ws.current_slide.shapes.clear()
    ws.scene.load_slide(ws.current_slide)
    window.history.reset()
    window.set_modified(False)
    yield window
    window.set_modified(False)
    window.close()


def _ws(win):
    return win.presentation_view.workspace


def _select(win, *ids: str) -> None:
    scene = _ws(win).scene
    scene.clearSelection()
    for sid in ids:
        scene.get_shape_item(sid).setSelected(True)


def _add_picture(win, px_w: int = 400, px_h: int = 200) -> Shape:
    ws = _ws(win)
    pres = win.presentation_view.presentation
    pic = picture_shape_from_bytes(pres, ws.current_slide, _png(px_w, px_h))
    pic.x, pic.y, pic.w, pic.h = 50.0, 40.0, 100.0, 100.0
    ws.current_slide.shapes.append(pic)
    ws.scene.load_slide(ws.current_slide)
    return pic


# --------------------------------------------------------------------- P15


def test_reset_picture_leaves_other_selected_shapes_alone(win) -> None:
    pic = _add_picture(win)
    rect = Shape(id="r1", type="shape", geom="rect", x=300, y=300, w=80, h=60, rot=30.0)
    rect.flip_h = True
    _ws(win).current_slide.shapes.append(rect)
    _ws(win).scene.load_slide(_ws(win).current_slide)
    _select(win, pic.id, "r1")

    win.reset_picture()

    assert rect.rot == 30.0
    assert rect.flip_h is True
    assert (rect.w, rect.h) == (80, 60)


def test_reset_picture_restores_natural_size_not_slide_fit(win) -> None:
    # 1600x800 px is 1200x600 pt at 100 %: larger than the 960x540 slide.
    pic = _add_picture(win, 1600, 800)
    pic.rot = 45.0
    pic.crop = {"l": 0.1, "t": 0.0, "r": 0.0, "b": 0.0}
    _ws(win).scene.load_slide(_ws(win).current_slide)
    _select(win, pic.id)

    win.reset_picture()

    assert (pic.w, pic.h) == pytest.approx((1200.0, 600.0))
    assert (pic.x, pic.y) == pytest.approx((50.0, 40.0))
    assert pic.rot == 0.0 and pic.crop is None


def test_reset_picture_is_one_undo_step(win) -> None:
    pic = _add_picture(win)
    win.history.reset()
    _select(win, pic.id)
    win.reset_picture()
    win.history.flush()
    assert (pic.w, pic.h) == pytest.approx((300.0, 150.0))
    win.undo()
    shape = next(s for s in _ws(win).current_slide.shapes if s.id == pic.id)
    assert (shape.w, shape.h) == pytest.approx((100.0, 100.0))


def test_diagram_commands_need_a_selected_diagram(win) -> None:
    diag = _diagram()
    rect = Shape(id="r1", type="shape", geom="rect", x=600, y=400, w=80, h=60)
    _ws(win).current_slide.shapes.extend([diag, rect])
    _ws(win).scene.load_slide(_ws(win).current_slide)
    before = [dict(it) for it in diag.sa["items"]]

    _ws(win).scene.clearSelection()
    assert win._get_active_diagram_shape() is None
    win._on_diagram_add_shape("after")
    assert diag.sa["items"] == before

    _select(win, "r1")
    assert win._get_active_diagram_shape() is None

    _select(win, "sa1")
    assert win._get_active_diagram_shape() is diag
    win._on_diagram_add_shape("after")
    assert len(diag.sa["items"]) == 3


# --------------------------------------------------------------------- P16


def _corner_drag(item, dx: float, dy: float, mods=Qt.KeyboardModifier.NoModifier) -> None:
    m = item.model
    start = QPointF(m.x + m.w, m.y + m.h)
    item.begin_handle_drag(type("H", (), {"handle_type": HandleType.SE})(), start)
    item._do_resize(HandleType.SE, QPointF(start.x() + dx, start.y() + dy), mods)


def test_picture_corner_resize_keeps_aspect_by_default(win) -> None:
    pic = _add_picture(win)
    pic.w, pic.h = 200.0, 100.0
    _ws(win).scene.load_slide(_ws(win).current_slide)
    item = _ws(win).scene.get_shape_item(pic.id)

    _corner_drag(item, 100.0, 0.0)

    assert pic.w / pic.h == pytest.approx(2.0)
    assert pic.w > 200.0


def test_picture_aspect_lock_can_be_switched_off(win) -> None:
    pic = _add_picture(win)
    pic.w, pic.h = 200.0, 100.0
    pic.lock_aspect = False
    _ws(win).scene.load_slide(_ws(win).current_slide)
    item = _ws(win).scene.get_shape_item(pic.id)

    _corner_drag(item, 100.0, 0.0)

    assert (pic.w, pic.h) == pytest.approx((300.0, 100.0))


def test_plain_shape_corner_resize_stays_free(win) -> None:
    rect = Shape(id="r1", type="shape", geom="rect", x=100, y=100, w=200, h=100)
    _ws(win).current_slide.shapes.append(rect)
    _ws(win).scene.load_slide(_ws(win).current_slide)
    item = _ws(win).scene.get_shape_item("r1")

    _corner_drag(item, 100.0, 0.0)

    assert (rect.w, rect.h) == pytest.approx((300.0, 100.0))


def test_format_dialog_shows_picture_aspect_locked(win) -> None:
    from atboffice.modules.presentation.dialogs.format_shape import FormatShapeDialog

    pic = _add_picture(win)
    dlg = FormatShapeDialog([pic], parent=win)
    assert dlg.size_tab.lock_aspect_chk.isChecked()
    dlg.deleteLater()


def test_insert_table_asks_for_rows_and_columns(win, monkeypatch) -> None:
    from atboffice.modules.presentation.dialogs import insert_table_dialog

    seen = {}

    def _exec(self) -> int:
        seen["dialog"] = self
        seen["defaults"] = (self.spin_cols.value(), self.spin_rows.value())
        self.spin_cols.setValue(4)
        self.spin_rows.setValue(3)
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(insert_table_dialog.LecternInsertTableDialog, "exec", _exec)

    win.action_registry.trigger_action("insertTable")

    assert seen["defaults"] == (5, 2)
    shapes = _ws(win).current_slide.shapes
    assert len(shapes) == 1
    assert len(shapes[0].tbl["rows"]) == 3
    assert len(shapes[0].tbl["cols"]) == 4


def test_insert_table_cancel_inserts_nothing(win, monkeypatch) -> None:
    from atboffice.modules.presentation.dialogs import insert_table_dialog

    monkeypatch.setattr(
        insert_table_dialog.LecternInsertTableDialog,
        "exec",
        lambda self: QDialog.DialogCode.Rejected,
    )
    win.action_registry.trigger_action("tbl_insert_table")
    assert _ws(win).current_slide.shapes == []


def test_insert_table_dialog_translates(win) -> None:
    from atboffice.modules.presentation.dialogs.insert_table_dialog import (
        LecternInsertTableDialog,
    )

    dlg = LecternInsertTableDialog(parent=win)
    dlg.retranslate_ui()
    assert dlg.windowTitle()
    assert dlg.label_cols.text() and dlg.label_rows.text()
    assert dlg.dimensions() == (5, 2)
    dlg.deleteLater()


def _context_drops(win, toolbar: str) -> list[OfficeDropDownButton]:
    tb = win.toolbars[toolbar]
    return [b for b in tb.findChildren(OfficeDropDownButton) if b.property("lectern_context")]


@pytest.mark.parametrize(
    ("toolbar", "action"),
    [
        ("diagram", "diagramPromote"),
        ("tables", "tableMergeCells"),
        ("picture", "picReset"),
        ("wordart", "wordartEdit"),
    ],
)
def test_contextual_toolbar_disabled_without_matching_selection(win, toolbar, action) -> None:
    win.toolbars[toolbar].show()
    rect = Shape(id="r1", type="shape", geom="rect", x=100, y=100, w=80, h=60)
    _ws(win).current_slide.shapes.append(rect)
    _ws(win).scene.load_slide(_ws(win).current_slide)

    for sel in ((), ("r1",)):
        _select(win, *sel)
        win._sync_toolbar_states()
        assert not win.action_registry.get_action(action).isEnabled()
        drops = _context_drops(win, toolbar)
        assert drops
        assert not any(b.isEnabled() for b in drops)


def test_contextual_toolbar_enabled_for_matching_selection(win) -> None:
    pic = _add_picture(win)
    diag = _diagram()
    _ws(win).current_slide.shapes.append(diag)
    _ws(win).scene.load_slide(_ws(win).current_slide)
    for name in ("picture", "diagram"):
        win.toolbars[name].show()

    _select(win, pic.id)
    win._sync_toolbar_states()
    assert win.action_registry.get_action("picReset").isEnabled()
    assert all(b.isEnabled() for b in _context_drops(win, "picture"))
    assert not any(b.isEnabled() for b in _context_drops(win, "diagram"))

    _select(win, "sa1")
    win._sync_toolbar_states()
    assert win.action_registry.get_action("diagramPromote").isEnabled()
    assert all(b.isEnabled() for b in _context_drops(win, "diagram"))
    assert not win.action_registry.get_action("picReset").isEnabled()


def test_insert_table_stays_enabled_on_tables_toolbar(win) -> None:
    win.toolbars["tables"].show()
    _ws(win).scene.clearSelection()
    win._sync_toolbar_states()
    act = win.action_registry.get_action("tbl_insert_table")
    assert act is not None and act.isEnabled()
