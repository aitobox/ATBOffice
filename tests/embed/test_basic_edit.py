# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Editing in an embedded widget, and saving without losing anything (#1350, #1351)."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QGuiApplication, QKeyEvent
from PySide6.QtWidgets import QApplication

from atboffice.embed import EmbedConfig, OfficeEmbedWidget, create_embed_widget
from atboffice.model.formats import UnsupportedFormatError
from tests._legacy_fixtures import build_biff8_xls
from tests.embed.conftest import FOREIGN_PART, FOREIGN_XML, part

KINDS = ("docx", "xlsx", "pptx")
FORMAT_KEYS = {
    "bold",
    "italic",
    "underline",
    "font_family",
    "font_size",
    "alignment",
    "can_undo",
    "can_redo",
}


def press(widget: OfficeEmbedWidget, key: Qt.Key, text: str = "", ctrl: bool = False) -> None:
    mods = Qt.KeyboardModifier.ControlModifier if ctrl else Qt.KeyboardModifier.NoModifier
    target = widget.focusProxy()
    QApplication.sendEvent(target, QKeyEvent(QEvent.Type.KeyPress, key, mods, text))


def edit(widget: OfficeEmbedWidget) -> None:
    """Select the first "needle" and type over it."""
    widget.clear_find()
    assert widget.find("needle")[0] == 0
    press(widget, Qt.Key.Key_Z, "z")
    if widget.KIND == "spreadsheet":
        press_in_cell(widget)
    if widget.KIND == "presentation":
        widget._scene.finish_active_text_editing(commit=True)
    QApplication.processEvents()


def press_in_cell(widget: OfficeEmbedWidget) -> None:
    assert widget._view.editor_controller.commit()


def text_of(widget: OfficeEmbedWidget) -> str:
    if widget.KIND == "writer":
        from atboffice.modules.writer.models.document import ptext

        return ptext(widget._view.canvas_view.doc.main.blocks[0])
    if widget.KIND == "spreadsheet":
        return str(widget._view.workbook.sheets[0].get_cell_value(0, 0))
    return widget._deck.slides[0].shapes[0].text.to_plain_text()


@pytest.mark.parametrize("kind", KINDS)
def test_edit_undo_format_save_and_reopen(kind, sample, open_embed) -> None:
    path = sample(kind)
    widget = open_embed(path)
    assert widget.heard["load_failed"] == []
    original = text_of(widget)
    assert not widget.is_dirty() and not widget.can_undo()
    assert widget.can_save_in_place() and widget.capabilities().supports_encrypted

    edit(widget)
    changed = text_of(widget)
    assert "z" in changed and changed != original
    assert widget.is_dirty() and widget.can_undo() and not widget.can_redo()
    widget.undo()
    assert text_of(widget) == original
    assert not widget.is_dirty() and widget.can_redo()
    widget.redo()
    assert text_of(widget) == changed
    assert widget.heard["dirty_changed"] == [True, False, True]

    if kind == "docx":
        press(widget, Qt.Key.Key_A, ctrl=True)
        widget._view.canvas_view.controller.select_all()
    elif kind == "pptx":
        widget._scene.select_all_shapes()
    widget.set_bold(True)
    widget.set_italic(True)
    widget.set_underline(True)
    widget.set_font_family("Tinos")
    widget.set_font_size(21)
    widget.set_alignment("center")
    QApplication.processEvents()
    wanted = {
        "bold": True,
        "italic": True,
        "underline": True,
        "font_family": "Tinos",
        "font_size": 21.0,
        "alignment": "center",
    }
    state = widget.heard["selection_format_changed"][-1]
    assert state == {**wanted, "can_undo": True, "can_redo": False}

    assert widget.save() == path
    assert widget.heard["saved"] == [str(path)]
    assert not widget.is_dirty() and widget.heard["dirty_changed"][-1] is False
    assert part(path, FOREIGN_PART) == FOREIGN_XML

    again = open_embed(path)
    assert text_of(again) == changed
    if kind == "pptx":
        again._scene.select_all_shapes()
    assert {k: again._format()[k] for k in wanted} == wanted
    # Saving twice starts from the file just written.
    edit(again)
    again.save()
    assert part(path, FOREIGN_PART) == FOREIGN_XML


@pytest.mark.parametrize("kind", KINDS)
def test_signals_carry_the_documented_payloads(kind, sample, open_embed) -> None:
    path = sample(kind)
    widget = open_embed(path, "read_only")
    QApplication.processEvents()
    heard = widget.heard
    (loaded,) = heard["document_loaded"]
    assert loaded.keys() == {"path", "kind", "adapter_id", "warnings", "metadata"}
    assert loaded["path"] == str(path) and loaded["kind"] == widget.KIND
    assert loaded["adapter_id"] == widget.capabilities().adapter_id
    assert loaded["warnings"] == [] and isinstance(loaded["metadata"], dict)
    assert heard["selection_format_changed"][-1].keys() == FORMAT_KEYS
    first = {"docx": "Page 1 / ", "xlsx": "Data", "pptx": "1 / 3"}[kind]
    assert heard["page_or_sheet_changed"][-1].startswith(first)
    widget.set_zoom(1.5)
    assert heard["zoom_changed"][-1] == pytest.approx(1.5)
    widget.zoom_in()
    assert heard["zoom_changed"][-1] > 1.5
    widget.zoom_out()
    widget.reset_zoom()
    assert heard["zoom_changed"][-1] < 1.5 and heard["load_failed"] == []


def test_place_follows_scrolling_sheets_and_slides(sample, open_embed) -> None:
    writer = open_embed(sample("docx"), "read_only")
    bar = writer._view.canvas_view.verticalScrollBar()
    bar.setValue(bar.maximum())
    pages = len(writer._view.canvas_view.pagination.pages)
    assert pages > 1 and writer.heard["page_or_sheet_changed"][-1] == f"Page {pages} / {pages}"

    ledger = open_embed(sample("xlsx"), "read_only")
    ledger._view.sheet_tab_bar.set_active_index(1)
    assert ledger.heard["page_or_sheet_changed"] == ["Data", "More"]

    lectern = open_embed(sample("pptx"), "read_only")
    press(lectern, Qt.Key.Key_PageDown)
    press(lectern, Qt.Key.Key_Down)
    press(lectern, Qt.Key.Key_Down)  # the last one already
    press(lectern, Qt.Key.Key_Up)
    lectern._rail.setCurrentRow(0)
    places = lectern.heard["page_or_sheet_changed"]
    assert places == ["1 / 3", "2 / 3", "3 / 3", "2 / 3", "1 / 3"]


@pytest.mark.parametrize(("kind", "total"), [("docx", 90), ("xlsx", 6), ("pptx", 3)])
def test_find_goes_round_in_both_directions(kind, total, sample, open_embed) -> None:
    widget = open_embed(sample(kind), "read_only")
    assert widget.find("needle") == (0, total)
    assert widget.find("needle") == (1, total)
    assert widget.find("needle", forward=False) == (0, total)
    assert widget.find("needle", forward=False) == (total - 1, total)
    assert widget.find("needle") == (0, total)
    cased = {"docx": 0, "xlsx": 5, "pptx": 0}[kind]
    assert widget.find("needle", case_sensitive=True) == ((0, cased) if cased else (-1, 0))
    assert widget.find("nowhere") == (-1, 0) and widget.find("") == (-1, 0)
    widget.clear_find()
    assert widget.find("needle", forward=False) == (total - 1, total)
    last = {"docx": "Page", "xlsx": "More", "pptx": "3 / 3"}[kind]
    assert widget.heard["page_or_sheet_changed"][-1].startswith(last)
    assert not widget.is_dirty()


def test_clipboard_and_menu_keys(sample, open_embed) -> None:
    widget = open_embed(sample("docx"))
    widget.find("needle")
    press(widget, Qt.Key.Key_C, ctrl=True)
    assert QGuiApplication.clipboard().text() == "Needle"
    press(widget, Qt.Key.Key_B, ctrl=True)
    assert widget._format()["bold"]
    press(widget, Qt.Key.Key_B, ctrl=True)
    assert not widget._format()["bold"]
    press(widget, Qt.Key.Key_X, ctrl=True)
    assert text_of(widget).startswith(" 0")
    press(widget, Qt.Key.Key_V, ctrl=True)
    assert text_of(widget).startswith("Needle 0")
    press(widget, Qt.Key.Key_Z, ctrl=True)
    assert text_of(widget).startswith(" 0")


@pytest.mark.parametrize("kind", KINDS)
def test_read_only_widget_changes_nothing(kind, sample, open_embed) -> None:
    path = sample(kind)
    before = path.read_bytes()
    widget = open_embed(path, "read_only")
    original = text_of(widget)
    QGuiApplication.clipboard().setText("pasted")
    widget.find("needle")
    press(widget, Qt.Key.Key_Z, "z")
    press(widget, Qt.Key.Key_Delete)
    press(widget, Qt.Key.Key_V, ctrl=True)
    for call in (widget.cut, widget.paste, widget.undo, widget.redo):
        call()
    widget.set_bold(True)
    widget.set_font_size(30)
    widget.set_font_family("Tinos")
    widget.set_alignment("right")
    assert text_of(widget) == original
    assert not widget.is_dirty() and not widget.can_undo() and not widget.can_redo()
    assert not widget.can_save_in_place()
    for target in (None, path.with_name(f"copy.{kind}")):
        with pytest.raises(PermissionError):
            widget.save(target)
    assert path.read_bytes() == before and not path.with_name(f"copy.{kind}").exists()
    assert widget.heard["dirty_changed"] == []
    widget.copy_selection()
    assert "eedle" in QGuiApplication.clipboard().text()


def test_xls_is_saved_as_xlsx_only(tmp_path, open_embed) -> None:
    path = tmp_path / "old.xls"
    path.write_bytes(build_biff8_xls())
    widget = open_embed(path)
    assert widget.heard["load_failed"] == []
    assert not widget.can_save_in_place()
    assert widget.capabilities().suggested_save_ext == ".xlsx"
    with pytest.raises(ValueError, match=r"\.xlsx"):
        widget.save()
    with pytest.raises(UnsupportedFormatError):
        widget.save(tmp_path / "again.xls")
    target = tmp_path / "new.xlsx"
    assert widget.save(target) == target
    assert widget.can_save_in_place() and widget.save() == target
    assert open_embed(target)._view.workbook.sheets[0].get_cell_value(0, 2) == "Hello"


def test_disguised_doc_is_saved_as_docx(tmp_path, open_embed) -> None:
    path = tmp_path / "letter.doc"
    path.write_bytes(rb"{\rtf1\ansi Needle in rich text}")
    widget = open_embed(path)
    with pytest.raises(ValueError, match=r"\.docx"):
        widget.save()
    target = widget.save(tmp_path / "letter.docx")
    assert text_of(open_embed(target)).startswith("Needle")


@pytest.mark.parametrize("kind", KINDS)
def test_failed_save_leaves_the_file_alone(kind, sample, open_embed, monkeypatch) -> None:
    path = sample(kind)
    before = path.read_bytes()
    widget = open_embed(path)
    edit(widget)

    def full_disk(target: Path) -> None:
        target.write_bytes(b"half")
        raise OSError("No space left on device")

    monkeypatch.setattr(widget, "_write", full_disk)
    with pytest.raises(OSError, match="No space"):
        widget.save()
    assert path.read_bytes() == before
    assert [p.name for p in path.parent.iterdir()] == [path.name]
    assert widget.is_dirty() and widget.heard["saved"] == []


def test_failed_load_keeps_the_document(sample, tmp_path, open_embed) -> None:
    widget = open_embed(sample("docx"))
    before = text_of(widget)
    broken = tmp_path / "broken.docx"
    broken.write_bytes(b"PK\x03\x04 not a package")
    widget.load_file(broken)
    widget.load_file(tmp_path / "missing.docx")
    widget.load_file(sample("xlsx"))
    assert len(widget.heard["load_failed"]) == 3 and all(widget.heard["load_failed"])
    assert len(widget.heard["document_loaded"]) == 1
    assert text_of(widget) == before


def test_typing_in_a_cell_counts_as_a_change_and_is_saved(sample, open_embed) -> None:
    path = sample("xlsx")
    widget = open_embed(path)
    press(widget, Qt.Key.Key_7, "7")
    assert widget.is_dirty()
    widget.save()
    assert open_embed(path)._view.workbook.sheets[0].get_cell_value(0, 0) == 7


def test_moving_a_floating_object_can_be_undone(sample, open_embed) -> None:
    from atboffice.modules.spreadsheet.models.floating_object import FloatingObject

    widget = open_embed(sample("xlsx"))
    layer = widget._view.object_layer
    layer.model.drawings.append(FloatingObject(id=1, kind="rect", name="Box"))
    layer.select_object(layer.objects[0])
    layer.nudge_selected(5, 0)
    assert widget.is_dirty() and widget.can_undo()
    widget.undo()
    assert not widget.is_dirty()


def test_empty_placeholders_invite_to_type_only_when_editing(sample, open_embed) -> None:
    for mode, shown in (("read_only", False), ("basic_edit", True)):
        assert open_embed(sample("pptx"), mode)._scene.show_placeholder_prompts is shown


def test_factory_refuses_what_probe_refuses(tmp_path) -> None:
    for name in ("notes.txt", "old.odt", "missing.docx"):
        if name != "missing.docx":
            (tmp_path / name).write_bytes(b"text")
        with pytest.raises(UnsupportedFormatError):
            create_embed_widget(tmp_path / name)


def test_the_base_widget_is_abstract(qapp) -> None:
    with pytest.raises(TypeError):
        OfficeEmbedWidget(EmbedConfig())


@pytest.mark.parametrize("kind", KINDS)
def test_cleanup_stops_everything_and_may_be_repeated(kind, sample, open_embed) -> None:
    from PySide6.QtCore import QTimer

    widget = open_embed(sample(kind))
    widget.show()
    widget.cleanup()
    widget.cleanup()
    assert [t for t in widget.findChildren(QTimer) if t.isActive()] == []
    widget.set_bold(True)
    widget.undo()
    assert not widget.is_dirty()


def test_cleanup_gives_back_embedded_fonts(sample, open_embed) -> None:
    class Fonts:
        released = 0

        def release(self) -> None:
            self.released += 1

        def when_ready(self, callback: object) -> None: ...

    lectern, fonts = open_embed(sample("pptx")), Fonts()
    lectern._deck.props["_embedded_fonts"] = fonts
    lectern.cleanup()
    writer, more = open_embed(sample("docx")), Fonts()
    writer._view.canvas_view.doc.embedded_fonts = more
    writer.cleanup()
    assert fonts.released == more.released == 1


# -- found in review ------------------------------------------------------------------------


def _edit_slide_text(widget: OfficeEmbedWidget) -> object:
    item = widget._scene.get_shape_item(widget._deck.slides[0].shapes[0].id)
    item.setSelected(True)
    return item.start_text_editing()


def test_undo_while_editing_slide_text_never_empties_it(sample, open_embed) -> None:
    widget = open_embed(sample("pptx"))
    editor = _edit_slide_text(widget)
    assert not widget.can_undo()
    widget.undo()
    widget._scene.finish_active_text_editing(commit=True)
    assert text_of(widget) == "Needle 0"
    editor = _edit_slide_text(widget)
    editor.textCursor().insertText("qr")
    assert widget.can_undo()
    widget.undo()
    assert editor.toPlainText() == "Needle 0"
    widget._scene.finish_active_text_editing(commit=True)
    assert text_of(widget) == "Needle 0"


def _group_rows(widget: OfficeEmbedWidget) -> None:
    from atboffice.modules.spreadsheet.models import outline

    grid = widget._view.grid
    outline.group(grid.model, "row", 1, 2)
    grid.outline_changed()
    QApplication.processEvents()


def _click_gutter(widget: OfficeEmbedWidget) -> bool:
    gutter = widget._view.grid.outline_gutter
    rect = next(rect for rect, _kind, payload in gutter.buttons() if not isinstance(payload, int))
    return gutter.click(rect.center())


def test_outline_buttons_are_refused_in_a_read_only_workbook(sample, open_embed) -> None:
    widget = open_embed(sample("xlsx"), "read_only")
    _group_rows(widget)
    hidden = set(widget._view.model.geometry.hidden_rows)
    assert not _click_gutter(widget)
    assert widget._view.model.geometry.hidden_rows == hidden
    assert not widget.is_dirty() and widget.heard["dirty_changed"] == []


def test_a_change_without_an_undo_step_stays_unsaved(sample, open_embed) -> None:
    widget = open_embed(sample("xlsx"))
    _group_rows(widget)
    widget.save()
    QApplication.processEvents()
    widget.set_bold(True)
    QApplication.processEvents()
    assert _click_gutter(widget)
    QApplication.processEvents()
    while widget.can_undo():
        widget.undo()
    assert widget.is_dirty()
    widget.save()
    assert not widget.is_dirty()


@pytest.mark.parametrize("kind", KINDS)
def test_rolling_back_a_failed_open_keeps_unsaved_changes(
    kind, sample, open_embed, monkeypatch
) -> None:
    path = sample(kind)
    widget = open_embed(path)
    for _ in range(2):
        edit(widget)
    widget.undo()
    changed, show, calls = text_of(widget), widget._show, []

    def fails_once(model: object) -> None:
        show(model)
        calls.append(model)
        if len(calls) == 1:
            raise RuntimeError("layout")

    monkeypatch.setattr(widget, "_show", fails_once)
    widget.load_file(path)
    assert len(calls) == 2 and widget.heard["load_failed"]
    assert text_of(widget) == changed and widget.is_dirty()
    widget.save()
    assert text_of(open_embed(path)) == changed


def test_text_typed_into_a_sheet_object_counts_as_a_change(sample, open_embed) -> None:
    from atboffice.modules.spreadsheet.models.floating_object import FloatingObject

    widget = open_embed(sample("xlsx"))
    layer = widget._view.object_layer
    layer.model.drawings.append(FloatingObject(id=1, kind="textbox", name="Box"))
    assert layer.start_text_editing(layer.objects[0])
    assert not widget.is_dirty()
    layer._text_editor.setPlainText("typed")
    assert widget.is_dirty()
    widget.load_file(sample("xlsx"))
    assert not layer.is_editing_text and not widget.is_dirty()


def test_styles_written_by_showing_a_slide_do_not_cost_the_redo(sample, open_embed) -> None:
    widget = open_embed(sample("pptx"))
    edit(widget)
    changed = text_of(widget)
    widget.undo()
    widget._deck.slides[0].shapes[0].text.paragraphs[0].runs[0].lang = "fr-FR"
    widget.redo()
    assert text_of(widget) == changed


def test_dirty_is_reported_when_the_history_is_full(sample, open_embed) -> None:
    widget = open_embed(sample("docx"))
    history = widget.undo_service()
    for _ in range(history.stack.undoLimit() + 1):
        history.record("step", lambda: None, lambda: None)
    widget.save()
    assert not widget.is_dirty()
    history.record("step", lambda: None, lambda: None)
    assert widget.is_dirty() and widget.heard["dirty_changed"][-1] is True
