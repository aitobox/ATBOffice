# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""One look at a document: what is in it and where the person is.

An agent's first question about a document otherwise takes several commands.
The facts come from the same read commands, so the two never disagree.
"""

from __future__ import annotations

from typing import Any

from atboffice.control.session import DocumentSession
from atboffice.model.formats import PRESENTATION, SPREADSHEET, WRITER


def document_overview(session: DocumentSession) -> dict[str, Any]:
    """The structure of ``session``'s document, and the selection in it."""
    reader = {
        WRITER: _writer_overview,
        SPREADSHEET: _spreadsheet_overview,
        PRESENTATION: _presentation_overview,
    }.get(session.kind)
    return reader(session) if reader is not None else {}


def _writer_overview(session: DocumentSession) -> dict[str, Any]:
    from atboffice.modules.writer.commands.read import OutlineParams, read_outline, read_selection

    outline = read_outline(session, OutlineParams())
    selection = read_selection(session, None)
    return {
        "paragraph_count": outline["paragraphs"],
        "table_count": len(outline["tables"]),
        "section_count": len(outline["sections"]),
        "comment_count": len(outline["comments"]),
        "revision_count": outline["revisions"],
        "tracking": outline["tracking"],
        "headings": outline["headings"],
        "tables": outline["tables"],
        "selection": selection,
    }


def _spreadsheet_overview(session: DocumentSession) -> dict[str, Any]:
    from atboffice.modules.spreadsheet.commands._common import a1
    from atboffice.modules.spreadsheet.commands.read import read_sheets

    listed = read_sheets(session, None)
    chosen = session.selection
    ranges = [a1((rg.min_r, rg.min_c, rg.max_r, rg.max_c)) for rg in chosen.ranges]
    row, column = chosen.active_cell
    return {
        "sheet_count": len(listed["sheets"]),
        "active_sheet": listed["active"],
        "sheets": listed["sheets"],
        "selection": {
            "sheet": listed["active"],
            "active_cell": a1((row, column, row, column)),
            "ranges": ranges,
        },
    }


def _presentation_overview(session: DocumentSession) -> dict[str, Any]:
    from atboffice.modules.presentation.commands.read import list_slides

    listed = list_slides(session, None)
    chosen = session.selection
    return {
        "slide_count": listed["count"],
        "slides": [
            {
                "index": slide["index"],
                "title": slide["title"],
                "layout": slide["layout"],
                "hidden": slide["hidden"],
                "shape_count": slide["shapes"],
                "has_notes": slide["has_notes"],
            }
            for slide in listed["slides"]
        ],
        "selection": {
            "slide": chosen.slide_index,
            "shape_ids": list(chosen.shape_ids),
        },
    }


__all__ = ["document_overview"]
