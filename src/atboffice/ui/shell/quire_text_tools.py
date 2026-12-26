# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Quire's Phonetic Guide, Asian Layout, Chinese Conversion, Compare and text effects (#929).

Every change runs a ``quire.*`` command, so it is one undo step and an agent can make it.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QDialog, QMenu, QMessageBox

from atboffice.control.commands import CommandError
from atboffice.core.i18n import safe_tr
from atboffice.drawing.object_styles import effect_of
from atboffice.modules.writer.commands import asian_text
from atboffice.modules.writer.commands.object_format import shape_paragraphs
from atboffice.modules.writer.models.asian_layout import ENCLOSURES, EqItem, in_two_lines
from atboffice.modules.writer.models.document import RubyItem, TextItem, slice_runs
from atboffice.modules.writer.models.drawing import ShapeItem
from atboffice.modules.writer.models.text_effects import OUTLINE_WIDTH, text_effects
from atboffice.ui.components import object_menus
from atboffice.ui.components.object_menus import NONE
from atboffice.ui.dialogs.text_effects_dialog import TextEffectsDialog, TextLook
from atboffice.ui.shell.quire_layout_tools import popup, register, selected_objects

if TYPE_CHECKING:
    from atboffice.ui.shell.quire_window import QuireWindow

logger = logging.getLogger(__name__)


# -- the selected text -----------------------------------------------------------------------


def _status(window: QuireWindow, text: str) -> None:
    window.statusBar().showMessage(text, 5000)


def _selection(window: QuireWindow) -> tuple[str, list[Any]] | None:
    """The selected text and its run items; None, with a hint, when it cannot be laid out."""
    session = window.ensure_session()
    if session is None:
        return None
    start, end = session.selection.ordered_range(session.document)
    try:
        chars = asian_text.selected_characters(session, start, end)
    except CommandError:
        _status(window, safe_tr("请先在一个段落中选择文字"))
        return None
    para = session.paragraph(start.para_id)
    return "".join(c for c, _r_pr in chars), slice_runs(para, start.offset, end.offset)


def _ask(window: QuireWindow, dialog: QDialog, command: str) -> Any:
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return None
    return window.run_command(command, dialog.values())  # type: ignore[attr-defined]


def phonetic_guide(window: QuireWindow) -> Any:
    from atboffice.modules.writer.dialogs.asian_layout import PhoneticGuideDialog

    found = _selection(window)
    if found is None:
        return None
    text, items = found
    guides: list[tuple[str, str]] = []
    alignment, size = "distributeSpace", None
    for item in items:
        if isinstance(item, RubyItem):
            guides.append((item.base, item.rt))
            alignment = item.pr.get("rubyAlign", alignment)
            size = size or float(item.pr.get("hps") or 0) / 2.0
        elif isinstance(item, EqItem):
            eq = item.layout()
            if eq is not None and eq.kind == "phonetic":
                guides.append((eq.second.text, eq.first.text))
                alignment, size = eq.align, size or eq.size
            else:
                guides.append((item.shown(), ""))
        elif isinstance(item, TextItem) and item.r_pr.del_rev is None:
            guides += [(c, "") for c in item.text]
    if size is None:
        size = max(1.0, round(window_font_size(window)) / 2.0)
    if len(text) > asian_text.MAX_GUIDED:
        _status(window, safe_tr("所选文字过长"))
        return None
    return _ask(
        window,
        PhoneticGuideDialog(guides, size, alignment, window),
        "quire.text.phonetic_guide",
    )


def window_font_size(window: QuireWindow) -> float:
    """The size of the text at the start of the selection, styles included."""
    from atboffice.modules.writer.models.styles import resolve_r_props_readonly

    session = window.ensure_session()
    start, _end = session.selection.ordered_range(session.document)
    para = session.paragraph(start.para_id)
    items = [i for i in slice_runs(para, start.offset, start.offset + 1) if i.t == "text"]
    if not items:
        return 12.0
    return float(resolve_r_props_readonly(session.document, para, items[0]).sz)


def enclose_characters(window: QuireWindow) -> Any:
    from atboffice.modules.writer.dialogs.asian_layout import EncloseDialog

    text, shape, editing = "", "circle", False
    if window.writer_view.canvas_view.controller.selection.is_collapsed:
        items = []
    else:
        found = _selection(window)
        if found is None:
            return None
        text, items = found
    for item in items:
        eq = item.layout() if isinstance(item, EqItem) else None
        if eq is not None and eq.kind == "enclose":
            shape = next(k for k, v in ENCLOSURES.items() if v == eq.first.text)
            editing = True
    dialog = EncloseDialog(text[:2], shape, editing=editing, parent=window)
    return _ask(window, dialog, "quire.text.enclose")


def combine_characters(window: QuireWindow) -> Any:
    from atboffice.modules.writer.dialogs.asian_layout import CombineCharactersDialog

    found = _selection(window)
    if found is None:
        return None
    text, items = found
    layouts = [i.layout() for i in items if isinstance(i, EqItem)]
    editing = any(eq is not None and eq.kind == "combine" for eq in layouts)
    dialog = CombineCharactersDialog(text, editing=editing, parent=window)
    return _ask(window, dialog, "quire.text.combine_characters")


def two_lines_in_one(window: QuireWindow) -> Any:
    from atboffice.modules.writer.dialogs.asian_layout import TwoLinesDialog

    found = _selection(window)
    if found is None:
        return None
    text, items = found
    now = next((i.r_pr.ea_layout for i in items if in_two_lines(i.r_pr)), None)
    brackets = (now or {}).get("combineBrackets", "none")
    dialog = TwoLinesDialog(text, brackets, editing=now is not None, parent=window)
    return _ask(window, dialog, "quire.text.two_lines_in_one")


def fit_text(window: QuireWindow) -> Any:
    from atboffice.modules.writer.dialogs.asian_layout import FitTextDialog

    found = _selection(window)
    if found is None:
        return None
    _text, items = found
    session = window.ensure_session()
    natural = asian_text.text_width(session, *session.selection.ordered_range(session.document))
    now = next((i.r_pr.fit_text for i in items if i.r_pr.fit_text), None)
    width = float(now.get("val") or 0) / 20.0 if now else None
    return _ask(window, FitTextDialog(natural, width, window), "quire.text.fit_width")


def asian_layout_menu(window: QuireWindow) -> Callable[[], QMenu]:
    ids = ("combineCharacters", "twoLinesInOne", "fitTextWidth")
    return lambda: object_menus.action_menu(window, window.action_registry, ids)


# -- Chinese conversion ------------------------------------------------------------------------


def _convert(window: QuireWindow, params: dict[str, Any]) -> Any:
    result = window.run_command("quire.text.convert_chinese", params)
    if result is not None and result.ok:
        _status(window, safe_tr("已转换 {0} 处文字", result.data["changed"]))
    return result


def convert_chinese(window: QuireWindow, to: str) -> Any:
    """Convert the selection, or the whole document when nothing is selected."""
    collapsed = window.writer_view.canvas_view.controller.selection.is_collapsed
    return _convert(window, {"to": to, "everything": collapsed})


def convert_chinese_dialog(window: QuireWindow) -> Any:
    from atboffice.ui.dialogs.chinese_conversion_dialog import ChineseConversionDialog

    collapsed = window.writer_view.canvas_view.controller.selection.is_collapsed
    dialog = ChineseConversionDialog(not collapsed, window)
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return None
    return _convert(window, dialog.values())


# -- Compare -------------------------------------------------------------------------------------


def compare_documents(window: QuireWindow) -> QuireWindow | None:
    """Ask for two versions and show the differences as tracked changes in a new window."""
    from atboffice.modules.writer.dialogs.compare_documents import CompareDocumentsDialog

    dialog = CompareDocumentsDialog(
        str(window.current_file_path or ""),
        window.writer_view.canvas_view.controller.revision_author,
        window.get_file_filter(),
        window,
    )
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return None
    return show_comparison(window, *dialog.paths(), dialog.author())


def show_comparison(
    window: QuireWindow, original: str, revised: str, author: str = ""
) -> QuireWindow | None:
    from atboffice.core.window_manager import WindowManager
    from atboffice.modules.writer.io.adapters import read_document

    try:
        newer = read_document(revised).model
        read_document(original)  # before a window opens for nothing
    except Exception as exc:
        logger.exception("Could not read the documents to compare")
        QMessageBox.warning(window, safe_tr("比较"), safe_tr("无法比较文档: {0}", str(exc)))
        return None
    result_window: QuireWindow = WindowManager.get_instance().open_quire()  # type: ignore[assignment]
    result_window.writer_view.canvas_view.set_document(newer)
    QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
    try:
        result = result_window.run_command(
            "quire.review.compare", {"original": str(Path(original)), "author": author}
        )
    finally:
        QApplication.restoreOverrideCursor()
    result_window.set_modified(True)
    if result is not None and result.ok:
        found = result.data
        places = found["inserted"] + found["deleted"]
        if found["unmarked"]:
            text = safe_tr("找到 {0} 处更改，另有 {1} 处无法标记", places, found["unmarked"])
        elif places:
            text = safe_tr("找到 {0} 处更改", places)
        else:
            text = safe_tr("两个文档的文字没有差异")
        _status(result_window, text)
    return result_window


# -- text of shapes -------------------------------------------------------------------------------


def _text_shapes(window: QuireWindow) -> list[ShapeItem]:
    chosen = window.writer_view.canvas_view.selected_floats()
    return [i for i in chosen if isinstance(i, ShapeItem) and shape_paragraphs(i)]


def _style_text(window: QuireWindow, **values: Any) -> Any:
    if not _text_shapes(window):
        window.show_status_message(safe_tr("请先选择含有文字的形状"))
        return None
    return window.run_command("quire.object.style", {"objects": selected_objects(window), **values})


def _first_run(window: QuireWindow) -> Any:
    runs = (r for i in _text_shapes(window) for p in shape_paragraphs(i) for r in p.runs)
    return next((r for r in runs if r.t == "text"), None)


def _look(window: QuireWindow) -> tuple[str | None, TextLook]:
    """The colour and the effects of the first text of the selected shapes."""
    run = _first_run(window)
    if run is None:
        return None, TextLook()
    now = text_effects(run.r_pr.w14, window.writer_view.canvas_view.doc.theme_colors)
    line = now.get("line") or {}
    color = str(run.r_pr.color or "auto")
    return (
        None if color == "auto" else f"#{color.lstrip('#').upper()}",
        TextLook(
            line=str(line.get("color", NONE)),
            line_width=float(line.get("width", OUTLINE_WIDTH)),
            effect=effect_of(now.get("shadow"), now.get("glow")),
            reflection="reflection" in now,
        ),
    )


def text_fill_menu(window: QuireWindow) -> Callable[[], QMenu]:
    """Text Fill: the colour of the letters in the selected shapes."""

    def build() -> QMenu:
        menu = QMenu(window)
        color, _effects = _look(window)
        object_menus.add_colors(
            menu, window, lambda c: _style_text(window, text=c), now=color, title="文本填充"
        )
        return menu

    return build


def text_outline_menu(window: QuireWindow) -> Callable[[], QMenu]:
    """Text Outline: the colour and the weight of a line round the letters."""

    def build() -> QMenu:
        menu = QMenu(window)
        look = _look(window)[1]
        object_menus.add_colors(
            menu,
            window,
            lambda c: _style_text(window, text_line=c),
            now=look.line,
            none="无轮廓",
            title="文本轮廓",
        )
        menu.addSeparator()
        weights = object_menus.add_submenu(menu, "粗细")
        for width in object_menus.LINE_WEIGHTS:
            object_menus.add_choice(
                weights,
                safe_tr("{0} 磅", f"{width:g}"),
                lambda w=width: _style_text(window, text_line_width=w),
                checked=look.line != NONE and look.line_width == width,
            )
        return menu

    return build


def format_text_effects(window: QuireWindow) -> Any:
    if not _text_shapes(window):
        window.show_status_message(safe_tr("请先选择含有文字的形状"))
        return None
    dialog = TextEffectsDialog(_look(window)[1], window)
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return None
    values = dialog.values()
    return _style_text(window, **values) if values else None


# -- registration ----------------------------------------------------------------------------------


def install_text_tools(window: QuireWindow) -> None:
    """Register the commands above on ``window``."""
    for aid, label, run, icon, tip in (
        (
            "phoneticGuide",
            "拼音指南...",
            phonetic_guide,
            "phoneticGuide",
            "在所选文字上方添加拼音，以标明其发音",
        ),
        (
            "encloseCharacters",
            "带圈字符...",
            enclose_characters,
            "encloseCharacters",
            "在字符周围放置圆圈或边框加以强调",
        ),
        (
            "combineCharacters",
            "合并字符...",
            combine_characters,
            "charSpacing",
            "将最多六个字符合并为一个字符",
        ),
        (
            "twoLinesInOne",
            "双行合一...",
            two_lines_in_one,
            "charSpacing",
            "在一行中将所选文字排成两行",
        ),
        ("fitTextWidth", "调整宽度...", fit_text, "charSpacing", "使所选文字正好占满指定的宽度"),
        (
            "convertChinese",
            "简繁转换...",
            convert_chinese_dialog,
            "language",
            "在简体中文和繁体中文之间转换",
        ),
        (
            "compareDocuments",
            "比较",
            compare_documents,
            "compare",
            "比较文档的两个版本，将差异显示为修订",
        ),
        (
            "formatTextEffects",
            "设置文字效果格式...",
            format_text_effects,
            "shadowText",
            "设置形状中文字的轮廓、阴影、发光和映像",
        ),
    ):
        register(window, aid, label, lambda r=run: r(window), icon, tip=tip)
    for aid, label, to, tip in (
        ("toSimplified", "繁转简", "simplified", "将所选文字转换为简体中文"),
        ("toTraditional", "简转繁", "traditional", "将所选文字转换为繁体中文"),
    ):
        register(window, aid, label, lambda t=to: convert_chinese(window, t), "language", tip=tip)
    for aid, label, menu, icon, tip in (
        ("asianLayout", "中文版式", asian_layout_menu, "language", "自定义中文或混合文字的版式"),
        ("textFill", "文本填充", text_fill_menu, "fontColor", "选择形状中文字的颜色"),
        (
            "textOutline",
            "文本轮廓",
            text_outline_menu,
            "lineColor",
            "选择形状中文字轮廓的颜色和宽度",
        ),
    ):
        register(
            window,
            aid,
            label,
            lambda m=menu: popup(window, m(window)),
            icon,
            tip=tip,
            is_drop=True,
        )


__all__ = [
    "asian_layout_menu",
    "install_text_tools",
    "text_fill_menu",
    "text_outline_menu",
]
