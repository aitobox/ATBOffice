# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Insert > Cover Page, Quick Parts and Signature Line, and the text to translate (#961)."""

from __future__ import annotations

import datetime
import json
import logging
from dataclasses import dataclass
from typing import Any, Literal

from atboffice.control.commands import ERROR_INVALID_PARAMS, CommandError, CommandSpec
from atboffice.control.session import DocumentSession
from atboffice.core.i18n import safe_tr
from atboffice.core.settings import get_app_settings
from atboffice.modules.writer.commands._common import (
    TextRange,
    fresh,
    paragraph_at,
    paragraphs_in,
    quire,
    resolve_range,
)
from atboffice.modules.writer.commands.insert import (
    _insert_at_range,
    _tracked,
    field_items,
    text_items,
)
from atboffice.modules.writer.commands.session import WRITER
from atboffice.modules.writer.models import cover_page
from atboffice.modules.writer.models.document import Paragraph, TextItem, plen
from atboffice.modules.writer.models.position import DocPos
from atboffice.modules.writer.models.properties import BorderProperties, RunProperties
from atboffice.modules.writer.models.table import create_simple_table, insert_table_at

logger = logging.getLogger(__name__)

#: Where the person's Quick Parts are kept, as JSON of name -> text.
BLOCKS_KEY = "quire/building_blocks"
#: Document property -> code of the field that shows it, and its name.
PROPERTY_FIELDS: dict[str, tuple[str, str]] = {
    "title": ("TITLE", "文档标题"),
    "subject": ("SUBJECT", "文档主旨"),
    "author": ("AUTHOR", "文档作者"),
    "keywords": ("KEYWORDS", "关键词"),
    "comments": ("COMMENTS", "文档备注"),
}
#: Width of a signature line in points: Word's is 192 pt.
SIGNATURE_WIDTH = 192.0


def _invalid(message: str, **detail: Any) -> CommandError:
    return CommandError(ERROR_INVALID_PARAMS, message, detail=detail or None)


# -- cover page ------------------------------------------------------------------------


@dataclass
class CoverPageParams:
    """Put a cover page before the text. Texts left out are placeholders to type over."""

    design: Literal["classic", "sideline", "banded"] = "classic"
    title: str = ""
    subtitle: str = ""
    author: str = ""
    company: str = ""


@dataclass
class RemoveCoverPageParams:
    """No parameters."""


def insert_cover_page(session: DocumentSession, params: CoverPageParams) -> dict[str, Any]:
    q = quire(session)
    texts = {
        "company": params.company,
        "title": params.title or safe_tr("[文档标题]"),
        "subtitle": params.subtitle or safe_tr("[文档副标题]"),
        "author": params.author or safe_tr("[作者]"),
        "date": datetime.date.today().isoformat(),
    }

    def mutate() -> None:
        title = cover_page.insert_cover_page(q.document, params.design, texts)
        q.set_selection(DocPos(title.id, 0), DocPos(title.id, plen(title)))

    q.edit(mutate, "插入封面")
    return {"design": params.design}


def remove_cover_page(session: DocumentSession, params: RemoveCoverPageParams) -> dict[str, Any]:
    q = quire(session)
    return {"removed": bool(q.edit(lambda: cover_page.remove_cover_page(q.document), "删除封面"))}


# -- signature line --------------------------------------------------------------------


@dataclass
class SignatureLineParams:
    """A line to sign on, with who is to sign below it. It is not a digital signature."""

    signer: str = ""
    title: str = ""
    email: str = ""
    range: TextRange | None = None


def insert_signature_line(session: DocumentSession, params: SignatureLineParams) -> dict[str, Any]:
    q = quire(session)
    _start, end = resolve_range(q, params.range)
    doc = fresh(q.document)
    para = paragraph_at(doc, end)
    below = [t.strip() for t in (params.signer, params.title, params.email) if t.strip()]

    def mutate() -> bool:
        table = create_simple_table(2, 1, width=SIGNATURE_WIDTH)
        table.tbl_pr.style = "TableNormal"
        table.tbl_pr.borders = {}
        line, names = (row.cells[0] for row in table.rows)
        line.tc_pr.borders = {"bottom": BorderProperties("single", 0.75, "auto")}
        mark = RunProperties()
        mark.sz = 16.0
        first = Paragraph(runs=[TextItem("X", mark)])
        first.p_pr.sp.before = 24.0
        first.p_pr.keep_next = True
        line.blocks = [first]
        names.blocks = [Paragraph(runs=[TextItem(text)]) for text in below] or [Paragraph()]
        if not insert_table_at(doc, para, end.offset, table):
            return False
        q.set_selection(DocPos(first.id, plen(first)))
        return True

    return {"inserted": q.edit(mutate, "插入签名行") is not False, "lines": below}


# -- quick parts -----------------------------------------------------------------------


@dataclass
class DocumentPropertyParams:
    """A field that shows a document property; ``value`` is what it shows until updated."""

    property: Literal["title", "subject", "author", "keywords", "comments"]
    value: str = ""
    range: TextRange | None = None


@dataclass
class BuildingBlockParams:
    """Insert the Quick Part saved as ``name``."""

    name: str
    range: TextRange | None = None


@dataclass
class SaveBuildingBlockParams:
    """Save ``text``, or the text of the range, as a Quick Part for every document."""

    name: str
    text: str = ""
    range: TextRange | None = None


@dataclass
class DeleteBuildingBlockParams:
    """Delete the Quick Part saved as ``name``."""

    name: str


def building_blocks() -> dict[str, str]:
    """The Quick Parts the person saved: name -> text."""
    try:
        saved = json.loads(get_app_settings().get_value(BLOCKS_KEY, "") or "{}")
    except ValueError:
        logger.warning("The saved Quick Parts cannot be read; starting over", exc_info=True)
        return {}
    return {str(k): str(v) for k, v in saved.items()} if isinstance(saved, dict) else {}


def _store(blocks: dict[str, str]) -> None:
    get_app_settings().set_value(BLOCKS_KEY, json.dumps(blocks, ensure_ascii=False))


def range_text(session: DocumentSession, rng: TextRange | None) -> str:
    """The text of a range, a line per paragraph."""
    q = quire(session)
    start, end = resolve_range(q, rng)
    lines = []
    for p in paragraphs_in(q.document, start, end):
        text = "".join(_shown(item) for item in p.runs)
        last = end.offset if p.id == end.para_id else len(text)
        lines.append(text[start.offset if p.id == start.para_id else 0 : last])
    return "\n".join(lines)


def _shown(item: Any) -> str:
    """The text of a run item, as long as the item is in positions."""
    from atboffice.modules.writer.models.document import ilen

    if item.t == "text":
        return str(item.text)
    return {"tab": "\t", "br": "\n"}.get(item.t, " ") * ilen(item)


def insert_document_property(
    session: DocumentSession, params: DocumentPropertyParams
) -> dict[str, Any]:
    q = quire(session)
    code, label = PROPERTY_FIELDS[params.property]
    shown = params.value or f"[{safe_tr(label)}]"
    return _insert_at_range(
        q,
        params.range,
        lambda r_pr, doc: field_items(code, shown, _tracked(doc, r_pr)),
        "插入文档属性",
    )


def insert_building_block(session: DocumentSession, params: BuildingBlockParams) -> dict[str, Any]:
    q = quire(session)
    text = building_blocks().get(params.name)
    if text is None:
        raise _invalid("no such building block", names=sorted(building_blocks()))
    return _insert_at_range(
        q,
        params.range,
        lambda r_pr, doc: text_items(text, _tracked(doc, r_pr)),
        "插入文档部件",
    )


def save_building_block(
    session: DocumentSession, params: SaveBuildingBlockParams
) -> dict[str, Any]:
    name = params.name.strip()
    text = params.text or range_text(session, params.range)
    if not name or not text.strip():
        raise _invalid("a building block needs a name and a text")
    _store({**building_blocks(), name: text})
    return {"name": name, "length": len(text)}


def delete_building_block(
    session: DocumentSession, params: DeleteBuildingBlockParams
) -> dict[str, Any]:
    blocks = building_blocks()
    if blocks.pop(params.name, None) is None:
        raise _invalid("no such building block", names=sorted(blocks))
    _store(blocks)
    return {"name": params.name}


# -- translate -------------------------------------------------------------------------


@dataclass
class TranslationTextParams:
    """The text to translate: the ``selection`` (or range), or the body of the document."""

    scope: Literal["selection", "document"] = "selection"
    range: TextRange | None = None


def translation_text(session: DocumentSession, params: TranslationTextParams) -> dict[str, Any]:
    q = quire(session)
    if params.scope == "document":
        paras = fresh(q.document).main.paras
        return {"text": "\n".join("".join(_shown(i) for i in p.runs) for p in paras)}
    return {"text": range_text(session, params.range)}


def commands() -> list[CommandSpec]:
    rows: tuple[tuple[str, str, Any, type, str, dict[str, Any]], ...] = (
        (
            "insert.cover_page",
            "插入封面",
            insert_cover_page,
            CoverPageParams,
            "Put a cover page before the text, in place of the one that is there.",
            {"scope": "blocks"},
        ),
        (
            "insert.remove_cover_page",
            "删除封面",
            remove_cover_page,
            RemoveCoverPageParams,
            "Remove the cover page.",
            {"scope": "blocks"},
        ),
        (
            "insert.signature_line",
            "插入签名行",
            insert_signature_line,
            SignatureLineParams,
            "Insert a line to sign on, with the name, title and address of the signer.",
            {"scope": "blocks"},
        ),
        (
            "insert.document_property",
            "插入文档属性",
            insert_document_property,
            DocumentPropertyParams,
            "Insert a field that shows a property of the document, such as its title.",
            {"scope": "blocks"},
        ),
        (
            "insert.building_block",
            "插入文档部件",
            insert_building_block,
            BuildingBlockParams,
            "Insert a saved Quick Part.",
            {"scope": "blocks"},
        ),
        (
            "building_block.save",
            "保存文档部件",
            save_building_block,
            SaveBuildingBlockParams,
            "Save text as a Quick Part that every document can insert.",
            {"read_only": True},
        ),
        (
            "building_block.delete",
            "删除文档部件",
            delete_building_block,
            DeleteBuildingBlockParams,
            "Delete a saved Quick Part.",
            {"read_only": True},
        ),
        (
            "review.translation_text",
            "翻译",
            translation_text,
            TranslationTextParams,
            "Read the text of the selection or the whole document, to translate it.",
            {"read_only": True},
        ),
    )
    return [
        CommandSpec(
            name=f"quire.{name}",
            label=label,
            run=run,
            params_model=model,
            kind=WRITER,
            summary=summary,
            **kw,
        )
        for name, label, run, model, summary, kw in rows
    ]
