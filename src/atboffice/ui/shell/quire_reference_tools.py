# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""References: Add Text, Next Footnote, Show Notes and tables of figures (#896)."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from PySide6.QtWidgets import QDialog, QInputDialog, QMenu

from atboffice.core.i18n import safe_tr
from atboffice.modules.writer.layout.figures import figures_fields
from atboffice.modules.writer.layout.toc import get_paragraph_heading_level
from atboffice.ui.shell.quire_layout_tools import add_item, popup, register

if TYPE_CHECKING:
    from atboffice.ui.shell.quire_window import QuireWindow

#: Add Text offers the levels an automatic table of contents shows.
TOC_LEVELS = (1, 2, 3)
#: Next Footnote menu: label, note kind, direction.
_NOTE_STEPS = (
    ("下一条脚注", "footnote", "next"),
    ("上一条脚注", "footnote", "previous"),
    ("下一条尾注", "endnote", "next"),
    ("上一条尾注", "endnote", "previous"),
)


def add_text_menu(window: QuireWindow) -> Callable[[], QMenu]:
    """Add Text: the level the selected paragraphs have in the table of contents."""

    def build() -> QMenu:
        menu = QMenu(window)
        canvas = window.writer_view.canvas_view
        paras = canvas._get_selected_paragraphs()
        levels = {get_paragraph_heading_level(canvas.doc, p) or 0 for p in paras}

        def run(level: int) -> None:
            window.run_command("quire.reference.set_toc_level", {"level": level})

        add_item(menu, "不在目录中显示", lambda: run(0), checked=levels == {0})
        for level in TOC_LEVELS:
            act = menu.addAction(safe_tr("{0} 级", level))
            act.setCheckable(True)
            act.setChecked(levels == {level})
            act.triggered.connect(lambda _c=False, n=level: run(n))
        return menu

    return build


def _has_notes(window: QuireWindow, kind: str) -> bool:
    doc = window.writer_view.canvas_view.doc
    wanted = "en" if kind == "endnote" else "fn"
    return any(r.t == wanted for p in doc.main.paras for r in p.runs)


def go_to_note(window: QuireWindow, kind: str = "footnote", direction: str = "next") -> Any:
    result = window.run_command("quire.reference.next_note", {"kind": kind, "direction": direction})
    if result is None or not result.ok:
        return result
    if result.data["found"]:
        window.writer_view.canvas_view.scroll_to_caret()
    elif result.data["notes"]:
        window.show_status_message(safe_tr("这个方向上没有其他脚注或尾注"))
    else:
        window.show_status_message(safe_tr("文档中没有脚注或尾注"))
    return result


def next_note_menu(window: QuireWindow) -> Callable[[], QMenu]:
    def build() -> QMenu:
        menu = QMenu(window)
        for label, kind, direction in _NOTE_STEPS:
            add_item(
                menu,
                label,
                lambda k=kind, d=direction: go_to_note(window, k, d),
                enabled=_has_notes(window, kind),
            )
        return menu

    return build


def show_notes(window: QuireWindow) -> Any:
    """To the notes, or from a note back to the text; asks which when there are both."""
    kind = "footnote" if _has_notes(window, "footnote") else "endnote"
    canvas = window.writer_view.canvas_view
    in_body = any(p.id == canvas.controller.pos.para_id for p in canvas.doc.main.paras)
    if in_body and kind == "footnote" and _has_notes(window, "endnote"):
        areas = [safe_tr("查看脚注区"), safe_tr("查看尾注区")]
        chosen, ok = QInputDialog.getItem(
            window, safe_tr("显示备注"), safe_tr("此文档中既有脚注又有尾注。"), areas, 0, False
        )
        if not ok:
            return None
        kind = "endnote" if chosen == areas[1] else "footnote"
    result = window.run_command("quire.reference.show_notes", {"kind": kind})
    if result is not None and result.ok:
        if result.data["found"]:
            canvas.scroll_to_caret()
        else:
            window.show_status_message(safe_tr("文档中没有脚注或尾注"))
    return result


def insert_table_of_figures(window: QuireWindow) -> Any:
    from atboffice.modules.writer.dialogs.table_of_figures import TableOfFiguresDialog

    dialog = TableOfFiguresDialog(window.writer_view.canvas_view.doc, window)
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return None
    return window.run_command("quire.reference.insert_table_of_figures", dialog.params())


def update_tables_of_figures(window: QuireWindow) -> Any:
    if not figures_fields(window.writer_view.canvas_view.doc):
        window.show_status_message(safe_tr("文档中没有图表目录"))
        return None
    return window.run_command("quire.reference.update_tables_of_figures")


def install_reference_tools(window: QuireWindow) -> None:
    """Register the commands above on ``window``."""
    register(
        window,
        "addText",
        "添加文字",
        lambda: popup(window, add_text_menu(window)),
        "promote",
        tip="将当前段落添加为目录中的条目",
        is_drop=True,
    )
    for aid, label, handler, icon, tip in (
        ("nextFootnote", "下一条脚注", go_to_note, "footnote", "定位到文档中的下一条脚注"),
        ("showNotes", "显示备注", show_notes, "footnote", "滚动到文档中脚注和尾注所在的位置"),
        (
            "insertTableOfFigures",
            "插入表目录...",
            insert_table_of_figures,
            "toc",
            "在文档中插入图表目录，列出所有图、表或公式及其页码",
        ),
        (
            "updateTableOfFigures",
            "更新表格",
            update_tables_of_figures,
            "updateTOC",
            "更新图表目录，使其包括文档中的所有条目",
        ),
    ):
        register(window, aid, label, lambda h=handler: h(window), icon, tip=tip)


__all__ = ["add_text_menu", "install_reference_tools", "next_note_menu"]
