# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``quire.text.insert``: typing, as one command for the keyboard, the IME and agents (#700).

Typed text is recorded the way the canvas always recorded keystrokes: a sliced
undo step labelled "键入" that merges with the next keystroke until a word
ends, so typing a sentence and pressing Undo removes one word at a time
whether the text came from the keyboard or from an agent. The command
therefore records its own step (``undoable=False`` keeps the bus from wrapping
it in a macro, which would stop the merge) and the bus only commits.

With a window bound, the canvas types the text itself (smart quotes,
AutoCorrect, overtype and the pending format all stay the canvas's); headless,
the text goes in with the formatting at the caret.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from atboffice.control.commands import ERROR_INVALID_PARAMS, CommandError, CommandSpec
from atboffice.control.session import DocumentSession
from atboffice.modules.writer.commands._common import (
    TextRange,
    paragraph_at,
    quire,
    resolve_range,
    run_props_at,
)
from atboffice.modules.writer.commands.insert import MAX_TEXT, clear_range
from atboffice.modules.writer.commands.session import WRITER, QuireSession
from atboffice.modules.writer.models.document import Paragraph, plen, reindex
from atboffice.modules.writer.models.editing import (
    insert_text_in_paragraph,
    is_tracking,
    revision_stamp,
)
from atboffice.modules.writer.models.position import DocPos
from atboffice.modules.writer.models.properties import RunProperties

#: Characters typing cannot carry; they are paragraph breaks and tabs.
_NOT_TYPED = ("\n", "\r", "\t", "\x0b", "\x0c")

#: The undo label typing steps share; the recorder merges steps with it by word.
TYPING_LABEL = "键入"


@dataclass
class TypeTextParams:
    """Type ``text`` at the range (the selection when left out), replacing it.

    With ``at_end`` the text goes to the end of the document instead, as Word's
    ``Content.InsertAfter`` puts it: into the last paragraph of the main text, or into a
    new one below when the document ends with a table.
    """

    text: str
    range: TextRange | None = None
    at_end: bool = False


def check_typed(text: str) -> None:
    """Raise ``invalid_params`` for text that typing cannot carry."""
    if not text:
        raise CommandError(ERROR_INVALID_PARAMS, "text must not be empty")
    if len(text) > MAX_TEXT:
        raise CommandError(ERROR_INVALID_PARAMS, f"text is longer than {MAX_TEXT} characters")
    if any(ch in text for ch in _NOT_TYPED):
        raise CommandError(
            ERROR_INVALID_PARAMS,
            "typed text is one line without tabs; use quire.insert.text for tabs and line "
            "breaks, or quire.insert.paragraphs for new paragraphs",
        )


def type_headless(q: QuireSession, text: str) -> DocPos:
    """Type ``text`` over the selection of a session with no window; returns the caret."""
    doc = q.document
    start, end = q.selection.ordered_range(doc)
    pos = clear_range(doc, start, end) if start != end else start
    p = paragraph_at(doc, pos)
    r_pr = None
    if is_tracking(doc):
        r_pr = run_props_at(p, pos.offset)
        r_pr.del_rev = None
        r_pr.ins = revision_stamp()
    insert_text_in_paragraph(p, pos.offset, text, r_pr=r_pr)
    after = DocPos(p.id, pos.offset + len(text))
    q.set_selection(after)
    return after


def _type_below_last_table(q: QuireSession, text: str) -> DocPos:
    """Add a paragraph holding ``text`` at the end of the document, as one undo step."""
    doc = q.document
    para = Paragraph()

    def mutate() -> None:
        doc.main.blocks.append(para)
        reindex(doc)
        r_pr = None
        if is_tracking(doc):
            r_pr = RunProperties()
            r_pr.ins = revision_stamp()
        insert_text_in_paragraph(para, 0, text, r_pr=r_pr)

    q.edit(mutate, TYPING_LABEL)
    after = DocPos(para.id, len(text))
    q.set_selection(after)
    return after


def _typed(q: QuireSession, text: str, after: DocPos) -> dict[str, Any]:
    para = q.paragraph(after.para_id)
    index = para._o if para is not None else 0
    return {"inserted": len(text), "caret": [index, after.offset]}


def type_text(session: DocumentSession, params: TypeTextParams) -> dict[str, Any]:
    q = quire(session)
    check_typed(params.text)
    if params.at_end:
        if params.range is not None:
            raise CommandError(ERROR_INVALID_PARAMS, "give either range or at_end, not both")
        last = q.document.main.blocks[-1] if q.document.main.blocks else None
        if not isinstance(last, Paragraph):
            return _typed(q, params.text, _type_below_last_table(q, params.text))
        q.set_selection(DocPos(last.id, plen(last)))
    if params.range is not None:
        start, end = resolve_range(q, params.range)
        q.set_selection(start, end)
    host = q.view_host
    if host is None and params.range is None:
        q.clamp_selection()
    if host is not None:
        host.type_text(params.text)
        after = q.pos
    else:
        with q.record_text(TYPING_LABEL, in_place=True):
            after = type_headless(q, params.text)
    return _typed(q, params.text, after)


def commands() -> list[CommandSpec]:
    return [
        CommandSpec(
            name="quire.text.insert",
            label=TYPING_LABEL,
            run=type_text,
            params_model=TypeTextParams,
            undoable=False,  # records its own word-merged typing step
            kind=WRITER,
            summary="Type text at a range, the caret or the end; undo removes it a word at a time.",
            scope="blocks",
        )
    ]
