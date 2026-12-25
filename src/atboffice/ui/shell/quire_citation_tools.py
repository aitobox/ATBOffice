# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""References: citations, sources, bibliography and index; Mailings: record, labels and
errors; File: Customize Toolbar (#986)."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from PySide6.QtWidgets import QDialog, QInputDialog, QMenu, QMessageBox, QSpinBox, QWidget

from atboffice.core.action_registry import ActionSpec
from atboffice.core.i18n import safe_tr
from atboffice.modules.writer.layout.citations import citations
from atboffice.modules.writer.models.bibliography import cited_tags, entry_parts
from atboffice.ui.icons import get_office_icon
from atboffice.ui.shell.quick_access import register_customize_toolbar
from atboffice.ui.shell.quire_document_tools import _needs_source
from atboffice.ui.shell.quire_layout_tools import add_item, popup, register
from atboffice.ui.shell.quire_table_tools import add_ribbon_sync
from atboffice.ui.styles.luna_2003 import ui_font_style

if TYPE_CHECKING:
    from atboffice.ui.shell.quire_window import QuireWindow

_MAX_LISTED = 60  # characters of a source in the Insert Citation menu


def _doc(window: QuireWindow) -> Any:
    return window.writer_view.canvas_view.doc


# -- citations and sources ---------------------------------------------------------------


def _set_sources(window: QuireWindow, sources: list[dict[str, Any]]) -> Any:
    return window.run_command("quire.reference.set_sources", {"sources": sources})


def cite(window: QuireWindow, tag: str) -> Any:
    return window.run_command("quire.reference.insert_citation", {"tag": tag})


def cite_new_source(window: QuireWindow) -> Any:
    from atboffice.modules.writer.dialogs.reference_forms import SourceDialog

    dialog = SourceDialog(parent=window)
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return None
    known = window.run_command("quire.reference.list_sources")
    session = window.ensure_session()
    if known is None or not known.ok or session is None:
        return known
    with session.history.macro(safe_tr("插入引文")):  # one undo step
        done = _set_sources(window, [*known.data["sources"], dialog.params()])
        if done is None or not done.ok:
            return done
        return cite(window, done.data["tags"][-1])


def citation_menu(window: QuireWindow) -> Callable[[], QMenu]:
    def build() -> QMenu:
        menu = QMenu(window)
        for source in _doc(window).bibliography.sources:
            if not source.tag:
                continue
            text = "".join(part for part, _italic in entry_parts(source))
            shown = text if len(text) <= _MAX_LISTED else text[: _MAX_LISTED - 1] + "…"
            act = menu.addAction(shown.replace("&", "&&"))
            act.setToolTip(text)
            act.triggered.connect(lambda _c=False, tag=source.tag: cite(window, tag))
        if not menu.isEmpty():
            menu.addSeparator()
        add_item(menu, "添加新源(&S)...", lambda: cite_new_source(window))
        return menu

    return build


def manage_sources(window: QuireWindow) -> Any:
    from atboffice.modules.writer.dialogs.reference_forms import ManageSourcesDialog

    doc = _doc(window)
    cited = {tag for _p, item in citations(doc) for tag in cited_tags(item.instr)}
    dialog = ManageSourcesDialog(doc.bibliography.sources, cited, window)
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return None
    result = window.run_command("quire.reference.set_sources", dialog.params())
    if result is not None and result.ok and not result.data["refreshed"]:
        window.show_status_message(
            safe_tr("此文档的引文样式不是 APA，已有的引文和书目保持不变"), 8000
        )
    return result


# -- the index ---------------------------------------------------------------------------


def mark_index_entry(window: QuireWindow) -> Any:
    from atboffice.modules.writer.dialogs.reference_forms import MarkEntryDialog

    text = window.writer_view.canvas_view.controller.get_selected_text()
    dialog = MarkEntryDialog(" ".join(text.split())[:200], window)
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return None
    result = window.run_command("quire.reference.mark_index_entry", dialog.params())
    if result is not None and result.ok:
        window.show_status_message(safe_tr("已标记 {0} 处", result.data["marked"]))
    return result


# -- mailings ----------------------------------------------------------------------------


def _attach_engine(window: QuireWindow) -> Any:
    """The window's mail merge, known to the document so that commands find it."""
    engine = window.writer_view.mailmerge_engine
    _doc(window).mailmerge_engine = engine
    return engine


def go_to_record(window: QuireWindow, record: int) -> Any:
    _attach_engine(window)
    result = window.run_command("quire.mailings.go_to_record", {"record": record})
    window._refresh_mm_record_combo()
    return result


def ask_record(window: QuireWindow) -> Any:
    if _needs_source(window):
        return None
    engine = window.writer_view.mailmerge_engine
    count = engine.active_record_count()
    if count == 0:
        window.show_status_message(safe_tr("没有可供合并的收件人记录。"))
        return None
    record, ok = QInputDialog.getInt(
        window, safe_tr("记录"), safe_tr("记录编号"), engine.current_record + 1, 1, count
    )
    return go_to_record(window, record) if ok else None


def record_box(window: QuireWindow) -> Callable[[QWidget | None], QWidget]:
    """The Record box between Previous and Next Record."""

    def build(parent: QWidget | None) -> QWidget:
        spin = QSpinBox(parent)
        spin.setObjectName("Quire_MMRecordSpin")
        spin.setKeyboardTracking(False)
        spin.setFont(ui_font_style("subheadline"))
        spin.setFixedHeight(26)
        spin.setPrefix(safe_tr("记录:") + " ")
        spin.setAccessibleName(safe_tr("记录编号"))
        spin.setToolTip(safe_tr("记录编号"))

        def sync() -> None:
            engine = window.writer_view.mailmerge_engine
            count = engine.active_record_count()
            spin.blockSignals(True)
            spin.setEnabled(count > 0)
            spin.setRange(1, max(1, count))
            spin.setValue(min(engine.current_record + 1, max(1, count)))
            spin.blockSignals(False)

        spin.valueChanged.connect(lambda record: go_to_record(window, record))
        add_ribbon_sync(window, sync, spin)
        sync()
        return spin

    return build


def check_errors(window: QuireWindow) -> Any:
    from atboffice.modules.writer.dialogs.reference_forms import CheckErrorsDialog

    if _needs_source(window):
        return None
    _attach_engine(window)
    dialog = CheckErrorsDialog(window)
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return None
    result = window.run_command("quire.mailings.check_errors")
    if result is None or not result.ok:
        return result
    problems = result.data["problems"]
    title = safe_tr("检查并报告错误")
    if problems:
        QMessageBox.warning(window, title, "\n".join(problems))
    elif dialog.merges():
        window.action_registry.trigger_action("mmMergeNew")
    else:
        QMessageBox.information(window, title, safe_tr("没有找到邮件合并错误。"))
    return result


# -- registration ------------------------------------------------------------------------


def install_citation_tools(window: QuireWindow) -> None:
    """Register the commands above on ``window``."""
    register_customize_toolbar(window)
    register(
        window,
        "insertCitation",
        "插入引文",
        lambda: popup(window, citation_menu(window)),
        "crossRef",
        tip="引用一本书、一篇期刊文章或其他源",
        is_drop=True,
    )
    for aid, label, handler, icon, tip, keys in (
        (
            "manageSources",
            "管理源...",
            manage_sources,
            "mmRecipients",
            "查看文档中引用的所有源",
            None,
        ),
        (
            "markIndexEntry",
            "标记索引项...",
            mark_index_entry,
            "bookmark",
            "将所选文字加入文档的索引",
            "Alt+Shift+X",
        ),
        ("mmRecord", "记录:", ask_record, "mmField", "转到收件人列表中的一条记录", None),
        (
            "mmCheckErrors",
            "自动检查错误...",
            check_errors,
            "spelling",
            "合并之前检查邮件合并中的错误",
            None,
        ),
    ):
        register(window, aid, label, lambda h=handler: h(window), icon, tip=tip, shortcut=keys)
    for aid, label, command, icon, tip in (
        (
            "insertBibliography",
            "书目",
            "quire.reference.insert_bibliography",
            "toc",
            "添加书目，列出文档中的所有源",
        ),
        (
            "updateIndex",
            "更新索引",
            "quire.reference.update_index",
            "updateTOC",
            "更新索引，使其包括标记的所有索引项",
        ),
        (
            "mmUpdateLabels",
            "更新标签",
            "quire.mailings.update_labels",
            "envelope",
            "将第一个标签的内容复制到其他标签",
        ),
    ):
        if window.action_registry.get_spec(aid) is None:
            window.action_registry.register_action(
                ActionSpec(
                    id=aid, label=label, icon=get_office_icon(icon), tip=tip, command=command
                ),
                parent=window,
            )


__all__ = ["citation_menu", "install_citation_tools", "record_box"]
