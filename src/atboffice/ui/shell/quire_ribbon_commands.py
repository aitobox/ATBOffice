# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Word 2010 Ribbon commands that had no Quire control (#754).

Home > Font: Character Border, Character Shading, Text Effects; Home > Paragraph:
Multilevel List, Distributed; Insert > Illustrations > Chart; Page Layout > Page
Setup > Line Numbers; the View > Window group (Arrange All, View Side by Side,
Synchronous Scrolling, Reset Window Position, Switch Windows); and File > Save &
Send. Each is a registered action, so the classic UI and an agent see the same
command.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QRectF
from PySide6.QtGui import QAction, QColor, QImage, QPainter
from PySide6.QtWidgets import QDialog, QMenu

from atboffice.core.action_registry import ActionSpec
from atboffice.core.i18n import safe_tr
from atboffice.ui.components.table_tools import TABLE_OPTION_TIP, TABLE_OPTIONS
from atboffice.ui.icons import get_office_icon
from atboffice.ui.shell.quire_citation_tools import install_citation_tools
from atboffice.ui.shell.quire_comment_tools import install_comment_tools
from atboffice.ui.shell.quire_document_tools import install_document_tools
from atboffice.ui.shell.quire_layout_tools import install_layout_tools
from atboffice.ui.shell.quire_object_tools import install_object_tools
from atboffice.ui.shell.quire_reference_tools import install_reference_tools
from atboffice.ui.shell.quire_table_tools import install_table_tools
from atboffice.ui.shell.quire_text_tools import install_text_tools
from atboffice.ui.shell.quire_window_ops import new_window
from atboffice.ui.shell.window_arrange import SideBySide, arrange_all

if TYPE_CHECKING:
    from atboffice.ui.shell.quire_window import QuireWindow

logger = logging.getLogger(__name__)

#: Page Layout > Line Numbers: action id, label, w:lnNumType restart (None = off).
LINE_NUMBER_CHOICES: tuple[tuple[str, str, str | None], ...] = (
    ("lineNumbersNone", "无", None),
    ("lineNumbersContinuous", "连续", "continuous"),
    ("lineNumbersRestartPage", "每页重编行号", "newPage"),
    ("lineNumbersRestartSection", "每节重编行号", "newSection"),
)

#: File > Save & Send entries: action id, label.
SAVE_AND_SEND_ITEMS: tuple[str, ...] = ("export_pdf", "save_as")

#: Size of a chart inserted by Insert > Chart, in points (Word's 5 in x 3 in default).
CHART_SIZE_PT = (360.0, 216.0)


def _register(
    window: QuireWindow, aid: str, label: str, handler: Callable[[], Any], **kw: Any
) -> None:
    reg = window.action_registry
    if reg.get_spec(aid) is None:
        reg.register_action(ActionSpec(id=aid, label=label, **kw), parent=window)
    reg.set_handler(aid, handler)


def _actions_menu(window: QuireWindow, ids: tuple[str, ...]) -> Callable[[], QMenu]:
    def _build() -> QMenu:
        menu = QMenu(window)
        for aid in ids:
            if aid == "-":
                menu.addSeparator()
                continue
            act = window.action_registry.get_action(aid)
            if act is not None:
                menu.addAction(act)
        return menu

    return _build


# -- character and paragraph formatting ----------------------------------------------


def toggle_run_format(window: QuireWindow, attr: str) -> None:
    """Toggle a character format (``border``, ``shading``) on the selection."""
    window.writer_view.canvas_view.toggle_character_format(attr)
    window.set_modified(True)
    window._sync_toolbar_states()


def set_distributed(window: QuireWindow) -> None:
    """Home > Paragraph > Distributed: spread the text across the line (w:jc="distribute")."""
    window.writer_view.canvas_view.set_paragraph_alignment("distribute")
    window.set_modified(True)
    window._sync_toolbar_states()


def text_effects_menu(window: QuireWindow) -> Callable[[], QMenu]:
    """Home > Font > Text Effects: the effects Quire draws, then the Font dialog."""
    return _actions_menu(
        window, ("strikethrough", "superscript", "wsSubscript", "-", "format_font")
    )


def multilevel_list_menu(window: QuireWindow) -> Callable[[], QMenu]:
    return _actions_menu(window, ("multilevelListDefine", "-", "bulletsNumbering"))


# -- line numbers --------------------------------------------------------------------


def current_section(window: QuireWindow) -> Any:
    """The section the caret is in."""
    from atboffice.modules.writer.models.document import sect_for
    from atboffice.modules.writer.views import doc_actions

    canvas = window.writer_view.canvas_view
    para = doc_actions.current_paragraph(canvas)
    return sect_for(canvas.doc, para) if para is not None else canvas.doc.sect


def set_line_numbers(window: QuireWindow, restart: str | None) -> None:
    """Page Layout > Line Numbers for the caret's section; ``None`` turns them off."""
    sect = current_section(window)

    def _mutate() -> bool:
        if restart is None:
            if sect.ln_num is None:
                return False
            sect.ln_num = None
            return True
        new = dict(sect.ln_num or {})
        new.setdefault("countBy", "1")
        new["restart"] = restart
        if new == sect.ln_num:
            return False
        sect.ln_num = new
        return True

    window._apply_dialog(_mutate)
    sync_line_number_checks(window)


def sync_line_number_checks(window: QuireWindow) -> None:
    """Check the Line Numbers entry that matches the caret's section."""
    ln = getattr(current_section(window), "ln_num", None)
    restart = None if ln is None else (ln.get("restart") or "newPage")
    for aid, _label, value in LINE_NUMBER_CHOICES:
        act = window.action_registry.get_action(aid)
        if act is not None:
            act.setChecked(value == restart)


# -- charts --------------------------------------------------------------------------


def chart_png(
    chart: Any, size_pt: tuple[float, float] = CHART_SIZE_PT, scale: float = 2.0
) -> bytes:
    """``chart`` (a ChartData) painted to PNG bytes at ``scale`` pixels per point."""
    from atboffice.modules.presentation.chart.painter import ChartPainter

    w, h = (max(1, int(v * scale)) for v in size_pt)
    image = QImage(w, h, QImage.Format.Format_ARGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    try:
        ChartPainter.paint_chart(painter, chart, QRectF(0, 0, w, h))
    finally:
        painter.end()
    data = QByteArray()
    buf = QBuffer(data)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buf, "PNG")
    buf.close()
    return bytes(data.data())


def insert_chart(window: QuireWindow, edit_data: bool = True) -> bool:
    """Insert > Chart: a column chart from the datasheet, placed at the caret as a picture."""
    from atboffice.modules.presentation.chart.model import ChartData

    chart = ChartData.create_sample("col")
    if edit_data:
        from atboffice.modules.presentation.dialogs.datasheet_dialog import DatasheetDialog

        dlg = DatasheetDialog(chart=chart, parent=window)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return False
        chart = dlg.get_chart_data()
    return window.insert_image_bytes(chart_png(chart), "png", safe_tr("图表"))


# -- file ----------------------------------------------------------------------------


def save_and_send_menu(window: QuireWindow) -> QMenu:
    """File > Save & Send: export as PDF and change the file type."""
    menu = QMenu(window)
    for aid in SAVE_AND_SEND_ITEMS:
        act = window.action_registry.get_action(aid)
        if act is not None:
            menu.addAction(act)
    return menu


def _register_split(window: QuireWindow) -> None:
    """View > Window > Split (Alt+Ctrl+S), checked while the window is split (#790)."""
    view = window.writer_view
    _register(
        window,
        "windowSplit",
        "拆分(&S)",
        lambda: view.set_split(view.split_canvas is None),
        tip="将窗口拆分为可分别滚动的两个窗格",
        icon=get_office_icon("split"),
    )
    action = window.action_registry.get_action("windowSplit")
    if action is None:
        return
    action.setCheckable(True)
    action.setShortcut("Alt+Ctrl+S")
    window.addAction(action)

    def show_state(split: bool) -> None:
        action.setChecked(split)
        action.setToolTip(safe_tr("取消拆分") if split else safe_tr("拆分"))

    view.split_changed.connect(show_state)


def sync_table_options(window: QuireWindow) -> None:
    """Check the Table Style Options the caret's table has on (#796)."""
    from atboffice.modules.writer.commands.tables import style_options_of

    ctx = window.writer_view.canvas_view.get_current_table_context()
    on = style_options_of(ctx["tbl"]) if ctx is not None else {}
    for aid, _label, param in TABLE_OPTIONS:
        window.action_registry.set_checked(aid, on.get(param, False))


def _register_table_options(window: QuireWindow) -> None:
    """Table Tools > Design > Table Style Options, bound to ``quire.table.style_options``."""
    canvas = window.writer_view.canvas_view

    def toggle(param: str) -> None:
        from atboffice.modules.writer.commands.tables import style_options_of

        ctx = canvas.get_current_table_context()
        if ctx is not None:
            on = style_options_of(ctx["tbl"])[param]
            window.run_command("quire.table.style_options", {param: not on})
        sync_table_options(window)

    for aid, label, param in TABLE_OPTIONS:
        _register(
            window,
            aid,
            label,
            lambda p=param: toggle(p),
            tip=TABLE_OPTION_TIP,
            checkable=True,
            icon=get_office_icon("insertTable"),
        )


def split_table(window: QuireWindow) -> None:
    """Table Tools > Layout > Split Table, above the caret's row (#834)."""
    if window.writer_view.canvas_view.get_current_table_context() is None:
        window.show_status_message(safe_tr("请先将光标置于表格中"))
        return
    window.run_command("quire.table.split")


def toggle_header_rows(window: QuireWindow) -> None:
    """Table Tools > Layout > Repeat Header Rows for the first rows, down to the selection's end.

    As in Word it takes the first row to turn it on; turning it off works from any row.
    """
    from atboffice.modules.writer.models.table import header_row_count

    canvas = window.writer_view.canvas_view
    ctx = canvas.get_current_table_context()
    if ctx is None:
        window.show_status_message(safe_tr("请先将光标置于表格中"))
    elif header_row_count(ctx["tbl"]):
        window.run_command("quire.table.header_rows", {"rows": 0})
    else:
        first, last = _selected_rows(canvas, ctx)
        if first > 0:
            window.show_status_message(safe_tr("请先将光标置于表格首行"))
        else:
            window.run_command("quire.table.header_rows", {"rows": last + 1})
    sync_table_layout_checks(window)


def _selected_rows(canvas: Any, ctx: dict[str, Any]) -> tuple[int, int]:
    """First and last row of the caret's table that the selection touches."""
    from atboffice.modules.writer.models.document import info

    rows = [ctx["row_idx"]]
    for pos in (canvas.controller.selection.anchor, canvas.controller.selection.focus):
        for parent in (info(canvas.doc, pos.para_id) or {}).get("parents") or ():
            if isinstance(parent, dict) and parent.get("tbl") is ctx["tbl"]:
                rows += [i for i, r in enumerate(ctx["tbl"].rows) if r is parent.get("row")]
    return min(rows), max(rows)


def sync_table_layout_checks(window: QuireWindow) -> None:
    """Check Repeat Header Rows while the caret's table repeats some."""
    from atboffice.modules.writer.models.table import header_row_count

    ctx = window.writer_view.canvas_view.get_current_table_context()
    on = ctx is not None and header_row_count(ctx["tbl"]) > 0
    window.action_registry.set_checked("tableRepeatHeader", on)


def install_quire_ribbon_commands(window: QuireWindow) -> SideBySide:
    """Register the commands above on ``window``; returns its side-by-side state."""
    _register(
        window,
        "charBorder",
        "字符边框",
        lambda: toggle_run_format(window, "border"),
        tip="在一组字符或句子周围应用边框",
        checkable=True,
        icon=get_office_icon("borderBtn"),
    )
    _register(
        window,
        "charShading",
        "字符底纹",
        lambda: toggle_run_format(window, "shading"),
        tip="为所选文字添加底纹背景",
        checkable=True,
        icon=get_office_icon("fillColor"),
    )
    _register(
        window,
        "textEffects",
        "文本效果",
        lambda: None,
        tip="对所选文本应用外观效果",
        icon=get_office_icon("font"),
    )
    _register(
        window,
        "multilevelListDefine",
        "定义新的多级列表...",
        lambda: window.open_bullets_numbering_dialog(tab=2),
    )
    _register(
        window,
        "multilevelList",
        "多级列表",
        lambda: window.open_bullets_numbering_dialog(tab=2),
        tip="启动多级列表",
        icon=get_office_icon("numbering"),
    )
    _register(
        window,
        "alignDistribute",
        "分散对齐",
        lambda: set_distributed(window),
        tip="使段落两端同时对齐，并根据需要增加字符间距",
        shortcut="Ctrl+Shift+J",
        checkable=True,
        icon=get_office_icon("justify"),
    )
    _register(
        window,
        "insertChart",
        "图表...",
        lambda: insert_chart(window),
        tip="插入图表，用于演示和比较数据",
        icon=get_office_icon("insertChart"),
    )
    for aid, label, restart in LINE_NUMBER_CHOICES:
        _register(
            window,
            aid,
            label,
            lambda r=restart: set_line_numbers(window, r),
            checkable=True,
        )
    _register(
        window,
        "lineNumbers",
        "行号",
        lambda: None,
        tip="在文档每一行旁边的边距中添加行号",
        icon=get_office_icon("numbering"),
    )

    _register(
        window,
        "newWindow",
        "新建窗口",
        lambda: new_window(window),
        tip="打开一个包含当前文档视图的新窗口",
        icon=get_office_icon("newWindow"),
    )
    _register_split(window)
    _register_table_options(window)
    _register(
        window,
        "tableSplit",
        "拆分表格",
        lambda: split_table(window),
        tip="在光标所在行上方将表格拆分为两个",
        icon=get_office_icon("splitTable"),
    )
    _register(
        window,
        "tableRepeatHeader",
        "重复标题行",
        lambda: toggle_header_rows(window),
        tip="在每一页顶端重复表格的标题行",
        checkable=True,
        icon=get_office_icon("insertTable"),
    )

    install_table_tools(window)
    install_layout_tools(window)
    install_object_tools(window)
    install_comment_tools(window)
    install_text_tools(window)
    install_reference_tools(window)
    install_document_tools(window)
    install_citation_tools(window)

    canvas_of: Callable[[Any], Any] = lambda w: w.writer_view.canvas_view  # noqa: E731
    side = SideBySide(
        window,
        scroll_bars=lambda w: [
            canvas_of(w).verticalScrollBar(),
            canvas_of(w).horizontalScrollBar(),
        ],
        compatible=lambda w: hasattr(w, "writer_view"),
    )
    _register(
        window,
        "arrangeAll",
        "全部重排",
        lambda: arrange_all(window),
        tip="在屏幕上并排平铺所有打开的程序窗口",
        icon=get_office_icon("arrangeAll"),
    )
    _register(
        window,
        "viewSideBySide",
        "并排查看",
        side.toggle,
        tip="并排查看两个文档，以便比较其内容",
        checkable=True,
        icon=get_office_icon("compare"),
    )
    _register(
        window,
        "synchronousScrolling",
        "同步滚动",
        side.toggle_sync,
        tip="同步滚动两个文档，使其一起滚动",
        checkable=True,
        checked=True,
        enabled=False,
        icon=get_office_icon("split"),
    )
    _register(
        window,
        "resetWindowPosition",
        "重设窗口位置",
        side.reset_position,
        tip="重置正在并排比较的文档的窗口位置，使它们平分屏幕",
        enabled=False,
        icon=get_office_icon("arrangeAll"),
    )
    _register(
        window,
        "switchWindows",
        "切换窗口",
        lambda: None,
        tip="切换到另一个当前打开的窗口",
        icon=get_office_icon("arrangeAll"),
    )
    _register(
        window,
        "saveAndSend",
        "保存并发送",
        lambda: None,
        tip="将文档另存为 PDF 或其他文件类型",
        icon=get_office_icon("export_pdf"),
    )
    act: QAction | None = window.action_registry.get_action("saveAndSend")
    if act is not None and act.menu() is None:
        act.setMenu(save_and_send_menu(window))
    return side
