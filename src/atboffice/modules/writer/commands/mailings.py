# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``quire.mailings.*``: highlight merge fields, rules, match fields, find recipient (#961)."""

from __future__ import annotations

import copy
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any, Literal

from atboffice.control.commands import ERROR_INVALID_PARAMS, CommandError, CommandSpec
from atboffice.control.session import DocumentSession
from atboffice.core.i18n import safe_tr
from atboffice.modules.writer.commands._common import TextRange, fresh, quire, run_props_at
from atboffice.modules.writer.commands.insert import (
    _insert_at_range,
    _tracked,
    field_items,
)
from atboffice.modules.writer.commands.session import WRITER, QuireSession
from atboffice.modules.writer.models.document import (
    Cell,
    Document,
    FieldBeginItem,
    Paragraph,
    Table,
    info,
    reindex,
)
from atboffice.modules.writer.models.field import parse_field_instruction, update_fields
from atboffice.modules.writer.models.mailmerge import ADDRESS_FIELDS, MailMergeEngine
from atboffice.modules.writer.models.merge_rules import (
    NESTED_RE,
    NEXT_CODE,
    OPERATORS,
    Question,
    ask_code,
    if_code,
)
from atboffice.modules.writer.models.position import DocPos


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


@dataclass
class GoToRecordParams:
    """Show the recipient at ``record``, counted from 1 among the included ones."""

    record: int


def go_to_record(session: DocumentSession, params: GoToRecordParams) -> dict[str, Any]:
    q = quire(session)
    _source(q)
    engine = merge_engine(q)
    count = engine.active_record_count()
    if not 1 <= params.record <= count:
        raise CommandError(ERROR_INVALID_PARAMS, f"record must be 1..{count}")
    engine.current_record = params.record - 1
    _show(q)
    return {"record": params.record, "records": count}


@dataclass
class UpdateLabelsParams:
    """No parameters."""


def _label_cells(table: Table) -> list[Cell]:
    """The cells that are labels: as wide as the first one, so not the gaps between them."""
    width = table.rows[0].cells[0].tc_pr.w
    return [
        cell
        for row in table.rows
        for cell in row.cells
        if cell.tc_pr.v_merge != "continue" and abs(cell.tc_pr.w - width) <= 1.0
    ]


def update_labels(session: DocumentSession, params: UpdateLabelsParams) -> dict[str, Any]:
    q = quire(session)
    doc = fresh(q.document)
    table = next((b for b in doc.main.blocks if isinstance(b, Table) and b.rows), None)
    labels = _label_cells(table) if table is not None and table.rows[0].cells else []
    if len(labels) < 2:
        raise CommandError(ERROR_INVALID_PARAMS, safe_tr("请先插入一个表格，每个标签占一个单元格"))
    first, *others = labels
    if any(isinstance(block, Table) for block in first.blocks):
        raise CommandError(ERROR_INVALID_PARAMS, safe_tr("第一个标签中不能包含表格"))

    def mutate() -> None:
        for cell in others:
            blocks = [
                Paragraph(p_pr=copy.deepcopy(p.p_pr), r_pr=copy.deepcopy(p.r_pr), runs=runs)
                for p in first.blocks
                if isinstance(p, Paragraph)
                for runs in [copy.deepcopy(p.runs)]
            ]
            head = blocks[0]
            r_pr = run_props_at(head, 0)
            head.runs[0:0] = field_items(NEXT_CODE, "«Next Record»", r_pr)
            cell.blocks = list(blocks)
        reindex(doc)
        if not info(doc, q.pos.para_id):  # the caret was in a label that was replaced
            q.set_selection(DocPos(first.blocks[0].id, 0))

    q.edit(mutate, "更新标签")
    return {"labels": len(labels)}


@dataclass
class CheckErrorsParams:
    """No parameters."""


def _merge_codes(doc: Document) -> Iterator[str]:
    """The codes of the merge fields in the document, those rules compare included."""
    for story in (doc.main, *doc.hf.values(), *doc.fn.values(), *doc.en.values()):
        for p in story.paras:
            for item in p.runs:
                if isinstance(item, FieldBeginItem):
                    yield item.instr.strip()
                    yield from NESTED_RE.findall(item.instr)


def check_errors(session: DocumentSession, params: CheckErrorsParams) -> dict[str, Any]:
    q = quire(session)
    doc = fresh(q.document)
    source = _source(q)
    engine = merge_engine(q)
    problems: dict[str, None] = {}  # each once, in reading order
    codes = list(_merge_codes(doc))
    if engine.active_record_count() == 0:
        problems[safe_tr("没有可供合并的收件人记录。")] = None
    fields = 0
    for code in codes:
        f = parse_field_instruction(code)
        kind = f.type.upper()
        fields += kind in ("MERGEFIELD", "ADDRESSBLOCK", "GREETINGLINE")
        name = f.args[0] if f.args else ""
        if kind == "MERGEFIELD" and source.find_field_index(name) < 0:
            problems[safe_tr("数据源中没有域“{0}”", name)] = None
        elif kind == "ADDRESSBLOCK" and not any(
            source.find_field_index(n) >= 0 for n in ("Address Line 1", "City", "ZIP Code")
        ):
            problems[safe_tr("数据源中没有地址块需要的地址列")] = None
        elif kind == "GREETINGLINE" and source.find_field_index("Last Name") < 0:
            problems[safe_tr("数据源中没有问候语需要的姓氏列")] = None
    if not fields:
        problems[safe_tr("文档中没有合并域")] = None
    return {"problems": list(problems), "records": engine.active_record_count()}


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
        spec(
            "go_to_record",
            "记录",
            go_to_record,
            GoToRecordParams,
            "Show the data of one recipient.",
            read_only=True,
        ),
        spec(
            "update_labels",
            "更新标签",
            update_labels,
            UpdateLabelsParams,
            "Copy the first label of the table to the others, each for the next recipient.",
            scope="blocks",
        ),
        spec(
            "check_errors",
            "自动检查错误",
            check_errors,
            CheckErrorsParams,
            "Find what would go wrong in the merge, such as fields without a column.",
            read_only=True,
        ),
    ]
