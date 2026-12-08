# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Reachable Quire dialogs, watermark, drop cap, page borders and dialog fixes (#520)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from PySide6.QtWidgets import QDialog, QInputDialog

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.models.document import Document, Paragraph, TextItem, plain_text
from atboffice.modules.writer.models.drawing import ShapeItem
from atboffice.modules.writer.models.properties import BorderProperties, TabStop
from atboffice.modules.writer.views import doc_actions
from atboffice.modules.writer.views.caret_controller import DocPos, Selection
from atboffice.ui.shell.quire_window import QuireWindow

LOREM = "Lorem ipsum dolor sit amet consectetur adipiscing elit sed do eiusmod tempor. " * 3


@pytest.fixture
def quire(qtbot):
    win = QuireWindow()
    qtbot.addWidget(win)
    win.resize(1100, 800)
    win.show()
    yield win
    win.set_modified(False)
    win.close()


def _load(quire: QuireWindow, texts: list[str]) -> Any:
    doc = Document()
    doc.main.blocks = [Paragraph(runs=[TextItem(t)]) for t in texts]
    canvas = quire.writer_view.canvas_view
    canvas.set_document(doc)
    canvas.controller.set_pos(DocPos(doc.main.blocks[0].id, 0))
    return canvas


def _round_trip(doc: Document, tmp_path: Path) -> Document:
    out = tmp_path / "rt.docx"
    write_docx(doc, str(out))
    return read_docx(str(out))


def test_every_working_quire_dialog_has_a_menu_entry(quire) -> None:
    menus = quire.menu_bar.menu_map
    in_menus = {a for m in menus.values() for a in m.actions()}
    reg = quire.action_registry
    for _menu, aid, _label, _tip in QuireWindow._QUIRE_MENU_ENTRIES:
        action = reg.get_action(aid)
        assert action is not None and action in in_menus, aid
        assert action.text(), aid
        spec = reg.get_spec(aid)
        assert spec is not None and spec.handler is not None, aid


def test_bullets_and_numbering_dialog_applies_and_round_trips(quire, tmp_path, monkeypatch) -> None:
    from atboffice.modules.writer.dialogs.bullets_numbering import BulletsNumberingDialog

    canvas = _load(quire, ["one", "two"])
    ctl = canvas.controller
    paras = canvas.doc.main.blocks
    ctl.selection = Selection(DocPos(paras[0].id, 0), DocPos(paras[1].id, 3))
    ctl.pos = ctl.selection.focus
    monkeypatch.setattr(BulletsNumberingDialog, "exec", lambda self: QDialog.DialogCode.Accepted)
    monkeypatch.setattr(
        BulletsNumberingDialog,
        "get_result",
        lambda self: {"kind": "number", "choice_idx": 3, "restart": False},
    )
    quire.action_registry.trigger_action("bulletsNumbering")
    nid = paras[0].p_pr.num.id
    assert paras[1].p_pr.num.id == nid
    from atboffice.modules.writer.layout.portions import num_def

    assert num_def(canvas.doc, nid)["abs"]["levels"][0]["fmt"] == "upperRoman"
    back = _round_trip(canvas.doc, tmp_path)
    assert back.main.blocks[0].p_pr.num is not None


def test_drop_cap_splits_the_letter_into_a_framed_paragraph(quire, tmp_path) -> None:
    canvas = _load(quire, [LOREM * 3])
    quire._apply_dialog(
        lambda: doc_actions.apply_drop_cap(canvas, {"position": "dropped", "lines": 3})
    )
    cap, body = canvas.doc.main.blocks[:2]
    assert plain_text(cap) == "L" and cap.p_pr.frame_pr["dropCap"] == "drop"
    assert plain_text(body).startswith("orem")
    page = canvas.pagination.pages[0]
    frag = next(f for f in page.regions[0].columns[0].fragments if f.paragraph is body)
    assert [ln.indent_left > 0 for ln in frag.lines[:3]] == [True, True, True]
    assert frag.lines[3].indent_left == 0
    back = _round_trip(canvas.doc, tmp_path)
    assert (back.main.blocks[0].p_pr.frame_pr or {}).get("dropCap") == "drop"
    quire._apply_dialog(lambda: doc_actions.apply_drop_cap(canvas, {"position": "none"}))
    assert plain_text(canvas.doc.main.blocks[0]) == LOREM * 3


def test_text_watermark_is_a_behind_text_shape_in_the_header(quire, tmp_path) -> None:
    canvas = _load(quire, ["Body"])
    quire._apply_dialog(
        lambda: doc_actions.apply_watermark(
            canvas, {"type": "text", "text": "DRAFT", "size": "", "layout": "diagonal"}
        )
    )
    page = canvas.pagination.pages[0]
    boxes = page.header.float_boxes
    assert len(boxes) == 1 and boxes[0].behind
    assert abs(boxes[0].x + boxes[0].w / 2 - page.width / 2) < 1.0
    canvas.grab()
    back = _round_trip(canvas.doc, tmp_path)
    shapes = [
        r
        for st in back.hf.values()
        for p in st.blocks
        if isinstance(p, Paragraph)
        for r in p.runs
        if isinstance(r, ShapeItem)
    ]
    assert shapes and "DRAFT" in "".join(plain_text(b) for b in shapes[0].story.blocks)
    quire._apply_dialog(lambda: doc_actions.apply_watermark(canvas, {"type": "none"}))
    assert not canvas.pagination.pages[0].header.float_boxes


def test_page_borders_from_the_dialog_paint_and_round_trip(quire, tmp_path, monkeypatch) -> None:
    from atboffice.modules.writer.dialogs.borders_shading import BordersShadingDialog

    canvas = _load(quire, ["Body"])
    box = {
        side: BorderProperties(val="double", sz=1.5, color="0000FF", space=24.0)
        for side in ("top", "left", "bottom", "right")
    }
    monkeypatch.setattr(BordersShadingDialog, "exec", lambda self: QDialog.DialogCode.Accepted)
    monkeypatch.setattr(
        BordersShadingDialog,
        "get_properties",
        lambda self: {"page_tab": True, "page_borders": box, "page_apply_to": "all"},
    )
    quire.open_borders_dialog()
    assert canvas.doc.sect.pg_borders["top"].val == "double"
    calls: list[Any] = []
    original = canvas._paint_page_borders
    monkeypatch.setattr(canvas, "_paint_page_borders", lambda *a: (calls.append(a), original(*a)))
    canvas.grab()
    assert calls
    back = _round_trip(canvas.doc, tmp_path)
    assert back.sect.pg_borders["left"].val == "double"
    quire.undo()
    assert not canvas.doc.sect.pg_borders

    dlg = BordersShadingDialog(page_borders=box)
    assert dlg.combo_page_setting.currentData() == "box"
    assert dlg.page_borders()["top"].val == "double"


def test_text_direction_applies_to_text_boxes_and_cells_only(quire, monkeypatch) -> None:
    canvas = quire.writer_view.canvas_view
    shown: list[Any] = []
    monkeypatch.setattr(quire.statusBar(), "showMessage", lambda *a: shown.append(a))
    assert quire.open_text_direction_dialog() is None and shown
    quire.insert_shape("textbox")
    box = canvas.selected_float()
    canvas.edit_float_text(box)
    assert doc_actions.apply_text_direction(canvas, "vert") is True
    assert box.text_dir == "vert"
    canvas.grab()


def test_font_dialog_keeps_hidden_scale_position_and_off_flags(qapp) -> None:
    from atboffice.modules.writer.dialogs.font_dialog import FontDialog
    from atboffice.modules.writer.models.properties import RunProperties

    dlg = FontDialog(props=RunProperties(vanish=True, w_scale=150, position=3.0, b=True))
    assert dlg.check_hidden.isChecked()
    assert dlg.combo_scale.currentText() == "150%"
    assert dlg.combo_position.currentData() == "raised"
    dlg.combo_style.setCurrentIndex(0)
    res = dlg.get_properties()
    assert res.vanish and res.w_scale == 150 and res.position == pytest.approx(3.0)
    assert res.b is False and res.b_off is True


def test_paragraph_dialog_keeps_tabs_and_more_spacing_opens_it(quire, monkeypatch) -> None:
    from atboffice.modules.writer.dialogs.paragraph_dialog import ParagraphDialog

    canvas = _load(quire, ["Tabbed"])
    para = canvas.doc.main.blocks[0]

    def fake_exec(dlg: ParagraphDialog) -> int:
        dlg.props.tabs = [TabStop(pos=72.0, align="left")]
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(ParagraphDialog, "exec", fake_exec)
    quire.action_registry.trigger_action("line_spacing_more")
    para = canvas.doc.main.blocks[0]
    assert [t.pos for t in para.p_pr.tabs] == [72.0]
    quire.undo()
    assert not canvas.doc.main.blocks[0].p_pr.tabs


def test_styles_pane_in_use_filter_select_all_and_new_style(quire, monkeypatch) -> None:
    canvas = _load(quire, ["Head", "Body", "Head two"])
    paras = canvas.doc.main.blocks
    paras[0].p_pr.style = "Heading1"
    paras[2].p_pr.style = "Heading1"
    canvas.refresh_layout()
    if not hasattr(quire, "styles_pane"):
        pytest.skip("styles pane not available")
    pane = quire.styles_pane
    pane.combo_show.setCurrentIndex(pane.combo_show.findData("inuse"))
    assert set(pane._style_widgets) - {"clear"} == {"Normal", "Heading1"}
    pane.update_current_style("Heading1")
    assert quire.select_style_instances() == 2
    start, end = canvas.controller.selection.ordered_range(canvas.doc)
    assert start.para_id == paras[0].id and end.para_id == paras[2].id

    canvas.controller.set_pos(DocPos(paras[1].id, 0))
    monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *a, **k: ("My Body", True)))
    pane.new_style_requested.emit()
    assert canvas.doc.styles["MyBody"].name == "My Body"
    assert canvas.doc.main.blocks[1].p_pr.style == "MyBody"


def test_autosummarize_new_document_opens_a_window(quire, monkeypatch) -> None:
    canvas = _load(quire, ["Short.", LOREM, "Tiny."])
    opened: list[list[str]] = []
    monkeypatch.setattr(quire, "open_summary_window", lambda s: opened.append(s))
    from atboffice.modules.writer.dialogs.tools_dialogs import AutoSummarizeDialog

    monkeypatch.setattr(AutoSummarizeDialog, "exec", lambda self: QDialog.DialogCode.Accepted)
    monkeypatch.setattr(
        AutoSummarizeDialog, "get_summarize_data", lambda self: {"mode": "new_doc", "length": 30}
    )
    quire.action_registry.trigger_action("autoSummarize")
    assert opened and opened[0][0].startswith("Lorem")
    assert plain_text(canvas.doc.main.blocks[0]) == "Short."
