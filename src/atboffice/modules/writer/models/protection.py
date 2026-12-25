# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Whether a text document may be edited: Mark as Final and Restrict Editing (#961).

Both live in ``doc.settings``, so undo covers them. ``documentProtection`` holds the
attributes of ``w:documentProtection`` by local name. ``markedFinal`` stands for the custom
property ``_MarkAsFinal``, which the window reads and writes with the other properties.
"""

from __future__ import annotations

from typing import Any

from atboffice.core.i18n import safe_tr

PROTECTION = "documentProtection"
FINAL = "markedFinal"
#: The custom document property Word marks a final document with.
FINAL_PROPERTY = "_MarkAsFinal"

_ON = frozenset({"1", "true", "on"})
#: Attributes that hold a password, in the transitional and the strict form.
_PASSWORD = frozenset({"hash", "hashValue"})


def is_marked_final(doc: Any) -> bool:
    return bool(doc.settings.get(FINAL))


def has_password(doc: Any) -> bool:
    """Whether the document is protected with a password, which Quire cannot check."""
    attrs = doc.settings.get(PROTECTION)
    return isinstance(attrs, dict) and any(attrs.get(name) for name in _PASSWORD)


def is_read_only(doc: Any) -> bool:
    """Whether Restrict Editing allows no changes.

    Protection with a password is kept in the file but does not lock the document here: there
    would be no way to unlock it again.
    """
    attrs = doc.settings.get(PROTECTION)
    return (
        isinstance(attrs, dict)
        and attrs.get("edit") == "readOnly"
        and str(attrs.get("enforcement", "")).lower() in _ON
        and not has_password(doc)
    )


def set_read_only(doc: Any, on: bool) -> None:
    if on:
        doc.settings[PROTECTION] = {"edit": "readOnly", "enforcement": "1"}
    else:
        doc.settings.pop(PROTECTION, None)


def set_marked_final(doc: Any, on: bool) -> None:
    if on:
        doc.settings[FINAL] = True
    else:
        doc.settings.pop(FINAL, None)


def edit_refusal(doc: Any) -> str | None:
    """Why ``doc`` may not be edited, in words for the person, or None when it may."""
    settings = getattr(doc, "settings", None)
    if not settings:
        return None
    if is_marked_final(doc):
        return safe_tr("此文档已标记为最终状态。要编辑它，请在“文件”>“保护文档”中取消标记。")
    if is_read_only(doc):
        return safe_tr("此文档限制编辑，只能阅读。要编辑它，请在“文件”>“保护文档”中停止限制。")
    return None
