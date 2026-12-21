# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Word 2003 keyboard shortcuts for Quire that have no menu or toolbar button (#583, Q48).

Each shortcut is a registered action with a handler, added to the window so it works
whether or not a toolbar showing it is visible.
"""

from __future__ import annotations

import copy
import sys
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from atboffice.core.action_registry import ActionSpec
from atboffice.core.i18n import safe_tr
from atboffice.modules.writer.models.properties import ParagraphProperties, RunProperties

if TYPE_CHECKING:
    from atboffice.ui.shell.quire_window import QuireWindow

# Toolbar commands whose tooltips advertise these Word shortcuts (Outlining toolbar).
TOOLBAR_SHORTCUTS: dict[str, str] = {
    "promote": "Alt+Shift+Left",
    "demote": "Alt+Shift+Right",
    "moveUp": "Alt+Shift+Up",
    "moveDown": "Alt+Shift+Down",
    "demoteBody": "Ctrl+Shift+N",
    "insertComment": "Alt+Ctrl+M",
}

_RUN_KEEP = ("style", "link", "ins", "del_rev", "chg")


def _step_font_size(delta: float) -> Callable[[RunProperties], None]:
    def apply(r: RunProperties) -> None:
        r.sz = max(1.0, float(r.sz or 12.0) + delta)

    return apply


def _reset_run(r: RunProperties) -> None:
    """Ctrl+Space: remove direct character formatting, keeping the character style."""
    fresh = RunProperties()
    for name, value in vars(fresh).items():
        if name not in _RUN_KEEP:
            setattr(r, name, copy.deepcopy(value))


class QuireShortcuts:
    """Handlers for the Word shortcuts bound by :func:`bind_word_shortcuts`."""

    def __init__(self, window: QuireWindow) -> None:
        self.window = window
        self._copied_format: RunProperties | None = None

    @property
    def canvas(self) -> Any:
        return self.window.writer_view.canvas_view

    def font_size(self, delta: float) -> None:
        self.canvas.format_range(_step_font_size(delta))
        self.window._sync_toolbar_states()

    def clear_character_formatting(self) -> None:
        self.canvas.format_range(_reset_run)
        self.window._sync_toolbar_states()

    def clear_paragraph_formatting(self) -> None:
        """Ctrl+Q: remove direct paragraph formatting, keeping the paragraph style."""

        def mutate() -> None:
            for p in self.canvas._get_selected_paragraphs():
                p.p_pr = ParagraphProperties(style=p.p_pr.style if p.p_pr else None)

        self.window._apply_dialog(mutate)

    def copy_format(self) -> None:
        """Ctrl+Shift+C: remember the caret's character formatting."""
        if self.canvas.start_format_painter():
            self._copied_format = self.canvas.format_painter_props
            self.canvas.stop_format_painter()

    def paste_format(self) -> None:
        """Ctrl+Shift+V: apply the formatting copied with Ctrl+Shift+C to the selection."""
        if self._copied_format is None:
            return
        canvas = self.canvas
        canvas.format_painter_props = self._copied_format
        try:
            canvas._apply_format_painter()
        finally:
            canvas.stop_format_painter()
        self.window.set_modified(True)

    def toggle_extend_selection(self) -> None:
        ctl = self.canvas.controller
        ctl.extend_mode = not ctl.extend_mode
        self.window.show_status_message(
            safe_tr("扩展选定范围") if ctl.extend_mode else safe_tr("已取消扩展选定范围")
        )

    def toggle_overtype(self) -> None:
        ctl = self.canvas.controller
        ctl.overtype = not ctl.overtype
        self.window.show_status_message(safe_tr("改写") if ctl.overtype else safe_tr("插入"))
        self.window.update_status_fields()


def bind_word_shortcuts(window: QuireWindow) -> QuireShortcuts:
    """Register the Word shortcuts on ``window`` and return their handlers."""
    sc = QuireShortcuts(window)
    reg = window.action_registry
    canvas = window.writer_view.canvas_view
    is_mac = sys.platform == "darwin"

    specs: list[tuple[str, str, str, Callable[[], Any]]] = [
        ("wsFontSmaller", "缩小字号", "Ctrl+[", lambda: sc.font_size(-1.0)),
        ("wsFontLarger", "增大字号", "Ctrl+]", lambda: sc.font_size(1.0)),
        ("wsSubscript", "下标", "Ctrl+=", lambda: canvas.toggle_character_format("subscript")),
        ("wsClearCharFormat", "清除字符格式", "Ctrl+Space", sc.clear_character_formatting),
        ("wsSingleSpace", "单倍行距", "Ctrl+1", lambda: canvas.set_line_spacing(1.0)),
        ("wsDoubleSpace", "2 倍行距", "Ctrl+2", lambda: canvas.set_line_spacing(2.0)),
        ("wsOneHalfSpace", "1.5 倍行距", "Ctrl+5", lambda: canvas.set_line_spacing(1.5)),
        ("wsListBullet", "项目符号", "Ctrl+Shift+L", lambda: canvas.toggle_list_style("bullet")),
        ("wsCopyFormat", "复制格式", "Ctrl+Shift+C", sc.copy_format),
        ("wsPasteFormat", "粘贴格式", "Ctrl+Shift+V", sc.paste_format),
        ("wsRepeat", "重复", "F4", lambda: reg.trigger_action("redo")),
        ("wsExtendSelection", "扩展选定范围", "F8", sc.toggle_extend_selection),
        ("wsOvertype", "改写", "Ins", sc.toggle_overtype),
        ("wsUpdateFields", "更新域", "F9", lambda: canvas.update_fields(False)),
    ]
    if not is_mac:  # Cmd+Q quits on macOS
        specs.append(("wsClearParaFormat", "清除段落格式", "Ctrl+Q", sc.clear_paragraph_formatting))

    taken = {seq.toString(): aid for aid, act in reg._actions.items() for seq in act.shortcuts()}
    for aid, label, keys, handler in specs:
        owner = taken.get(keys)
        if owner is not None:
            if reg.has_command(owner):
                continue  # a real command already owns this key in Quire
            reg.get_action(owner).setShortcut("")  # e.g. Ledger's Ctrl+1 Format Cells
        action = reg.register_action(ActionSpec(id=aid, label=label, shortcut=keys), parent=window)
        reg.set_handler(aid, handler)
        window.addAction(action)

    for aid, keys in TOOLBAR_SHORTCUTS.items():
        action = reg.get_action(aid)
        if action is not None and keys not in taken:
            action.setShortcut(keys)
            window.addAction(action)
    return sc
