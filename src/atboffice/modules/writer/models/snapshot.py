# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Whole-document snapshots for undo of edits that touch arbitrary parts."""

from __future__ import annotations

import copy
from typing import Any

from atboffice.modules.writer.models.document import Document, reindex

#: Document parts a dialog-driven edit may change; snapshotted for undo/redo.
SNAPSHOT_PARTS: tuple[str, ...] = (
    "main",
    "sect",
    "hf",
    "fn",
    "en",
    "comments",
    "settings",
    "styles",
    "numbering",
    "background",
    "background_screen_size",
    "bibliography",
)


def snapshot_document(doc: Document, parts: tuple[str, ...] = SNAPSHOT_PARTS) -> dict[str, Any]:
    """A deep copy of ``parts`` of ``doc``."""
    return {attr: copy.deepcopy(getattr(doc, attr)) for attr in parts}


def restore_document(doc: Document, state: dict[str, Any]) -> None:
    """Put the parts in ``state`` back into ``doc`` (copied, so ``state`` stays reusable)."""
    for attr, value in state.items():
        setattr(doc, attr, copy.deepcopy(value))
    reindex(doc)
