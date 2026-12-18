# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Compatibility re-export: the text undo recorder moved to ``writer.commands`` (#697)."""

from atboffice.modules.writer.commands.text_history import (
    TYPING_MERGE_ID,
    Caret,
    CellPath,
    SliceEdit,
    StoryRef,
    TextEditHost,
    TextEditRecorder,
    resolve_container,
    resolve_story,
    story_ref,
)

__all__ = [
    "TYPING_MERGE_ID",
    "Caret",
    "CellPath",
    "SliceEdit",
    "StoryRef",
    "TextEditHost",
    "TextEditRecorder",
    "resolve_container",
    "resolve_story",
    "story_ref",
]
