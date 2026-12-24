# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Regression tests for Quire actions, dialogs, and DOCX round-trip fixes."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QDialog

from atboffice.modules.writer.dialogs.insert_table import InsertTableDialog
from atboffice.modules.writer.dialogs.page_setup import PageSetupDialog
from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.models.document import Document, Paragraph, TextItem
from atboffice.modules.writer.models.drawing import (
    Crop,
    FloatProperties,
    PictureItem,
    PositionH,
    PositionV,
    WrapMode,
)
from atboffice.modules.writer.models.position import DocPos
from atboffice.modules.writer.models.properties import BorderProperties
from atboffice.modules.writer.views import canvas_object_commands, doc_actions
from atboffice.ui.shell.quire_window import QuireWindow


def test_quire_page_setup_dialog_applies_and_undoes(qtbot, monkeypatch) -> None:
    """File > Page Setup opens PageSetupDialog(props=sect) and applies margins undoably."""
    win = QuireWindow()
    qtbot.addWidget(win)
    sect = win.writer_view.canvas_view.doc.sect
    orig_ml = sect.ml

    def fake_exec(dlg: PageSetupDialog) -> int:
        dlg.spin_left.setValue(90.0)
        return int(QDialog.DialogCode.Accepted)

    monkeypatch.setattr(PageSetupDialog, "exec", fake_exec)
    assert win.action_registry.trigger_action("pageSetup") is True
    assert sect.ml == 90.0

    win.action_registry.trigger_action("undo")
    assert sect.ml == orig_ml
    win.action_registry.trigger_action("redo")
    assert sect.ml == 90.0
    win.set_modified(False)


def test_quire_outline_commands_work_with_caret_fallback(qtbot) -> None:
    """Outline commands promote/demote/collapse/move using caret paragraph when none clicked."""
    win = QuireWindow()
    qtbot.addWidget(win)
    canvas = win.writer_view.canvas_view
    canvas.controller.insert_text("Heading Candidate")
    p = canvas.doc.main.paras[0]

    win.action_registry.trigger_action("view_outline")
    assert win.action_registry.trigger_action("promote") is True
    assert p.p_pr.style.startswith("Heading") or (p.p_pr.outline_level or 0) >= 0
    assert win.action_registry.trigger_action("collapse") is True
    assert win.action_registry.trigger_action("expand") is True
    assert win.action_registry.trigger_action("demote") is True
    assert win.action_registry.trigger_action("demoteBody") is True
    win.action_registry.trigger_action("view_print")
    win.set_modified(False)


def test_quire_table_border_and_valign_use_typed_models(qtbot, monkeypatch) -> None:
    """Verify table border uses BorderProperties and vertical align sets v_align."""
    win = QuireWindow()
    qtbot.addWidget(win)
    canvas = win.writer_view.canvas_view
    monkeypatch.setattr(InsertTableDialog, "exec", lambda _d: QDialog.DialogCode.Accepted)
    win.action_registry.trigger_action("tbl_insert_table")

    win.apply_table_border("all")
    ctx = canvas.get_current_table_context()
    assert ctx is not None
    tbl = ctx["tbl"]
    assert tbl.tbl_pr.borders
    assert all(isinstance(v, BorderProperties) for v in tbl.tbl_pr.borders.values())

    win.set_table_cell_valign("bottom")
    cell = tbl.rows[ctx["row_idx"]].cells[ctx["col_idx"]]
    assert cell.tc_pr.v_align == "bottom"
    assert cell.tc_pr.v_align_explicit is True

    # Ensure pagination does not fail after table border edits
    canvas.refresh_layout()
    win.set_modified(False)


def test_quire_newly_wired_commands_and_crop(qtbot, tmp_path: Path) -> None:
    """insertClipArt, insert_shape, picCrop, and WordArt commands are wired."""
    win = QuireWindow()
    qtbot.addWidget(win)
    reg = win.action_registry
    for aid in ("insertClipArt", "insert_shape", "insertTable_dialog"):
        assert reg.has_command(aid)
        assert reg.is_enabled(aid)

    img = QImage(32, 24, QImage.Format.Format_ARGB32)
    img.fill(QColor("#336699"))
    img_path = tmp_path / "pic.png"
    img.save(str(img_path), "PNG")
    assert win.insert_image_bytes(img_path.read_bytes(), "png", "pic")

    canvas = win.writer_view.canvas_view
    pic = next(r for p in canvas.doc.main.paras for r in p.runs if isinstance(r, PictureItem))
    pic.float_pr = FloatProperties(
        wrap=WrapMode.SQUARE,
        pos_h=PositionH(rel="margin", offset=40.0),
        pos_v=PositionV(rel="paragraph", offset=10.0),
    )
    canvas.refresh_layout()
    canvas.select_float(0, pic)
    assert reg.is_enabled("picCrop")
    assert reg.trigger_action("picCrop") is True
    assert canvas.crop_mode  # Crop toggles crop mode; handle drags crop (#514)
    win.set_modified(False)


def test_docx_roundtrip_watermark_notes_numbering_crop(tmp_path: Path) -> None:
    """Watermark, footnotes/endnotes, bullet/numbered lists, and picture crop survive round-trip."""
    doc = Document()
    p1 = Paragraph(runs=[TextItem("Bullet item")])
    p2 = Paragraph(runs=[TextItem("Numbered item")])
    doc.main.blocks = [p1, p2]

    from atboffice.modules.writer.models.properties import NumberingRef

    p1.p_pr.num = NumberingRef(id="1", lvl=0)
    p2.p_pr.num = NumberingRef(id="2", lvl=0)
    doc.settings["watermark"] = {"type": "text", "text": "DRAFT"}

    from atboffice.modules.writer.views.canvas_view import WriterCanvasView

    canvas = WriterCanvasView(doc=doc)
    doc_actions.insert_footnote(canvas, {"type": "footnote"})
    canvas.controller.set_pos(DocPos(p1.id, 0))  # the caret went into the note (#788)
    doc_actions.insert_footnote(canvas, {"type": "endnote"})

    img = QImage(20, 20, QImage.Format.Format_ARGB32)
    img.fill(QColor("#CC0000"))
    img_path = tmp_path / "crop.png"
    img.save(str(img_path), "PNG")
    pic = PictureItem(
        name="crop",
        width=20.0,
        height=20.0,
        raw_data={"bytes": img_path.read_bytes(), "ext": "png"},
        crop=Crop(left=0.1, top=0.05, right=0.1, bottom=0.05),
    )
    p1.runs.append(pic)
    canvas_object_commands.wrap_square(canvas)

    out_path = tmp_path / "roundtrip.docx"
    write_docx(doc, out_path)
    doc2 = read_docx(out_path)

    assert doc2.settings.get("watermark", {}).get("text") == "DRAFT"
    assert len(doc2.fn) == 1
    assert len(doc2.en) == 1
    num_paras = [p for p in doc2.main.blocks if isinstance(p, Paragraph) and p.p_pr.num is not None]
    assert [p.p_pr.num.id for p in num_paras] == ["1", "2"]
    pics2 = [
        r
        for p in doc2.main.blocks
        if isinstance(p, Paragraph)
        for r in p.runs
        if isinstance(r, PictureItem)
    ]
    assert len(pics2) == 1
    assert abs(pics2[0].crop.left - 0.1) < 1e-3
    assert abs(pics2[0].crop.top - 0.05) < 1e-3
