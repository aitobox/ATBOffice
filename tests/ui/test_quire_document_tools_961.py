# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Protect Document, Cover Page, Quick Parts, Signature Line, Translate, Mailings (#961)."""

from __future__ import annotations

import io
import re
import zipfile

import pytest
from PySide6.QtCore import Qt, QUrlQuery
from PySide6.QtGui import QDesktopServices, QGuiApplication, QImage
from PySide6.QtWidgets import QDialog, QInputDialog, QMessageBox

from atboffice.core.settings import get_app_settings
from atboffice.modules.writer.commands.building_blocks import BLOCKS_KEY, building_blocks
from atboffice.modules.writer.dialogs import form_dialogs, translate_dialog
from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.models import protection
from atboffice.modules.writer.models.cover_page import has_cover_page
from atboffice.modules.writer.models.document import (
    Document,
    FieldBeginItem,
    Paragraph,
    Table,
    TextItem,
    plain_text,
    plen,
    reindex,
)
from atboffice.modules.writer.models.mailmerge import MailMergeDataSource, MailMergeEngine
from atboffice.modules.writer.models.merge_rules import (
    Question,
    ask_code,
    evaluate_if,
    if_code,
    parse_question,
    rule_kind,
)
from atboffice.modules.writer.models.position import DocPos, Selection
from atboffice.modules.writer.models.snapshot import snapshot_document
from atboffice.ui.shell import quire_document_tools as tools
from atboffice.ui.shell.quire_window import QuireWindow

ACCEPT, REJECT = QDialog.DialogCode.Accepted, QDialog.DialogCode.Rejected


@pytest.fixture
def quire(qtbot):
    win = QuireWindow()
    qtbot.addWidget(win)
    win.show()
    yield win
    win.set_modified(False)
    win.close()


@pytest.fixture
def quick_parts():
    settings = get_app_settings()
    before = settings.get_value(BLOCKS_KEY, "")
    settings.set_value(BLOCKS_KEY, "")
    yield
    settings.set_value(BLOCKS_KEY, before)


def _canvas(win):
    return win.writer_view.canvas_view


def _fill(win, *texts: str) -> list[Paragraph]:
    canvas = _canvas(win)
    canvas.doc.main.blocks = [Paragraph(runs=[TextItem(t)] if t else []) for t in texts]
    reindex(canvas.doc)
    canvas.refresh_layout()
    paras = list(canvas.doc.main.paras)
    _select(win, paras[0], 0, 0)
    return paras


def _select(win, para: Paragraph, start: int, end: int) -> None:
    ctrl = _canvas(win).controller
    ctrl.pos = DocPos(para.id, end)
    ctrl.selection = Selection(DocPos(para.id, start), ctrl.pos)


def _text(win) -> list[str]:
    return [plain_text(p) for p in _canvas(win).doc.main.paras]


def _part(data: bytes, name: str) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return z.read(name).decode() if name in z.namelist() else ""


def _codes(doc: Document) -> list[str]:
    if not doc.main.paras:
        reindex(doc)
    return [r.instr.strip() for p in doc.main.paras for r in p.runs if r.t == "fb"]


def _entries(menu) -> dict[str, object]:
    return {a.text(): a for a in menu.actions() if not a.isSeparator()}


def _accept(monkeypatch, dialog_type, fill=None) -> list:
    shown = []

    def run(self):
        shown.append(self)
        if fill is not None:
            fill(self)
        return ACCEPT

    monkeypatch.setattr(dialog_type, "exec", run)
    return shown


# -- protection --------------------------------------------------------------------------


def test_protected_document_refuses_every_way_to_edit(quire, qtbot):
    paras = _fill(quire, "one two", "three")
    canvas = _canvas(quire)
    ctrl = canvas.controller
    assert quire.run_command("quire.protect.restrict_editing").ok
    before = snapshot_document(canvas.doc)
    steps = len(canvas.history)
    QGuiApplication.clipboard().setText("clip")

    _select(quire, paras[0], 0, 3)
    canvas.setFocus()
    for key in (Qt.Key.Key_X, Qt.Key.Key_Delete, Qt.Key.Key_Backspace, Qt.Key.Key_Return):
        qtbot.keyClick(canvas, key)
    qtbot.keyClick(canvas, Qt.Key.Key_Tab)
    for edit in (
        canvas.cut,
        canvas.paste,
        lambda: canvas.paste_html("<b>x</b>"),
        lambda: canvas.paste_plain_text("x"),
        lambda: canvas.set_font_family("Arial"),
        lambda: canvas.set_font_size(30),
        lambda: canvas.toggle_character_format("bold"),
        lambda: canvas.set_paragraph_alignment("center"),
        lambda: canvas.insert_table(2, 2),
        lambda: ctrl.insert_text("x"),
        lambda: ctrl.insert_paragraph_break(),
        lambda: ctrl.delete_selection(),
        lambda: canvas.run_undoable(lambda: canvas.doc.main.blocks.clear()),
        lambda: quire.run_command("quire.insert.text", {"text": "x"}),
        lambda: quire.run_command("quire.insert.cover_page"),
        lambda: tools.insert_rule(quire, "next"),
    ):
        edit()
        assert snapshot_document(canvas.doc) == before, edit
    assert len(canvas.history) == steps
    # Reading still works.
    assert quire.run_command("quire.review.translation_text", {"scope": "document"}).ok


def test_agent_is_told_that_the_document_is_protected(quire):
    _fill(quire, "one")
    quire.run_command("quire.protect.mark_final")
    result = quire.run_command("quire.insert.text", {"text": "x"})
    assert not result.ok and result.error.code == "protected"
    assert quire.run_command("quire.protect.mark_final", {"final": False}).ok
    assert quire.run_command("quire.insert.text", {"text": "x"}).ok


def test_protection_can_be_undone_and_switched_off_from_the_menu(quire):
    _fill(quire, "one")
    doc = _canvas(quire).doc
    menu = quire.action_registry.get_action("protectDocument").menu()

    def entry(position: int):
        menu.aboutToShow.emit()
        return menu.actions()[position]

    entry(2).trigger()
    assert protection.is_read_only(doc) and entry(2).isChecked()
    _canvas(quire).undo()
    assert not protection.is_read_only(doc)
    entry(0).trigger()
    assert protection.is_marked_final(doc) and entry(0).isChecked()
    entry(0).trigger()
    assert not protection.is_marked_final(doc)


def test_restriction_is_saved_in_schema_order_and_removed_again(quire):
    _fill(quire, "one")
    doc = _canvas(quire).doc
    quire.run_command("quire.protect.restrict_editing")
    data = write_docx(doc)
    settings = _part(data, "word/settings.xml")
    assert re.search(r'<w:documentProtection w:edit="readOnly" w:enforcement="1"/>', settings)
    assert settings.index("documentProtection") < settings.index("defaultTabStop")

    again = read_docx(data)
    assert protection.is_read_only(again)
    assert _part(write_docx(again), "word/settings.xml") == settings
    protection.set_read_only(again, False)
    assert "documentProtection" not in _part(write_docx(again), "word/settings.xml")


def test_password_protection_of_a_file_is_kept_and_not_changed(quire):
    doc = Document()
    doc.settings["documentProtection"] = {
        "edit": "readOnly",
        "enforcement": "1",
        "hash": "abc=",
        "salt": "def=",
    }
    data = write_docx(doc)
    again = read_docx(data)
    assert protection.has_password(again) and protection.edit_refusal(again) is None
    assert 'w:hash="abc="' in _part(write_docx(again), "word/settings.xml")
    _canvas(quire).set_document(again)
    result = quire.run_command("quire.protect.restrict_editing", {"read_only": False})
    assert not result.ok and protection.has_password(_canvas(quire).doc)


def test_mark_as_final_survives_save_and_open(quire, tmp_path):
    _fill(quire, "one")
    path = tmp_path / "final.docx"
    quire.run_command("quire.protect.mark_final")
    assert quire.save_file(path)
    custom = _part(path.read_bytes(), "docProps/custom.xml")
    assert "_MarkAsFinal" in custom and ">true<" in custom

    _canvas(quire).set_document(Document())
    assert quire.open_file(path)
    assert protection.is_marked_final(_canvas(quire).doc)
    quire.run_command("quire.protect.mark_final", {"final": False})
    assert quire.save_file(path)
    assert "_MarkAsFinal" not in _part(path.read_bytes(), "docProps/custom.xml")


# -- cover page --------------------------------------------------------------------------


@pytest.mark.parametrize("design", ["classic", "sideline", "banded"])
def test_cover_page_goes_on_a_page_of_its_own(quire, design):
    _fill(quire, "Body")
    canvas = _canvas(quire)
    assert tools.insert_cover(quire, design).ok
    assert has_cover_page(canvas.doc)
    assert canvas.pagination.find_para_pages(canvas.doc.main.paras[-1].id) == [1]
    # The title is selected, ready to be typed over.
    assert canvas.controller.get_selected_text() == plain_text(canvas.doc.main.paras[1])
    canvas.undo()
    assert _text(quire) == ["Body"]
    canvas.redo()
    assert has_cover_page(canvas.doc)


def test_cover_page_is_replaced_and_removed_after_reopening(quire):
    _fill(quire, "Body")
    tools.insert_cover(quire, "classic")
    count = len(_text(quire))
    tools.insert_cover(quire, "banded")
    assert len(_text(quire)) == count
    data = write_docx(_canvas(quire).doc)
    assert _part(data, "word/document.xml").count('w:docPartGallery w:val="Cover Pages"') == 1

    _canvas(quire).set_document(read_docx(data))
    menu = tools.cover_menu(quire)()
    remove = menu.actions()[-1]
    assert remove.isEnabled()
    remove.trigger()
    assert _text(quire) == ["Body"]
    assert not tools.cover_menu(quire)().actions()[-1].isEnabled()


# -- quick parts, signature line -----------------------------------------------------------


def test_document_property_is_a_field_with_the_value(quire):
    _fill(quire, "By ")
    meta = quire.get_document_metadata()
    meta.author = "Ann"
    quire.set_document_metadata(meta)
    _select(quire, _canvas(quire).doc.main.paras[0], 3, 3)
    assert tools.insert_property(quire, "author").ok
    assert _text(quire) == ["By Ann"] and _codes(_canvas(quire).doc) == ["AUTHOR"]
    _canvas(quire).update_fields()
    assert _text(quire) == ["By Ann"]


def test_quick_part_is_saved_inserted_and_deleted(quire, quick_parts, monkeypatch):
    paras = _fill(quire, "Kind regards", "")
    _select(quire, paras[0], 0, plen(paras[0]))
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("A & B", True))
    assert tools.save_quick_part(quire).ok
    assert building_blocks() == {"A & B": "Kind regards"}

    _select(quire, paras[1], 0, 0)
    texts, remove = (a.menu() for a in tools.quick_parts_menu(quire)().actions()[1:3])
    texts.actions()[0].trigger()
    assert _text(quire) == ["Kind regards", "Kind regards"]
    remove.actions()[0].trigger()
    assert building_blocks() == {}


def test_quick_part_is_not_replaced_without_asking(quire, quick_parts, monkeypatch):
    paras = _fill(quire, "new")
    get_app_settings().set_value(BLOCKS_KEY, '{"n": "old"}')
    _select(quire, paras[0], 0, 3)
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("n", True))
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.No)
    assert tools.save_quick_part(quire) is None
    assert building_blocks() == {"n": "old"}


def test_damaged_quick_parts_do_not_stop_the_menu(quire, quick_parts):
    get_app_settings().set_value(BLOCKS_KEY, "{broken")
    assert building_blocks() == {}
    assert tools.quick_parts_menu(quire)().actions()


def test_signature_line_has_a_line_and_the_signer(quire, monkeypatch):
    paras = _fill(quire, "Agreed.", "After")
    _select(quire, paras[0], 7, 7)
    _accept(
        monkeypatch,
        form_dialogs.SignatureLineDialog,
        lambda d: (d.edit_signer.setText("Ann"), d.edit_title.setText("CEO")),
    )
    assert tools.insert_signature_line(quire).ok
    table = next(b for b in _canvas(quire).doc.main.blocks if isinstance(b, Table))
    assert _text(quire) == ["Agreed.", "X", "Ann", "CEO", "After"]
    assert table.rows[0].cells[0].tc_pr.borders["bottom"].val == "single"
    again = read_docx(write_docx(_canvas(quire).doc))
    assert any(isinstance(b, Table) for b in again.main.blocks)
    _canvas(quire).undo()
    assert _text(quire) == ["Agreed.", "After"]


# -- translate ---------------------------------------------------------------------------


def test_translation_replaces_the_selection(quire, monkeypatch):
    paras = _fill(quire, "Hello world", "x")
    _select(quire, paras[0], 0, 5)
    opened = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: opened.append(url) or True)

    def fill(dialog):
        assert dialog.source_edit.toPlainText() == "Hello"
        assert dialog.combo_to.currentData() == "zh-CN"
        assert not dialog.btn_insert.isEnabled() and not opened  # nothing is sent unasked
        dialog.open_service()
        dialog.result_edit.setPlainText("你好")

    _accept(monkeypatch, translate_dialog.TranslateDialog, fill)
    assert tools.translate(quire).ok
    assert _text(quire) == ["你好 world", "x"]
    assert QUrlQuery(opened[0]).queryItemValue("text") == "Hello"


def test_translation_of_the_document_goes_to_the_caret(quire, monkeypatch):
    paras = _fill(quire, "你好", "世界")
    _select(quire, paras[1], 2, 2)

    def fill(dialog):
        assert dialog.source_edit.toPlainText() == "你好\n世界"
        assert dialog.combo_to.currentData() == "en"
        dialog.result_edit.setPlainText(" world")

    _accept(monkeypatch, translate_dialog.TranslateDialog, fill)
    tools.translate(quire)
    assert _text(quire) == ["你好", "世界 world"]


def test_text_for_the_web_page_is_encoded_and_long_text_goes_by_clipboard(qtbot, monkeypatch):
    url = translate_dialog.service_url("a&b=1 + 百%\n", "auto", "en")
    query = QUrlQuery(url)
    from PySide6.QtCore import QUrl

    full = QUrl.ComponentFormattingOption.FullyDecoded
    assert query.queryItemValue("text", full) == "a&b=1 + 百%\n"
    assert query.queryItemValue("tl") == "en"

    long_text = "word " * 1000
    dialog = translate_dialog.TranslateDialog(lambda scope: long_text, has_selection=False)
    qtbot.addWidget(dialog)
    opened = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda u: opened.append(u) or True)
    dialog.open_service()
    assert not QUrlQuery(opened[0]).hasQueryItem("text")
    assert QGuiApplication.clipboard().text() == long_text


# -- mail merge --------------------------------------------------------------------------


def _source() -> MailMergeDataSource:
    return MailMergeDataSource(
        fields=["Who", "Town", "Age"],
        rows=[["Ann", "Paris", "9"], ["Bob", "Rome", "30"], ["Cem", "Paris", "41"]],
    )


@pytest.mark.parametrize(
    ("operator", "value", "town", "expected"),
    [
        ("=", "Paris", "Paris", "yes"),
        ("=", "Par*", "Paris", "yes"),
        ("<>", "Paris", "Rome", "yes"),
        ("<", "10", "9", "yes"),  # numbers, not text
        (">=", "10", "9", "no"),
        ("=", "", "", "yes"),
    ],
)
def test_if_rule_compares(operator, value, town, expected):
    code = if_code("Town", operator, value, "yes", "no")
    assert rule_kind(code) == "IF"
    assert evaluate_if(code, lambda c: town if c == "MERGEFIELD Town" else "?") == expected


def test_rule_codes_quote_their_texts():
    code = if_code("First Name", "=", 'a"b\\', 'say "hi"', "")
    assert evaluate_if(code, lambda c: 'a"b\\') == 'say "hi"'
    question = Question("who", 'Name "it"?', "C:\\x")
    assert parse_question(ask_code(question)) == question


def test_if_that_is_not_a_merge_rule_keeps_its_result():
    assert rule_kind('IF 1 = 1 "a" "b"') == ""
    assert rule_kind("IFX") == rule_kind("PAGE") == ""


def _merged(doc: Document, engine: MailMergeEngine) -> list[str]:
    reindex(doc)
    merged = engine.build_merged_document(doc)
    assert merged is not None
    return [plain_text(p) for p in merged.main.paras]


def _field(code: str) -> list:
    from atboffice.modules.writer.commands.insert import field_items
    from atboffice.modules.writer.models.properties import RunProperties

    return field_items(code, "?", RunProperties())


def test_rules_decide_when_merging():
    doc = Document()
    doc.main.blocks = [
        Paragraph(
            runs=[
                *_field("MERGEFIELD Who"),
                TextItem(" "),
                *_field(if_code("Town", "=", "Paris", "FR", "IT")),
                TextItem(" "),
                *_field(ask_code(Question("d", "Date?", "today"))),
                *_field("REF d"),
            ]
        )
    ]
    engine = MailMergeEngine(_source())
    assert _merged(doc, engine) == ["Ann FR today", "Bob IT today", "Cem FR today"]
    engine.answers = {"d": "Monday"}
    assert _merged(doc, engine)[0] == "Ann FR Monday"


def test_next_record_rule_puts_several_records_in_one_letter():
    doc = Document()
    who = lambda: _field("MERGEFIELD Who")  # noqa: E731
    doc.main.blocks = [Paragraph(runs=[*who(), TextItem("+"), *_field("NEXT"), *who()])]
    assert _merged(doc, MailMergeEngine(_source())) == ["Ann+Bob", "Cem+"]


def test_excluded_recipients_are_left_out_of_the_merge():
    doc = Document()
    doc.main.blocks = [Paragraph(runs=[*_field("MERGEFIELD Who"), *_field("MERGEREC")])]
    source = _source()
    source.included = {1, 2}
    assert _merged(doc, MailMergeEngine(source)) == ["Bob2", "Cem3"]


def test_if_rule_is_a_nested_field_in_the_file():
    code = if_code("Town", "=", "Paris", "yes", "no")
    doc = Document()
    doc.main.blocks = [Paragraph(runs=_field(code))]
    data = write_docx(doc)
    xml = _part(data, "word/document.xml")
    assert re.findall(r'fldCharType="(\w+)"', xml) == ["begin", "begin", "end", "separate", "end"]
    assert "{" not in re.sub(r"<[^>]*>", "", xml)
    again = read_docx(data)
    assert _codes(again) == [code]
    assert write_docx(read_docx(write_docx(again))) and _codes(read_docx(write_docx(again))) == [
        code
    ]


def test_rule_menu_inserts_what_the_dialogs_say(quire, monkeypatch):
    _fill(quire, "")
    quire.writer_view.mailmerge_engine.set_data_source(_source())
    shown = _accept(
        monkeypatch,
        form_dialogs.IfRuleDialog,
        lambda d: (d.combo_field.setCurrentIndex(1), d.edit_value.setText("Paris")),
    )
    actions = tools.rules_menu(quire)().actions()
    actions[1].trigger()
    assert [shown[0].combo_field.itemText(i) for i in range(3)] == ["Who", "Town", "Age"]
    _accept(
        monkeypatch,
        form_dialogs.AskRuleDialog,
        lambda d: (d.edit_bookmark.setText("d"), d.edit_prompt.setText("Date?")),
    )
    actions[0].trigger()
    actions[2].trigger()
    codes = _codes(_canvas(quire).doc)
    assert codes[0] == 'IF { MERGEFIELD Town } = "Paris" "" ""'
    assert {"REF d", "NEXT"} < set(codes) and any(c.startswith("ASK d") for c in codes)


def test_ask_wants_a_valid_bookmark_name(quire):
    _fill(quire, "")
    for name in ("", "1st", "two words", "x" * 41):
        result = quire.run_command(
            "quire.mailings.insert_rule", {"kind": "ask", "bookmark": name, "prompt": "?"}
        )
        assert not result.ok
    assert _codes(_canvas(quire).doc) == []


def test_merge_asks_first_and_stops_when_cancelled(quire, monkeypatch):
    _canvas(quire).doc.main.blocks = [
        Paragraph(runs=[*_field(ask_code(Question("d", "Date?", "x"))), *_field("REF d")])
    ]
    reindex(_canvas(quire).doc)
    engine = quire.writer_view.mailmerge_engine
    engine.set_data_source(_source())
    asked = []
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: asked.append(a[2]) or ("M", True))
    assert tools.ask_merge_questions(quire)
    assert asked == ["Date?"] and engine.answers == {"d": "M"}
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("", False))
    assert not tools.ask_merge_questions(quire)
    assert engine.answers == {"d": "M"}


def test_match_fields_feeds_the_address_block(quire, monkeypatch):
    engine = quire.writer_view.mailmerge_engine
    assert tools.match_fields(quire) is None  # no data source yet
    engine.set_data_source(_source())
    assert engine.value("First Name") == ""

    def fill(dialog):
        for name, column in (("First Name", "Who"), ("City", "Town")):
            combo = dialog.combos[name]
            combo.setCurrentIndex(combo.findData(column))

    _accept(monkeypatch, form_dialogs.MatchFieldsDialog, fill)
    assert tools.match_fields(quire).ok
    assert engine.evaluate_merge_instruction("ADDRESSBLOCK", 1) == "Bob\nRome"
    assert engine.value("Who") == "Ann"
    result = quire.run_command("quire.mailings.match_fields", {"mapping": {"City": "Nowhere"}})
    assert not result.ok


def test_find_recipient_goes_round_and_shows_the_record(quire, monkeypatch):
    engine = quire.writer_view.mailmerge_engine
    engine.set_data_source(_source())
    _accept(monkeypatch, form_dialogs.FindRecipientDialog, lambda d: d.edit_text.setText("PARIS"))
    records = [tools.find_recipient(quire).data["record"] for _ in range(3)]
    assert records == [3, 1, 3]
    find = "quire.mailings.find_recipient"
    assert not quire.run_command(find, {"text": "Paris", "field": "Who"}).data["found"]
    assert engine.current_record == 2


def test_highlight_shades_merge_fields_and_only_them(quire):
    canvas = _canvas(quire)
    canvas.doc.main.blocks = [Paragraph(runs=[TextItem("Dear "), *_field("MERGEFIELD Who")])]
    reindex(canvas.doc)
    canvas.refresh_layout()

    def grey() -> int:
        image: QImage = canvas.viewport().grab().toImage()
        return sum(
            image.pixelColor(x, y).name() == "#c8c8c8"
            for x in range(0, image.width(), 2)
            for y in range(0, min(300, image.height()), 2)
        )

    base = grey()
    quire.set_modified(False)
    action = quire.action_registry.get_action("mmHighlight")
    action.trigger()
    quire._sync_toolbar_states()
    assert action.isChecked() and grey() > base
    assert not quire.isWindowModified()
    action.trigger()
    assert grey() == base
    assert isinstance(canvas.doc.main.blocks[0].runs[1], FieldBeginItem)


# -- dialogs and ribbon --------------------------------------------------------------------


def test_forms_wait_for_what_they_need(qtbot):
    from PySide6.QtWidgets import QDialogButtonBox

    dialog = form_dialogs.AskRuleDialog()
    qtbot.addWidget(dialog)
    ok = dialog.button_box.button(QDialogButtonBox.StandardButton.Ok)
    assert not ok.isEnabled()
    dialog.edit_bookmark.setText("d")
    dialog.edit_prompt.setText("?")
    assert ok.isEnabled()


def test_ribbon_has_the_commands(quire):
    from atboffice.ui.shell.quire_ribbon import build_quire_ribbon_spec

    spec = build_quire_ribbon_spec(quire)

    def commands(tab_id: str) -> set[str]:
        tab = next(t for t in spec.tabs if t.tab_id == tab_id)
        return {i if isinstance(i, str) else i.cmd for group in tab.groups for i in group.items}

    assert {"coverPage", "quickParts", "signatureLine"} <= commands("insert")
    assert {"mmHighlight", "mmRules", "mmMatchFields", "mmFindRecipient"} <= commands("mailings")
    assert "translate" in commands("review")
    assert "protectDocument" in spec.file_actions
