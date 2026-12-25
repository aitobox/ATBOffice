# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``quire.mailings.*``: highlight merge fields, rules, match fields, find recipient (#961)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Literal

from atboffice.control.commands import ERROR_INVALID_PARAMS, CommandError, CommandSpec
from atboffice.control.session import DocumentSession
from atboffice.core.i18n import safe_tr
from atboffice.modules.writer.commands._common import TextRange, quire
from atboffice.modules.writer.commands.insert import (
    _insert_at_range,
    _tracked,
    field_items,
)
from atboffice.modules.writer.commands.session import WRITER, QuireSession
from atboffice.modules.writer.models.field import update_fields
from atboffice.modules.writer.models.mailmerge import ADDRESS_FIELDS, MailMergeEngine
from atboffice.modules.writer.models.merge_rules import (
    NEXT_CODE,
    OPERATORS,
    Question,
    ask_code,
    if_code,
)


def merge_engine(q: QuireSession) -> MailMergeEngine:
    """The mail merge of the document; the window's while one shows it."""
    engine = getattr(q.document, "mailmerge_engine", None)
    if engine is None:
        engine = MailMergeEngine()
        q.document.mailmerge_engine = engine  # type: ignore[attr-defined]
    return engine


def _source(q: QuireSession) -> Any:
    source = merge_engine(q).data_source
    if source is None:
        raise CommandError(ERROR_INVALID_PARAMS, safe_tr("请先打开邮件合并数据源"))
    return source


def _show(q: QuireSession) -> None:
    """Show what the fields say now. Merged data is a view of the document, not an edit."""
    if merge_engine(q).preview:
        update_fields(q.document)
    if q.view_host is not None:
        q.view_host.refresh_layout()
    else:
        q.layout.invalidate()


@dataclass
class HighlightParams:
    """Shade the merge fields on the screen (``on``), or stop."""

    on: bool = True


def highlight_fields(session: DocumentSession, params: HighlightParams) -> dict[str, Any]:
    q = quire(session)
    merge_engine(q).highlight = params.on
    if q.view_host is not None:
        q.view_host.viewport().update()
    return {"on": params.on}


@dataclass
class RuleParams:
    """Insert a rule: ``if``, ``next`` (go on with the next record) or ``ask``.

    ``if`` compares the merge field ``field`` with ``value`` and shows ``then`` or
    ``otherwise``. ``ask`` asks ``prompt`` when merging and keeps the answer in ``bookmark``;
    ``show`` also inserts the answer here.
    """

    kind: Literal["if", "next", "ask"]
    field: str = ""
    operator: Literal["=", "<>", "<", ">", "<=", ">="] = "="
    value: str = ""
    then: str = ""
    otherwise: str = ""
    bookmark: str = ""
    prompt: str = ""
    default: str = ""
    show: bool = True
    range: TextRange | None = None


def insert_rule(session: DocumentSession, params: RuleParams) -> dict[str, Any]:
    q = quire(session)
    codes: list[tuple[str, str]]
    if params.kind == "if":
        name = params.field.strip()
        if not name or re.search(r'["{}\\]', name):
            raise CommandError(ERROR_INVALID_PARAMS, "field must be the name of a merge field")
        assert params.operator in OPERATORS
        code = if_code(name, params.operator, params.value, params.then, params.otherwise)
        codes = [(code, merge_engine(q).evaluate_merge_instruction(code))]
    elif params.kind == "next":
        codes = [(NEXT_CODE, "«Next Record»")]
    else:
        if not re.fullmatch(r"[^\W\d]\w{0,39}", params.bookmark):
            raise CommandError(
                ERROR_INVALID_PARAMS,
                safe_tr("书签名必须以字母开头，且只能包含字母、数字和下划线。"),
            )
        codes = [(ask_code(Question(params.bookmark, params.prompt, params.default)), "")]
        if params.show:
            codes.append((f"REF {params.bookmark}", params.default or f"«{params.bookmark}»"))
    done = _insert_at_range(
        q,
        params.range,
        lambda r_pr, doc: [
            item for code, text in codes for item in field_items(code, text, _tracked(doc, r_pr))
        ],
        "插入规则",
    )
    return {**done, "codes": [code for code, _text in codes]}


@dataclass
class MatchFieldsParams:
    """Tell which column holds what Word calls ``First Name``, ``City`` and so on.

    ``mapping`` maps such a name to a column of the data source, or to "" for none. Names
    left out are matched by name.
    """

    mapping: dict[str, str] = field(default_factory=dict)


def match_fields(session: DocumentSession, params: MatchFieldsParams) -> dict[str, Any]:
    q = quire(session)
    source = _source(q)
    unknown = [n for n in params.mapping if n not in ADDRESS_FIELDS]
    missing = [c for c in params.mapping.values() if c and c not in source.fields]
    if unknown or missing:
        raise CommandError(
            ERROR_INVALID_PARAMS,
            f"unknown field names {unknown} or columns {missing}",
            detail={"names": ADDRESS_FIELDS, "columns": source.fields},
        )
    source.field_map = dict(params.mapping)
    _show(q)
    return {"mapping": dict(source.field_map)}


@dataclass
class FindRecipientParams:
    """Go to the next recipient with ``text`` in the column ``field``, or in any column."""

    text: str
    field: str = ""


def find_recipient(session: DocumentSession, params: FindRecipientParams) -> dict[str, Any]:
    q = quire(session)
    source = _source(q)
    if not params.text.strip():
        raise CommandError(ERROR_INVALID_PARAMS, "text must not be empty")
    if params.field and params.field not in source.fields:
        raise CommandError(
            ERROR_INVALID_PARAMS, "no such column", detail={"columns": source.fields}
        )
    engine = merge_engine(q)
    position = source.find_record(params.text, params.field, engine.current_record)
    if position < 0:
        return {"found": False}
    engine.current_record = position
    _show(q)
    return {"found": True, "record": position + 1}


def commands() -> list[CommandSpec]:
    def spec(name: str, label: str, run: Any, model: type, summary: str, **kw: Any) -> CommandSpec:
        return CommandSpec(
            name=f"quire.mailings.{name}",
            label=label,
            run=run,
            params_model=model,
            kind=WRITER,
            summary=summary,
            **kw,
        )

    return [
        spec(
            "highlight_fields",
            "突出显示合并域",
            highlight_fields,
            HighlightParams,
            "Shade the merge fields on the screen, or stop.",
            read_only=True,
        ),
        spec(
            "insert_rule",
            "插入规则",
            insert_rule,
            RuleParams,
            "Insert an If...Then...Else, Next Record or Ask rule of a mail merge.",
            scope="blocks",
        ),
        spec(
            "match_fields",
            "匹配域",
            match_fields,
            MatchFieldsParams,
            "Say which columns of the data source hold the parts of an address.",
            read_only=True,
        ),
        spec(
            "find_recipient",
            "查找收件人",
            find_recipient,
            FindRecipientParams,
            "Go to the next recipient whose record has a text.",
            read_only=True,
        ),
    ]
