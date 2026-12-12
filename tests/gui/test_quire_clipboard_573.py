"""Quire clipboard keeps pictures, tables and paragraph formatting (issue #573)."""

from __future__ import annotations

from typing import Any

import pytest
from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QMimeData, QPoint, QPointF, Qt, QUrl
from PySide6.QtGui import QColor, QDropEvent, QGuiApplication, QImage
from PySide6.QtWidgets import QDialog

from atboffice.modules.writer.models.document import (
    Document,
    Paragraph,
    Table,
    TextItem,
    plain_text,
)
from atboffice.modules.writer.models.drawing import PictureItem
from atboffice.modules.writer.models.table import create_simple_table
from atboffice.modules.writer.views.caret_controller import DocPos, Selection
from atboffice.ui.shell.quire_window import QuireWindow


@pytest.fixture
def quire(qtbot):
    win = QuireWindow()
    qtbot.addWidget(win)
    win.resize(1100, 800)
    win.show()
    yield win
    win.set_modified(False)
    win.close()


def _png() -> bytes:
    img = QImage(8, 8, QImage.Format.Format_RGB32)
    img.fill(QColor("red"))
    data = QByteArray()
    buf = QBuffer(data)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    return bytes(data)


def _picture() -> PictureItem:
    return PictureItem(
        name="pic",
        width=20.0,
        height=20.0,
        raw_data={"bytes": _png(), "ext": "png"},
        image_part="media/pic.png",
    )


def _table(texts: list[list[str]]) -> Table:
    tbl = create_simple_table(len(texts), len(texts[0]), col_widths=[100.0] * len(texts[0]))
    for r, row in enumerate(texts):
        for c, text in enumerate(row):
            tbl.rows[r].cells[c].blocks = [Paragraph(runs=[TextItem(text)])]
    return tbl


def _load(quire: QuireWindow, blocks: list[Any]) -> Any:
    doc = Document()
    doc.main.blocks = blocks
    canvas = quire.writer_view.canvas_view
    canvas.set_document(doc)
    first = next(b for b in blocks if isinstance(b, Paragraph))
    canvas.controller.set_pos(DocPos(first.id, 0))
    return canvas


def _select(canvas: Any, a: Paragraph, a_off: int, b: Paragraph, b_off: int) -> None:
    canvas.controller.selection = Selection(DocPos(a.id, a_off), DocPos(b.id, b_off))
    canvas.controller.pos = DocPos(b.id, b_off)


def _doc_with_picture_and_table(quire: QuireWindow) -> tuple[Any, Paragraph, Paragraph]:
    p1 = Paragraph(runs=[TextItem("ab"), _picture(), TextItem("cd")])
    p1.p_pr.jc = "center"
    p2 = Paragraph(runs=[TextItem("ef")])
    canvas = _load(quire, [p1, _table([["x", "y"], ["z", "w"]]), p2])
    return canvas, p1, p2


def _pictures(doc: Any) -> list[Any]:
    return [
        r
        for b in doc.main.blocks
        if isinstance(b, Paragraph)
        for r in b.runs
        if isinstance(r, PictureItem)
    ]


def test_copy_puts_fragment_html_with_images_and_text_without_placeholders(quire) -> None:
    canvas, p1, p2 = _doc_with_picture_and_table(quire)
    _select(canvas, p1, 0, p2, 2)
    canvas.copy_selection()
    mime = QGuiApplication.clipboard().mimeData()
    assert mime.hasFormat("application/x-atboffice-quire-fragment")
    assert "￼" not in mime.text()
    assert mime.text() == "abcd\nx\ty\nz\tw\nef"
    html = mime.html()
    assert '<img src="data:image/png;base64,' in html
    assert "<table" in html and ">x<" in html
    assert "text-align:center" in html


def test_cut_then_paste_loses_no_pictures_or_tables(quire) -> None:
    canvas, p1, p2 = _doc_with_picture_and_table(quire)
    _select(canvas, p1, 1, p2, 1)
    canvas.cut_selection()
    blocks = canvas.doc.main.blocks
    assert [plain_text(b) for b in blocks] == ["af"]
    assert not _pictures(canvas.doc)

    canvas.paste_from_clipboard()
    blocks = canvas.doc.main.blocks
    assert [type(b).__name__ for b in blocks] == ["Paragraph", "Table", "Paragraph"]
    assert plain_text(blocks[0]).replace("￼", "") == "abcd"
    assert len(_pictures(canvas.doc)) == 1
    assert plain_text(blocks[2]) == "ef"
    assert plain_text(blocks[1].rows[1].cells[1].blocks[0]) == "w"
    assert blocks[0].p_pr.jc == "center"
    ids = [b.id for b in blocks]
    assert len(set(ids)) == len(ids)
    assert canvas.controller.pos == DocPos(blocks[2].id, 1)

    quire.undo()
    assert [plain_text(b) for b in canvas.doc.main.blocks] == ["af"]


def test_paste_into_another_document_brings_picture_bytes(quire) -> None:
    canvas, p1, p2 = _doc_with_picture_and_table(quire)
    p1.runs[1].raw_xml = "<w:drawing xmlns:w='urn:x'/>"
    _select(canvas, p1, 0, p1, 5)
    canvas.copy_selection()

    target = Paragraph(runs=[TextItem("[]")])
    _load(quire, [target])
    canvas.controller.set_pos(DocPos(target.id, 1))
    canvas.paste_from_clipboard()
    pics = _pictures(canvas.doc)
    assert len(pics) == 1
    assert pics[0].raw_xml is None  # its relationships belong to the other document
    assert pics[0].raw_data["bytes"] == _png()
    assert plain_text(canvas.doc.main.blocks[0]).replace("￼", "") == "[abcd]"


def test_html_paste_keeps_alignment_indents_lists_and_headings(quire) -> None:
    canvas = _load(quire, [Paragraph(runs=[TextItem("")])])
    mime = QMimeData()
    mime.setHtml(
        '<h2>Title</h2><p style="text-align:right;margin-left:36pt;text-indent:-18pt">R</p>'
        "<ul><li>one</li><li>two</li></ul><ol><li>first</li></ol>"
    )
    mime.setText("x")
    QGuiApplication.clipboard().setMimeData(mime)
    canvas.paste_from_clipboard()
    paras = [b for b in canvas.doc.main.blocks if isinstance(b, Paragraph)]
    assert [plain_text(p) for p in paras] == ["Title", "R", "one", "two", "first"]
    assert paras[0].p_pr.style == "Heading2"
    assert paras[1].p_pr.jc == "right"
    assert paras[1].p_pr.ind.left == pytest.approx(36.0)
    assert paras[1].p_pr.ind.first_line == pytest.approx(-18.0)
    assert paras[2].p_pr.num is not None and paras[3].p_pr.num.id == paras[2].p_pr.num.id
    assert paras[4].p_pr.num is not None and paras[4].p_pr.num.id != paras[2].p_pr.num.id
    assert len(canvas.doc.numbering["nums"]) == 2  # real numbering definitions


def test_paste_special_keeps_text_only(quire, monkeypatch) -> None:
    from atboffice.modules.writer.dialogs import paste_special_dialog as psd

    canvas, p1, p2 = _doc_with_picture_and_table(quire)
    _select(canvas, p1, 0, p1, 5)
    canvas.copy_selection()
    seen: list[list[str]] = []

    def fake_exec(self: Any) -> QDialog.DialogCode:
        seen.append(list(self._formats))
        self.list_formats.setCurrentRow(self._formats.index("text"))
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(psd.PasteSpecialDialog, "exec", fake_exec)
    canvas.controller.set_pos(DocPos(p2.id, 2))
    assert canvas.paste_special()
    assert seen == [["quire", "html", "text"]]
    assert plain_text(canvas.doc.main.blocks[-1]) == "efabcd"
    assert len(_pictures(canvas.doc)) == 1  # nothing but text was pasted


def test_paste_special_is_on_the_edit_menu(quire) -> None:
    act = quire.action_registry.get_action("pasteSpecial")
    assert act is not None and act.isVisible()


def test_paste_special_dialog_retranslates(qtbot) -> None:
    from atboffice.core.i18n import load_locale
    from atboffice.modules.writer.dialogs.paste_special_dialog import PasteSpecialDialog

    dlg = PasteSpecialDialog(["quire", "text"])
    qtbot.addWidget(dlg)
    try:
        load_locale("en")
        dlg.retranslate_ui()
        assert dlg.windowTitle() == "Paste Special"
        assert dlg.list_formats.item(1).text() == "Unformatted Text"
    finally:
        load_locale("zh-CN")


def test_dragging_selected_text_moves_it(quire) -> None:
    a = Paragraph(runs=[TextItem("hello world")])
    b = Paragraph(runs=[TextItem("end")])
    canvas = _load(quire, [a, b])
    _select(canvas, a, 0, a, 6)  # "hello "
    assert canvas._pos_in_selection(DocPos(a.id, 3))
    assert canvas.drop_selection_at(DocPos(b.id, 3))
    assert [plain_text(p) for p in canvas.doc.main.blocks] == ["world", "endhello "]
    quire.undo()
    assert [plain_text(p) for p in canvas.doc.main.blocks] == ["hello world", "end"]


def test_dragging_text_backwards_and_ctrl_copies(quire) -> None:
    a = Paragraph(runs=[TextItem("abc")])
    b = Paragraph(runs=[TextItem("xyz")])
    canvas = _load(quire, [a, b])
    _select(canvas, b, 1, b, 3)
    assert canvas.drop_selection_at(DocPos(a.id, 0))
    assert [plain_text(p) for p in canvas.doc.main.blocks] == ["yzabc", "x"]
    _select(canvas, a, 0, a, 2)
    assert canvas.drop_selection_at(DocPos(b.id, 1), copy_text=True)
    assert [plain_text(p) for p in canvas.doc.main.blocks] == ["yzabc", "xyz"]


def test_drop_onto_selection_does_nothing(quire) -> None:
    a = Paragraph(runs=[TextItem("abcdef")])
    canvas = _load(quire, [a])
    _select(canvas, a, 1, a, 4)
    assert not canvas.drop_selection_at(DocPos(a.id, 2))
    assert plain_text(canvas.doc.main.blocks[0]) == "abcdef"


def test_image_file_dropped_on_page_is_inserted_where_dropped(quire, tmp_path) -> None:
    path = tmp_path / "dot.png"
    path.write_bytes(_png())
    a = Paragraph(runs=[TextItem("first")])
    b = Paragraph(runs=[TextItem("second")])
    canvas = _load(quire, [a, b])
    canvas.controller.set_pos(DocPos(a.id, 0))
    quire.show()
    canvas.refresh_layout()
    # A window point over the start of the second line of text.
    target = None
    vp = canvas.viewport()
    for y in range(0, vp.height(), 2):
        for x in range(0, vp.width(), 4):
            pos = canvas.controller.canvas_to_pos(*canvas.viewport_to_doc_coords(QPoint(x, y)))
            if pos.para_id == b.id and pos.offset == 0:
                target = QPoint(x, y)
                break
        if target is not None:
            break
    assert target is not None
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(path))])
    event = QDropEvent(
        QPointF(vp.mapTo(quire, target)),
        Qt.DropAction.CopyAction,
        mime,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    quire.dropEvent(event)
    assert not _pictures_in(a) and len(_pictures_in(b)) == 1


def _pictures_in(p: Paragraph) -> list[Any]:
    return [r for r in p.runs if isinstance(r, PictureItem)]
