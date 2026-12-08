# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Outline levels, Outline/Reading/Web views, hyperlinks, spelling, mail merge, paste (#521)."""

from __future__ import annotations

from typing import Any

import pytest
from PySide6.QtCore import QMimeData, QPoint, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialog

from atboffice.modules.writer.models.document import (
    BreakItem,
    Document,
    Paragraph,
    TextItem,
    plain_text,
)
from atboffice.modules.writer.models.properties import RunProperties
from atboffice.modules.writer.views.caret_controller import DocPos
from atboffice.modules.writer.views.view_modes import ViewMode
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


def _load(quire: QuireWindow, paras: list[Paragraph]) -> Any:
    doc = Document()
    doc.main.blocks = paras
    canvas = quire.writer_view.canvas_view
    canvas.set_document(doc)
    canvas.controller.set_pos(DocPos(paras[0].id, 0))
    return canvas


def _p(text: str, style: str | None = None) -> Paragraph:
    p = Paragraph(runs=[TextItem(text)])
    p.p_pr.style = style
    return p


def test_outline_level_is_zero_based_everywhere(quire) -> None:
    from atboffice.modules.writer.dialogs.paragraph_dialog import ParagraphDialog

    body, h2 = _p("Body"), _p("Sub", "Heading2")
    canvas = _load(quire, [body, h2])
    canvas.change_outline_level(-1)  # promote body text: Level 9
    assert body.p_pr.outline_level == 8
    canvas.controller.set_pos(DocPos(h2.id, 0))
    canvas.change_outline_level(1)  # Heading 2 (Level 2) demoted: Level 3
    assert h2.p_pr.outline_level == 2
    canvas.set_outline_level(1)
    assert h2.p_pr.outline_level == 0
    dlg = ParagraphDialog(props=h2.p_pr)
    assert dlg.combo_outline.currentData() == 0
    assert dlg.get_properties().outline_level == 0


def test_outline_view_scrolls_takes_keys_and_keeps_undo(quire) -> None:
    paras = [_p(f"Heading {i}", "Heading1") for i in range(40)]
    canvas = _load(quire, paras)
    view = quire.writer_view
    view.set_view_mode(ViewMode.OUTLINE)
    widget = view.outline_widget
    assert view.outline_scroll.widget() is widget
    widget.grab()
    widget.selected_para = paras[1]
    canvas.controller.insert_text("x")  # an earlier, unrelated edit
    QTest.keyClick(
        widget,
        Qt.Key.Key_Right,
        Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.ShiftModifier,
    )
    assert paras[1].p_pr.outline_level == 1  # demoted to Level 2
    quire.undo()
    restored = canvas.doc.main.blocks[1]
    assert restored.p_pr.outline_level in (None, 0)
    assert canvas.can_undo()  # earlier history survived the outline edit


def test_reading_view_single_page_and_web_view_shows_all_pages(quire) -> None:
    paras = [_p("One"), Paragraph(runs=[BreakItem(break_type="page")]), _p("Two")]
    canvas = _load(quire, paras)
    assert len(canvas.pagination.pages) >= 2
    canvas.set_view_mode(ViewMode.READING)
    canvas.reading_pages = 1
    canvas._invalidate_page_geom_cache()
    canvas._ensure_page_geom_cache()
    rects = [r for r, _c in canvas._page_slots_cache]
    assert rects[1].top() > rects[0].bottom()  # one page per row
    canvas.set_view_mode(ViewMode.WEB)
    canvas._ensure_page_geom_cache()
    slots = canvas._page_slots_cache
    assert all(not r.isEmpty() for r, _c in slots)
    assert len(canvas.visible_page_indices(0, 1e9)) == len(slots)


def test_ctrl_click_opens_external_hyperlinks(quire, monkeypatch) -> None:
    from PySide6.QtGui import QDesktopServices

    link = Paragraph(
        runs=[TextItem("example site", RunProperties(link={"url": "https://example.com"}))]
    )
    canvas = _load(quire, [link])
    opened: list[str] = []
    monkeypatch.setattr(
        QDesktopServices, "openUrl", lambda url: opened.append(url.toString()) or True
    )
    page_idx, pt, _h = canvas.controller.pos_to_canvas(DocPos(link.id, 2))
    r = canvas.page_rect_canvas(page_idx)
    vp = QPoint(
        int(r.left() + canvas.pt_to_px(pt.x()) - canvas.horizontalScrollBar().value()),
        int(r.top() + canvas.pt_to_px(pt.y() + 5) - canvas.verticalScrollBar().value()),
    )
    QTest.mouseClick(
        canvas.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, vp
    )
    assert opened == []
    QTest.mouseClick(
        canvas.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ControlModifier, vp
    )
    assert opened == ["https://example.com"]
    assert canvas.open_external_link({"url": "file:///etc/passwd"}) is False


def test_spelling_change_all_terminates_and_is_undoable(quire) -> None:
    from atboffice.modules.writer.dialogs.spelling_dialog import SpellingGrammarDialog

    canvas = _load(quire, [_p("cat cat category"), _p("a cat")])
    dlg = SpellingGrammarDialog(
        canvas.doc, controller=canvas.controller, edit_runner=canvas.run_undoable
    )
    dlg.issues = [{"para": canvas.doc.main.blocks[0], "word": "cat", "start": 0, "end": 3}]
    dlg.current_idx = 0
    dlg._get_selected_replacement = lambda: "cats"  # contains the word itself
    dlg.show_next_issue = lambda: None
    dlg._on_change_all()
    assert plain_text(canvas.doc.main.blocks[0]) == "cats cats category"
    assert plain_text(canvas.doc.main.blocks[1]) == "a cats"
    quire.undo()
    assert plain_text(canvas.doc.main.blocks[0]) == "cat cat category"
    assert dlg.autocorrect_engine is canvas.controller.autocorrect


def test_mail_merge_preview_repaginates(quire, monkeypatch) -> None:
    view = quire.writer_view
    calls: list[int] = []
    monkeypatch.setattr(view.canvas_view, "refresh_layout", lambda: calls.append(1))
    view.toggle_mail_merge_preview()
    view.step_mail_merge_record(1)
    assert len(calls) == 2


def test_html_paste_keeps_empty_lines_and_tabs(quire) -> None:
    canvas = _load(quire, [_p("")])
    mime = QMimeData()
    mime.setHtml("<p>one</p><p></p><p>a&emsp;b</p>")
    mime.setText("one\n\na\tb")
    QGuiApplication.clipboard().setMimeData(mime)
    canvas.paste_from_clipboard()
    texts = [plain_text(p) for p in canvas.doc.main.blocks if isinstance(p, Paragraph)]
    assert texts[:3] == ["one", "", "a\tb"]
    assert any(it.t == "tab" for it in canvas.doc.main.blocks[2].runs)


def test_tabs_dialog_uses_the_document_default_tab(quire, monkeypatch) -> None:
    from atboffice.modules.writer.dialogs.tabs_dialog import TabsDialog

    canvas = _load(quire, [_p("x")])
    canvas.doc.settings["defaultTabStop"] = 1440
    seen: list[float] = []
    orig = TabsDialog.__init__

    def spy(self: Any, *a: Any, **k: Any) -> None:
        seen.append(k.get("default_tab"))
        orig(self, *a, **k)

    monkeypatch.setattr(TabsDialog, "__init__", spy)
    monkeypatch.setattr(TabsDialog, "exec", lambda self: QDialog.DialogCode.Rejected)
    quire.writer_view._on_tabs_dialog_requested()
    assert seen == [72.0]


def _paste_html(canvas: Any, html_text: str) -> None:
    mime = QMimeData()
    mime.setHtml(html_text)
    mime.setText("x")
    QGuiApplication.clipboard().setMimeData(mime)
    canvas.paste_from_clipboard()


def test_html_paste_makes_real_tables(quire) -> None:
    from atboffice.modules.writer.models.document import Table

    canvas = _load(quire, [_p("before after")])
    canvas.controller.set_pos(DocPos(canvas.doc.main.blocks[0].id, 7))
    _paste_html(
        canvas,
        "<p>intro</p><table><tr><th>Name</th><th>Qty</th></tr>"
        "<tr><td><b>Apple</b></td><td>3</td></tr>"
        "<tr><td colspan='2'>total</td></tr></table><p>outro</p>",
    )
    blocks = canvas.doc.main.blocks
    tbl = next(b for b in blocks if isinstance(b, Table))
    i = blocks.index(tbl)
    assert plain_text(blocks[i - 1]) == "before intro"
    assert plain_text(blocks[i + 1]) == "outroafter"
    assert len(tbl.rows) == 3 and len(tbl.grid) == 2
    assert plain_text(tbl.rows[1].cells[0].blocks[0]) == "Apple"
    assert tbl.rows[1].cells[0].blocks[0].runs[0].r_pr.b
    assert tbl.rows[0].cells[0].blocks[0].runs[0].r_pr.b  # <th> is bold
    assert len(tbl.rows[2].cells) == 1 and tbl.rows[2].cells[0].tc_pr.grid_span == 2
    quire.undo()
    assert not any(isinstance(b, Table) for b in canvas.doc.main.blocks)
    assert plain_text(canvas.doc.main.blocks[0]) == "before after"


def test_html_paste_inserts_data_uri_and_local_pictures(quire, tmp_path) -> None:
    import base64

    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    from PySide6.QtGui import QColor, QImage

    from atboffice.modules.writer.models.drawing import PictureItem

    img = QImage(8, 6, QImage.Format.Format_RGB32)
    img.fill(QColor(255, 0, 0))
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    png = bytes(ba.data())
    local = tmp_path / "pic.png"
    local.write_bytes(png)
    b64 = base64.b64encode(png).decode()

    canvas = _load(quire, [_p("")])
    _paste_html(
        canvas,
        f'<p>a<img src="data:image/png;base64,{b64}" width="40" height="30" alt="red">'
        f'b<img src="{local.as_uri()}"><img src="https://example.invalid/x.png" alt="web"></p>',
    )
    p = canvas.doc.main.blocks[0]
    pics = [r for r in p.runs if isinstance(r, PictureItem)]
    assert len(pics) == 2
    assert pics[0].width == 30.0 and pics[0].height == 22.5 and pics[0].alt_text == "red"
    assert pics[1].raw_data["bytes"] == png
    assert "web" in plain_text(p)  # remote pictures are not fetched; their alt text stays
    quire.undo()
    assert not any(isinstance(r, PictureItem) for r in canvas.doc.main.blocks[0].runs)


def test_address_block_and_greeting_line_preview_on_canvas(quire, tmp_path) -> None:
    from atboffice.modules.writer.io.docx_reader import read_docx
    from atboffice.modules.writer.io.docx_writer import write_docx
    from atboffice.modules.writer.models.mailmerge import MailMergeDataSource

    canvas = _load(quire, [_p(""), _p("")])
    view = quire.writer_view
    view.mailmerge_engine.set_data_source(
        MailMergeDataSource(
            fields=["First Name", "Last Name", "Address Line 1", "City", "State", "ZIP Code"],
            rows=[["Ada", "Lovelace", "12 St James's Sq", "London", "", "SW1"]],
        )
    )
    first, second = canvas.doc.main.blocks[0], canvas.doc.main.blocks[1]
    canvas.controller.set_pos(DocPos(first.id, 0))
    assert quire.action_registry.trigger_action("mmAddress") is True
    canvas.controller.set_pos(DocPos(second.id, 0))
    assert quire.action_registry.trigger_action("mmGreeting") is True
    assert plain_text(first) == "«AddressBlock»"

    view.toggle_mail_merge_preview()
    assert plain_text(second) == "Dear Ada Lovelace,"
    assert sum(1 for r in first.runs if r.t == "br") == 2  # three address lines
    lines = [
        ln
        for page in canvas.pagination.pages
        for col in page.regions[0].columns
        for f in col.fragments
        if f.paragraph is first
        for ln in f.lines
    ]
    assert len(lines) == 3
    canvas.grab()

    view.toggle_mail_merge_preview()
    path = tmp_path / "merge.docx"
    write_docx(canvas.doc, str(path))
    back = read_docx(str(path))
    from atboffice.modules.writer.models.document import FieldBeginItem

    instrs = " ".join(
        r.instr
        for p in back.main.blocks
        if isinstance(p, Paragraph)
        for r in p.runs
        if isinstance(r, FieldBeginItem)
    )
    assert "ADDRESSBLOCK" in instrs and "GREETINGLINE" in instrs

    quire.undo()
    quire.undo()
    assert plain_text(canvas.doc.main.blocks[0]) == ""
