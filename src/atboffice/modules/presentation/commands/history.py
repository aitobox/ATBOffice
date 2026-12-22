# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Undo for Lectern: each step is the difference between two copies of the deck (#707).

Lectern edits its model from many places (commands, task panes, dialogs, direct
manipulation on the canvas, the notes and outline panes). Rather than teach
every one of them to describe its own inverse, a :class:`DeckRecorder` keeps a
copy of the presentation as it was after the last recorded step, and records
"that copy" → "the deck now" as one step when asked. A copy of a typical deck
takes a few milliseconds: the read-only source package is shared, not copied.

Two callers ask:

* :class:`~atboffice.modules.presentation.commands.session.LecternSession`
  records synchronously at the end of each command, so a headless or agent
  command is one undo step the moment it returns;
* the window's ``PresentationHistory`` records at the end of the event-loop
  turn, merging consecutive typing in the notes and outline panes.

Both use the same recorder while a window shows the deck, so the two kinds of
step land in one history and never disagree about the baseline.

Nothing here imports Qt widgets.
"""

from __future__ import annotations

import copy
import logging
from collections.abc import Callable
from typing import Any

from atboffice.core.i18n import safe_tr
from atboffice.core.undo import AppliedCommand, UndoService

logger = logging.getLogger(__name__)

#: Edit kinds whose consecutive steps merge (typing in a pane).
MERGEABLE_KINDS = {"notes": 0x4C45_0001, "outline": 0x4C45_0002, "nudge": 0x4C45_0003}

#: Undo labels (Chinese source strings, translated with ``safe_tr``) by edit kind.
KIND_LABELS = {
    "canvas": "编辑",
    "nudge": "微移对象",
    "notes": "键入备注",
    "outline": "编辑大纲",
    "move_slide": "移动幻灯片",
    "new_slide": "新幻灯片",
    "duplicate_slide": "复制幻灯片",
    "delete_slide": "删除幻灯片",
    "hide_slide": "隐藏幻灯片",
    "paste_slide": "粘贴幻灯片",
    "animation": "编辑动画",
    "transition": "编辑切换效果",
    "ink": "保留墨迹",
    "photo_album": "插入相册",
    "handout_master": "编辑讲义母版",
    "notes_master": "编辑备注母版",
    "show": "设置放映方式",
    "layout": "编辑版式",
    "section": "编辑节",
    "custom_show": "编辑自定义放映",
    "theme_effects": "更改主题效果",
    "theme_fonts": "更改主题字体",
}

#: Puts a recorded state back: receives the state and returns the live deck now shown.
Restorer = Callable[[Any], Any]


def snapshot_presentation(pres: Any) -> Any:
    """Deep copy of ``pres`` that shares the read-only source package."""
    memo: dict[int, Any] = {}
    props = getattr(pres, "props", None) or {}
    source = props.get("_source_package")
    if source is not None:
        memo[id(source)] = source
    return copy.deepcopy(pres, memo)


def label_for(kind: str | None, label: str | None = None) -> str:
    """The undo text for an edit of ``kind`` (``label`` wins when given)."""
    return label or safe_tr(KIND_LABELS.get(kind or "", "编辑"))


def merge_steps(first: AppliedCommand, second: AppliedCommand) -> bool:
    """Merge two consecutive steps of the same mergeable kind into one."""
    if first.data != second.data:
        return False
    first.redo_fn = second.redo_fn
    return True


class DeckRecorder:
    """Turns "the deck at the last step" and "the deck now" into one undo step.

    Args:
        restore: Puts a recorded state back and returns the live deck now shown.
            A window reloads its view; a headless session swaps its model.
    """

    def __init__(self, restore: Restorer) -> None:
        self._restore_fn = restore
        self.source: Any = None
        self.baseline: Any = None
        self.restoring = False

    def reset(self, pres: Any) -> None:
        """Start from ``pres`` as it is now (a deck was loaded or replaced)."""
        self.source = pres
        self.baseline = snapshot_presentation(pres) if pres is not None else None

    def set_restore(self, restore: Restorer) -> None:
        """Put states back with ``restore`` from now on."""
        self._restore_fn = restore

    def record(
        self,
        service: UndoService,
        pres: Any,
        *,
        kind: str | None = None,
        label: str | None = None,
    ) -> bool:
        """Record what changed in ``pres`` since the last step; returns whether a step was made.

        A deck that is not the one the baseline was taken from (it was replaced
        by loading a file) starts a new baseline instead of recording.
        """
        if self.restoring or not service.is_recording:
            return False
        if pres is not self.source:
            self.reset(pres)
            return False
        try:
            after = snapshot_presentation(pres)
        except Exception:
            logger.exception("Failed to snapshot presentation during undo recording")
            return False
        if after == self.baseline:
            return False
        before, self.baseline = self.baseline, after
        merge_id = MERGEABLE_KINDS.get(kind or "", -1)
        service.record(
            label_for(kind, label),
            lambda: self.restore(before),
            lambda: self.restore(after),
            merge_id=merge_id,
            merge=merge_steps if merge_id != -1 else None,
            data=kind,
        )
        return True

    def restore(self, state: Any) -> None:
        """Show ``state`` (an undo or redo) and make it the new baseline."""
        self.restoring = True
        try:
            live = self._restore_fn(state)
        finally:
            self.restoring = False
        self.source = live
        self.baseline = state
