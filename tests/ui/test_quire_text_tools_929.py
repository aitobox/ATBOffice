# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Phonetic Guide, Asian Layout, Chinese Conversion, Compare and text effects in Quire (#929)."""

from __future__ import annotations

import io

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QColorDialog, QDialog, QMessageBox

from atboffice.core.i18n import load_locale
from atboffice.modules.writer.commands.object_format import shape_paragraphs
from atboffice.modules.writer.commands.objects import anchored_objects
from atboffice.modules.writer.dialogs import asian_layout as dialogs
from atboffice.modules.writer.dialogs.compare_documents import CompareDocumentsDialog
from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.models import text_effects as fx
from atboffice.modules.writer.models.document import (
    Document,
    Paragraph,
    RubyItem,
    Story,
    TextItem,
    plain_text,
    reindex,
)
from atboffice.modules.writer.models.position import DocPos, Selection
from atboffice.modules.writer.models.properties import RunProperties
from atboffice.ui.dialogs.chinese_conversion_dialog import ChineseConversionDialog
from atboffice.ui.dialogs.text_effects_dialog import TextEffectsDialog, TextLook
from atboffice.ui.shell import quire_text_tools as tools
from atboffice.ui.shell.quire_ribbon import build_quire_ribbon_spec
from atboffice.ui.shell.quire_window import QuireWindow

#: Word 2010's label -> action, as the UI audit compares them.
CONTROLS = {
    ("ribbon", "开始", "拼音指南..."): "phoneticGuide",
    ("ribbon", "开始", "带圈字符..."): "encloseCharacters",
    ("ribbon", "开始", "中文版式"): "asianLayout",
    ("ribbon", "审阅", "繁转简"): "toSimplified",
    ("ribbon", "审阅", "简转繁"): "toTraditional",
    ("ribbon", "审阅", "简繁转换..."): "convertChinese",
    ("ribbon", "审阅", "比较"): "compareDocuments",
    ("contextual", "绘图工具 / 格式", "文本填充"): "textFill",
    ("contextual", "绘图工具 / 格式", "文本轮廓"): "textOutline",
    ("contextual", "绘图工具 / 格式", "设置文字效果格式..."): "formatTextEffects",
}
ACCEPTED = QDialog.DialogCode.Accepted


@pytest.fixture
def quire(qtbot):
    load_locale("zh-CN")
    win = QuireWindow()
    qtbot.addWidget(win)
    win.show()
    yield win
    win.set_modified(False)
    win.close()
    load_locale("zh-CN")


def _canvas(win):
    return win.writer_view.canvas_view


def _set_text(win, text: str, start: int = 0, end: int | None = None) -> None:
    canvas = _canvas(win)
    doc = Document()
    doc.main.blocks = [Paragraph(runs=[TextItem(text)])]
    canvas.set_document(doc)
    para = canvas.doc.main.blocks[0]
    last = DocPos(para.id, len(text) if end is None else end)
    canvas.controller.selection = Selection(DocPos(para.id, start), last)
    canvas.controller.pos = last


def _para(win) -> Paragraph:
    return _canvas(win).doc.main.blocks[0]


def _shape(win, text: str = "Hello"):
    canvas = _canvas(win)
    canvas.insert_shape("rect", 0, (100.0, 200.0, 160.0, 60.0))
    item = next(i for _p, i in anchored_objects(canvas.doc))
    item.story = Story(blocks=[Paragraph(runs=[TextItem(text)])])
    reindex(canvas.doc)
    canvas._select_many([(0, item)])
    return item


def _props(win) -> RunProperties:
    item = next(i for _p, i in anchored_objects(_canvas(win).doc))
    return shape_paragraphs(item)[0].runs[0].r_pr


def _pick(menu, label: str) -> None:
    next(a for a in menu.actions() if a.text() == label).trigger()


def _answer(monkeypatch, cls: type, fill=lambda dialog: None) -> list:
    shown: list = []

    def run(self) -> QDialog.DialogCode:
        shown.append(self)
        fill(self)
        return ACCEPTED

    monkeypatch.setattr(cls, "exec", run)
    return shown


def test_controls_are_found_on_the_ribbon_by_the_audit(quire) -> None:
    from scripts.office_diff.diff_msoffice_ui import match_control
    from scripts.office_diff.extract_atboffice_ui import (
        extract_action_registry,
        extract_ribbon_tree,
    )

    live = {
        "action_registry": extract_action_registry(quire),
        "ribbon": extract_ribbon_tree(quire, build_quire_ribbon_spec(quire)),
    }
    for (section, tab, label), action_id in CONTROLS.items():
        row = match_control(
            app="word", section=section, tab=tab, group="", control_name=label, atb_data=live
        )
        assert (row["status"], row["matched_action_id"]) == ("MATCH", action_id), label


def test_classic_menus_have_the_commands(quire) -> None:
    menus = quire.menu_bar.menu_map
    reg = quire.action_registry
    for menu, ids in {
        "format": ("phoneticGuide", "encloseCharacters", "combineCharacters", "twoLinesInOne"),
        "tools": ("convertChinese", "compareDocuments"),
    }.items():
        for aid in ids:
            assert reg.get_action(aid) in menus[menu].actions(), aid


def test_menu_of_asian_layout(quire) -> None:
    labels = [a.text() for a in tools.asian_layout_menu(quire)().actions()]
    assert labels == ["合并字符...", "双行合一...", "调整宽度..."]


# -- text dialogs --------------------------------------------------------------------------


def test_phonetic_guide_dialog(quire, monkeypatch) -> None:
    _set_text(quire, "学拼音", 1)

    def fill(dialog) -> None:
        assert dialog.guides() == [["拼", ""], ["音", ""]]
        dialog.group()
        dialog.table.item(0, 1).setText("pīn yīn")
        dialog.mono()

    _answer(monkeypatch, dialogs.PhoneticGuideDialog, fill)
    quire.action_registry.get_action("phoneticGuide").trigger()
    found = [(r.base, r.rt) for r in _para(quire).runs if isinstance(r, RubyItem)]
    assert found == [("拼", "pīn"), ("音", "yīn")]
    # The new guides stay selected, and the dialog shows them again.
    shown = _answer(monkeypatch, dialogs.PhoneticGuideDialog, lambda d: d.clear_readings())
    tools.phonetic_guide(quire)
    assert shown[0].guides() == [["拼", ""], ["音", ""]]
    assert [r.t for r in _para(quire).runs] == ["text"]


def test_enclose_dialog_edits_and_removes(quire, monkeypatch) -> None:
    _set_text(quire, "甲乙", 1)
    _answer(monkeypatch, dialogs.EncloseDialog, lambda d: d.combo_shape.setCurrentIndex(1))
    tools.enclose_characters(quire)
    assert _para(quire).runs[1].layout().first.text == "□"

    def remove(dialog) -> None:
        assert dialog.btn_remove.isVisibleTo(dialog)
        assert dialog.combo_shape.currentData() == "square"
        dialog.btn_remove.click()

    _answer(monkeypatch, dialogs.EncloseDialog, remove)
    tools.enclose_characters(quire)
    assert [r.t for r in _para(quire).runs] == ["text"]
    quire.writer_view.canvas_view.undo()
    assert [r.t for r in _para(quire).runs] == ["text", "eq"]


def test_enclose_dialog_accepts_only_what_fits(qtbot) -> None:
    dialog = dialogs.EncloseDialog()
    qtbot.addWidget(dialog)
    ok = dialog.buttons.button(dialog.buttons.StandardButton.Ok)
    for text, fits in {"": False, "甲": True, "甲乙": False, "12": True, ",": False}.items():
        dialog.edit_text.setText(text)
        assert ok.isEnabled() is fits, text


def test_remove_is_offered_only_for_text_with_the_layout(qtbot) -> None:
    for dialog, offered in (
        (dialogs.PhoneticGuideDialog([("拼", "")], 6.0), False),
        (dialogs.EncloseDialog("甲"), False),
        (dialogs.TwoLinesDialog("双行"), False),
        (dialogs.TwoLinesDialog("双行", editing=True), True),
        (dialogs.FitTextDialog(40.0), False),
        (dialogs.FitTextDialog(40.0, 60.0), True),
    ):
        qtbot.addWidget(dialog)
        dialog.show()
        assert dialog.btn_remove.isVisible() is offered, type(dialog).__name__


def test_layout_dialogs_run_their_commands(quire, monkeypatch) -> None:
    _set_text(quire, "双行合一")
    _answer(monkeypatch, dialogs.TwoLinesDialog, lambda d: d.check_brackets.setChecked(True))
    tools.two_lines_in_one(quire)
    assert _para(quire).runs[0].r_pr.ea_layout["combineBrackets"] == "round"
    _answer(monkeypatch, dialogs.FitTextDialog, lambda d: d.spin_width.setValue(90.0))
    tools.fit_text(quire)
    assert _para(quire).runs[0].r_pr.fit_text["val"] == "1800"
    assert _para(quire).runs[0].r_pr.ea_layout is None
    _answer(monkeypatch, dialogs.CombineCharactersDialog)
    tools.combine_characters(quire)
    assert _para(quire).runs[0].layout().kind == "combine"


def test_text_commands_ask_for_a_selection(quire, monkeypatch) -> None:
    _set_text(quire, "文字", 1, 1)
    shown = _answer(monkeypatch, dialogs.PhoneticGuideDialog)
    for run in (tools.phonetic_guide, tools.combine_characters, tools.fit_text):
        assert run(quire) is None
        assert quire.statusBar().currentMessage() == "请先在一个段落中选择文字"
    assert not shown


# -- Chinese conversion ------------------------------------------------------------------------


def test_conversion_buttons_and_dialog(quire, monkeypatch) -> None:
    _set_text(quire, "汉字汉字", 0, 2)
    quire.action_registry.get_action("toTraditional").trigger()
    assert plain_text(_para(quire)) == "漢字汉字"
    shown = _answer(monkeypatch, ChineseConversionDialog, lambda d: d.check_all.setChecked(True))
    quire.action_registry.get_action("convertChinese").trigger()
    assert shown[0].check_all.isEnabled()
    assert plain_text(_para(quire)) == "汉字汉字"
    quire.writer_view.canvas_view.undo()
    assert plain_text(_para(quire)) == "漢字汉字"


# -- Compare --------------------------------------------------------------------------------------


def _file(path, *lines: str) -> str:
    doc = Document()
    doc.main.blocks = [Paragraph(runs=[TextItem(t)]) for t in lines]
    path.write_bytes(write_docx(doc))
    return str(path)


def test_compare_opens_the_result_in_a_new_window(quire, qtbot, monkeypatch, tmp_path) -> None:
    old, new = _file(tmp_path / "old.docx", "one two"), _file(tmp_path / "new.docx", "one three")
    before = (tmp_path / "new.docx").read_bytes()

    def fill(dialog) -> None:
        ok = dialog.buttons.button(dialog.buttons.StandardButton.Ok)
        assert not ok.isEnabled()
        dialog.edit_original.setText(old)
        dialog.edit_revised.setText(new)
        dialog.edit_author.setText("Li")
        assert ok.isEnabled()

    _answer(monkeypatch, CompareDocumentsDialog, fill)
    result = tools.compare_documents(quire)
    qtbot.addWidget(result)
    runs = result.writer_view.canvas_view.doc.main.blocks[0].runs
    assert [(r.text, bool(r.r_pr.ins), bool(r.r_pr.del_rev)) for r in runs] == [
        ("one ", False, False),
        ("two", False, True),
        ("three", True, False),
    ]
    assert runs[1].r_pr.del_rev.author == "Li"
    # The result is a new document: saving it cannot overwrite either version.
    assert result.current_file_path is None and result.isWindowModified()
    assert (tmp_path / "new.docx").read_bytes() == before
    result.set_modified(False)
    result.close()


def test_compare_reports_a_file_it_cannot_read(quire, monkeypatch, tmp_path) -> None:
    bad = tmp_path / "bad.docx"
    bad.write_bytes(b"PK not a document")
    warned: list[str] = []
    monkeypatch.setattr(QMessageBox, "warning", lambda _p, _t, text, *a: warned.append(text))
    good = _file(tmp_path / "good.docx", "text")
    assert tools.show_comparison(quire, str(bad), good) is None
    assert len(warned) == 1


# -- text of shapes ------------------------------------------------------------------------------


def test_text_fill_and_outline_of_a_shape(quire, monkeypatch) -> None:
    _shape(quire)
    _pick(tools.text_fill_menu(quire)(), "红色")
    assert _props(quire).color == "C00000"
    _pick(tools.text_outline_menu(quire)(), "蓝色")
    assert fx.text_effects(_props(quire).w14)["line"]["color"] == "#0070C0"
    weights = next(a.menu() for a in tools.text_outline_menu(quire)().actions() if a.menu())
    _pick(weights, "1.5 磅")
    line = fx.text_effects(_props(quire).w14)["line"]
    assert (line["color"], line["width"]) == ("#0070C0", 1.5)

    back = read_docx(io.BytesIO(write_docx(_canvas(quire).doc)))
    item = next(i for _p, i in anchored_objects(back))
    r_pr = shape_paragraphs(item)[0].runs[0].r_pr
    assert fx.text_effects(r_pr.w14)["line"] == line
    assert r_pr.color.lstrip("#") == "C00000"

    _pick(tools.text_outline_menu(quire)(), "无轮廓")
    assert _props(quire).w14 is None
    quire.writer_view.canvas_view.undo()
    assert fx.text_effects(_props(quire).w14)["line"] == line
    monkeypatch.setattr(QColorDialog, "getColor", lambda *a, **k: QColor("#123456"))
    _pick(tools.text_fill_menu(quire)(), "其他颜色(&M)...")
    assert _props(quire).color == "123456"


def test_text_effects_dialog_changes_only_what_was_changed(quire, monkeypatch) -> None:
    item = _shape(quire)
    ligatures = f'<w14:ligatures xmlns:w14="{fx.NS_W14}" w14:val="all"/>'
    own_glow = fx.glow_xml({"rad": 3.0, "color": "#123456", "alpha": 0.5})
    shape_paragraphs(item)[0].runs[0].r_pr.w14 = {"ligatures": ligatures, "glow": own_glow}
    _answer(monkeypatch, TextEffectsDialog, lambda d: d.check_reflection.setChecked(True))
    quire.action_registry.get_action("formatTextEffects").trigger()
    assert set(_props(quire).w14) == {"ligatures", "glow", "reflection"}
    assert _props(quire).w14["glow"] == own_glow

    def shadow(dialog) -> None:
        assert dialog.look == TextLook(effect=None, reflection=True)
        dialog.combo_effect.setCurrentIndex(dialog.combo_effect.findData("shadow_bottom"))
        dialog.check_reflection.setChecked(False)

    _answer(monkeypatch, TextEffectsDialog, shadow)
    tools.format_text_effects(quire)
    assert set(_props(quire).w14) == {"ligatures", "shadow"}
    steps = quire.ensure_session().history.stack.count()
    _answer(monkeypatch, TextEffectsDialog)
    assert tools.format_text_effects(quire) is None
    assert quire.ensure_session().history.stack.count() == steps


def test_text_tools_ask_for_a_shape_with_text(quire) -> None:
    quire.show_status_message("")
    assert tools.format_text_effects(quire) is None
    assert quire.statusBar().currentMessage() == "请先选择含有文字的形状"


def _painted(view, r_pr: RunProperties) -> QImage:
    doc = Document()
    doc.main.blocks = [Paragraph(runs=[TextItem("HHH", r_pr)])]
    view.set_document(doc)
    page = view.pagination.pages[0]
    image = QImage(700, 200, QImage.Format.Format_RGB32)
    image.fill(0xFFFFFFFF)
    painter = QPainter(image)
    view._paint_page_content(painter, QRectF(0, 0, 700, 900), page)
    painter.end()
    return image


def _colours(image: QImage) -> set[str]:
    return {
        image.pixelColor(x, y).name() for x in range(image.width()) for y in range(image.height())
    }


def test_effects_are_painted(quire) -> None:
    view = _canvas(quire)
    plain = _painted(view, RunProperties(sz=40.0, color="000000"))
    outline = {"textOutline": fx.outline_xml("#FF0000", 2.0)}
    outlined = _painted(view, RunProperties(sz=40.0, color="000000", w14=outline))
    assert "#ff0000" in _colours(outlined) and "#ff0000" not in _colours(plain)
    reflection = {"reflection": fx.reflection_xml()}
    mirrored = _painted(view, RunProperties(sz=40.0, color="000000", w14=reflection))
    below = [
        y for y in range(200) if any(mirrored.pixel(x, y) != plain.pixel(x, y) for x in range(700))
    ]
    inked = [y for y in range(200) if any(plain.pixel(x, y) != 0xFFFFFFFF for x in range(700))]
    assert max(below) > max(inked)


# -- languages and layout ------------------------------------------------------------------------


@pytest.mark.parametrize("locale", ["zh-CN", "en", "de", "ru", "ja"])
def test_dialogs_fit_their_texts(qtbot, locale: str) -> None:
    load_locale(locale)
    made = [
        dialogs.PhoneticGuideDialog([("拼", "pīn")], 6.0),
        dialogs.EncloseDialog("甲", editing=True),
        dialogs.CombineCharactersDialog("合并", editing=True),
        dialogs.TwoLinesDialog("双行合一", editing=True),
        dialogs.FitTextDialog(40.0, 60.0),
        ChineseConversionDialog(True),
        CompareDocumentsDialog("", "", ""),
        TextEffectsDialog(TextLook()),
    ]
    for dialog in made:
        qtbot.addWidget(dialog)
        dialog.show()
        assert dialog.windowTitle()
        assert dialog.width() >= dialog.minimumSizeHint().width()
        assert dialog.height() >= dialog.minimumSizeHint().height()
    load_locale("en")
    for dialog in made:
        dialog.retranslate_ui()
        assert not any("\u4e00" <= c <= "\u9fff" for c in dialog.windowTitle())
    load_locale("zh-CN")
