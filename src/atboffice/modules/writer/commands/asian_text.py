# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Home > Phonetic Guide, Enclose Characters, Asian Layout, and Chinese conversion (#929)."""

from __future__ import annotations

import copy
import secrets
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from atboffice.control.commands import ERROR_INVALID_PARAMS, CommandError, CommandSpec
from atboffice.control.session import DocumentSession
from atboffice.modules.writer.commands._common import (
    TextRange,
    doc_range,
    fresh,
    paragraph_at,
    paragraphs_in,
    quire,
    resolve_range,
    run_props_at,
)
from atboffice.modules.writer.commands.format import format_runs
from atboffice.modules.writer.commands.insert import clear_range, insert_items_at
from atboffice.modules.writer.commands.session import WRITER, QuireSession
from atboffice.modules.writer.layout.portions import measure_text_width
from atboffice.modules.writer.layout.shape_text import invalidate_shape_text
from atboffice.modules.writer.models.asian_layout import (
    MAX_COMBINED,
    MAX_TWO_LINES,
    EqItem,
    base_text,
    combined,
    enclosed,
    phonetic,
)
from atboffice.modules.writer.models.document import (
    RubyItem,
    TextItem,
    all_paragraphs,
    drawing_stories,
    ilen,
    normalize,
    plen,
    split_at,
)
from atboffice.modules.writer.models.editing import is_tracking, revision_stamp
from atboffice.modules.writer.models.position import DocPos
from atboffice.modules.writer.models.properties import RunProperties
from atboffice.modules.writer.models.styles import resolve_r_props_readonly
from atboffice.utils.chinese_convert import convert_pieces

#: Longest text one phonetic guide command annotates.
MAX_GUIDED = 200
#: Most characters in an enclosure: one, or two half-width ones ("12").
_MAX_ENCLOSED = 2


def _invalid(message: str, **detail: Any) -> CommandError:
    return CommandError(ERROR_INVALID_PARAMS, message, detail=detail)


# -- the text a command works on -----------------------------------------------------------


def selected_characters(q: QuireSession, start: DocPos, end: DocPos) -> list[tuple[str, Any]]:
    """Each character from ``start`` to ``end`` with its formatting, in one paragraph.

    The text of a phonetic guide or of an enclosed character counts as its characters.

    Raises:
        CommandError: ``invalid_params`` when there is no text, more than one paragraph,
            or something besides text.
    """
    if start.para_id != end.para_id:
        raise _invalid("select text inside one paragraph")
    if start == end:
        raise _invalid("range is empty; select the text to change")
    out: list[tuple[str, Any]] = []
    at = 0
    for item in paragraph_at(q.document, start).runs:
        length = ilen(item)
        first, last = max(start.offset, at) - at, min(end.offset, at + length) - at
        at += length
        if first >= last:
            continue
        text = item.text[first:last] if isinstance(item, TextItem) else base_text(item)
        if text is None or any(c in text for c in "\t\n"):
            raise _invalid("the range holds something besides text")
        r_pr = item.base_r_pr if isinstance(item, RubyItem) else item.r_pr
        if item.r_pr.del_rev is None:
            out += [(c, r_pr) for c in text]
    if not out:
        raise _invalid("range is empty; select the text to change")
    return out


def _size(q: QuireSession, start: DocPos, r_pr: RunProperties) -> float:
    """The size of text with ``r_pr`` in the paragraph of ``start``, styles included."""
    item = TextItem("x", r_pr)
    para = paragraph_at(q.document, start)
    return float(resolve_r_props_readonly(q.document, para, item).sz)


def _clean(r_pr: RunProperties) -> RunProperties:
    out = copy.deepcopy(r_pr)
    out.ins = out.del_rev = out.chg = None
    return out


def _replace(
    q: QuireSession, start: DocPos, end: DocPos, build: Callable[[], list[Any]], label: str
) -> dict[str, Any]:
    """Put the items of ``build`` in place of a range, as a revision when changes are tracked."""
    doc = q.document

    def mutate() -> DocPos:
        items = build()
        if is_tracking(doc):
            stamp = revision_stamp()
            for item in items:
                item.r_pr.ins = copy.copy(stamp)
        # The new items go in first: text removed at the start of a paragraph would take
        # the place they belong to with it.
        length = plen(paragraph_at(doc, end))
        after = insert_items_at(doc, end, items)
        clear_range(doc, start, end)
        para = paragraph_at(doc, end)
        kept = plen(para) - (length - (end.offset - start.offset)) - sum(ilen(i) for i in items)
        normalize(para)
        q.set_selection(DocPos(para.id, start.offset + kept), DocPos(para.id, _end(after, kept)))
        return DocPos(para.id, start.offset + kept)

    def _end(after: DocPos, kept: int) -> int:
        return after.offset - (end.offset - start.offset) + kept

    first = q.edit(mutate, label)
    return {"range": doc_range(doc, first, q.selection.ordered_range(doc)[1])}


# -- phonetic guide ------------------------------------------------------------------------


@dataclass
class PhoneticGuideParams:
    """Show readings above text.

    ``guides`` covers the text of the range in order: ``[text, reading]`` for each part; a
    part with an empty reading loses its guide. ``size`` is the size of the readings in
    points, half that of the text when left out.
    """

    guides: list[list[str]] = field(default_factory=list)
    alignment: Literal["center", "distributeLetter", "distributeSpace", "left", "right"] = (
        "distributeSpace"
    )
    size: float | None = None
    range: TextRange | None = None


def phonetic_guide(session: DocumentSession, params: PhoneticGuideParams) -> dict[str, Any]:
    q = quire(session)
    start, end = resolve_range(q, params.range)
    chars = selected_characters(q, start, end)
    text = "".join(c for c, _r_pr in chars)
    if len(text) > MAX_GUIDED:
        raise _invalid(f"a phonetic guide is for at most {MAX_GUIDED} characters")
    if any(len(g) != 2 for g in params.guides) or "".join(g[0] for g in params.guides) != text:
        raise _invalid("guides must be [text, reading] pairs that make up the text", text=text)
    if params.size is not None and not 1 <= params.size <= 1638:
        raise _invalid("size must be between 1 and 1638 points")

    def build() -> list[Any]:
        items: list[Any] = []
        at = 0
        for base, reading in params.guides:
            if not base:
                continue
            r_pr = _clean(chars[at][1])
            if reading.strip():
                size = _size(q, start, r_pr)
                small = params.size or max(1.0, round(size) / 2.0)
                items.append(phonetic(base, reading.strip(), r_pr, size, small, params.alignment))
            else:
                part = chars[at : at + len(base)]
                items += [TextItem(c, _clean(props)) for c, props in part]
            at += len(base)
        return items

    return _replace(q, start, end, build, "拼音指南")


# -- enclosed and combined characters ------------------------------------------------------


@dataclass
class EncloseParams:
    """Enclose the character of the range, or ``text`` when given, in a shape.

    ``enlarge`` draws the shape round the character at its size; otherwise the character
    shrinks to fit. The enclosure "none" takes one away.
    """

    enclosure: Literal["none", "circle", "square", "triangle", "diamond"] = "circle"
    enlarge: bool = True
    text: str | None = None
    range: TextRange | None = None


def enclose(session: DocumentSession, params: EncloseParams) -> dict[str, Any]:
    q = quire(session)
    start, end = resolve_range(q, params.range)
    if start == end:
        if not params.text:
            raise _invalid("select a character or give text")
        r_pr = _clean(run_props_at(paragraph_at(q.document, start), start.offset))
        text = params.text
    else:
        chars = selected_characters(q, start, end)
        r_pr = _clean(chars[0][1])
        text = params.text or "".join(c for c, _props in chars)
    text = text.strip()
    wide = any(ord(c) >= 0x1100 for c in text)
    if not text or len(text) > (1 if wide else _MAX_ENCLOSED):
        raise _invalid("an enclosure holds one character, or two half-width ones", text=text)
    if any(c in text for c in "()\\,;"):
        raise _invalid("this character cannot be enclosed", text=text)

    def build() -> list[Any]:
        if params.enclosure == "none":
            return [TextItem(text, r_pr)]
        size = _size(q, start, r_pr)
        return [enclosed(text, params.enclosure, r_pr, size, enlarge=params.enlarge)]

    return _replace(q, start, end, build, "带圈字符")


@dataclass
class CombineParams:
    """Combine up to six characters into one; ``remove`` separates them again."""

    remove: bool = False
    range: TextRange | None = None


def combine_characters(session: DocumentSession, params: CombineParams) -> dict[str, Any]:
    q = quire(session)
    start, end = resolve_range(q, params.range)
    chars = selected_characters(q, start, end)
    text = "".join(c for c, _r_pr in chars)
    if params.remove:
        return _replace(q, start, end, lambda: [TextItem(text, _clean(chars[0][1]))], "合并字符")
    if not 2 <= len(text) <= MAX_COMBINED:
        raise _invalid(f"select two to {MAX_COMBINED} characters to combine", text=text)
    if any(c in text for c in "()\\,;"):
        raise _invalid("brackets, commas and backslashes cannot be combined", text=text)
    r_pr = _clean(chars[0][1])
    size = _size(q, start, r_pr)
    return _replace(q, start, end, lambda: [combined(text, r_pr, size)], "合并字符")


# -- two lines in one, fit text ------------------------------------------------------------


def _new_id() -> str:
    """An id that tells the runs of one layout from those of the next."""
    return str(secrets.randbelow(2**31 - 1) + 1)


@dataclass
class TwoLinesParams:
    """Set the text of the range as two small lines in one; ``remove`` undoes it."""

    brackets: Literal["none", "round", "square", "angle", "curly"] = "none"
    remove: bool = False
    range: TextRange | None = None


def two_lines_in_one(session: DocumentSession, params: TwoLinesParams) -> dict[str, Any]:
    q = quire(session)
    start, end = resolve_range(q, params.range)
    chars = selected_characters(q, start, end)
    if not params.remove and len(chars) > MAX_TWO_LINES:
        raise _invalid(f"two lines in one hold at most {MAX_TWO_LINES} characters")
    attrs = None
    if not params.remove:
        attrs = {"id": _new_id(), "combine": "1"}
        if params.brackets != "none":
            attrs["combineBrackets"] = params.brackets

    def apply(r_pr: RunProperties) -> None:
        r_pr.ea_layout = attrs
        r_pr.fit_text = None

    return _format(q, start, end, apply, "双行合一")


@dataclass
class FitTextParams:
    """Fit the text of the range into ``width`` points; without a width it is let go."""

    width: float | None = None
    range: TextRange | None = None


def text_width(q: QuireSession, start: DocPos, end: DocPos) -> float:
    """The natural width of a range in points."""
    para, total, at = paragraph_at(q.document, start), 0.0, 0
    for item in para.runs:
        length = ilen(item)
        first, last = max(start.offset, at) - at, min(end.offset, at + length) - at
        at += length
        if first < last and isinstance(item, TextItem):
            props = resolve_r_props_readonly(q.document, para, item)
            for c in item.text[first:last]:
                family = props.font_ea if ord(c) >= 0x2E80 else props.font
                total += measure_text_width(c, props.sz, family, bold=props.b, italic=props.i)
    return total


def fit_text(session: DocumentSession, params: FitTextParams) -> dict[str, Any]:
    q = quire(session)
    start, end = resolve_range(q, params.range)
    chars = selected_characters(q, start, end)
    if params.width is not None:
        if not 1 <= params.width <= 1584:
            raise _invalid("width must be between 1 and 1584 points")
        if len(chars) > MAX_TWO_LINES:
            raise _invalid(f"at most {MAX_TWO_LINES} characters can be fitted")
    attrs = None
    if params.width is not None:
        attrs = {"val": str(round(params.width * 20.0)), "id": _new_id()}

    def apply(r_pr: RunProperties) -> None:
        r_pr.fit_text = attrs
        r_pr.ea_layout = None

    return _format(q, start, end, apply, "调整宽度")


def _format(
    q: QuireSession, start: DocPos, end: DocPos, apply: Callable[[Any], None], label: str
) -> dict[str, Any]:
    stamp = revision_stamp() if is_tracking(q.document) else None

    def tracked(r_pr: RunProperties) -> None:
        if stamp is not None and r_pr.chg is None:
            old = {k: v for k, v in vars(r_pr).items() if k not in ("ins", "del_rev", "chg")}
            r_pr.chg = copy.copy(stamp)
            r_pr.chg.old = copy.deepcopy(old)
        apply(r_pr)

    count = q.edit(lambda: format_runs(q.document, start, end, tracked), label)
    return {"range": doc_range(q.document, start, end), "runs": count or 0}


# -- Simplified and Traditional Chinese ------------------------------------------------------


@dataclass
class ConvertChineseParams:
    """Convert text ``to`` "traditional" or "simplified" Chinese.

    ``everything`` converts the whole document with its headers, footers, notes, comments
    and text boxes; otherwise the range, or the selection. Characters are converted one for
    one, so formatting stays and nothing is marked as a tracked change.
    """

    to: Literal["traditional", "simplified"]
    everything: bool = False
    range: TextRange | None = None


def convert_chinese(session: DocumentSession, params: ConvertChineseParams) -> dict[str, Any]:
    q = quire(session)
    doc = fresh(q.document)
    if params.everything:
        paras = all_paragraphs(doc, all_stories=True)
        paras += [p for _owner, story in drawing_stories(doc) for p in story.paras]
        spans = [(p, 0, plen(p)) for p in paras]
    else:
        start, end = resolve_range(q, params.range)
        if start == end:
            raise _invalid("range is empty; select the text to convert")
        spans = [
            (
                p,
                start.offset if p.id == start.para_id else 0,
                end.offset if p.id == end.para_id else plen(p),
            )
            for p in paragraphs_in(doc, start, end)
        ]

    def mutate() -> int | bool:
        changed = {p.id: _convert_paragraph(p, a, b, params.to) for p, a, b in spans}
        for owner, story in drawing_stories(doc):
            if any(changed.get(p.id) for p in story.paras):
                invalidate_shape_text(owner)
                owner._story_edited = True  # the writer copies the file's text otherwise
        return sum(changed.values()) or False

    changed = q.edit(mutate, "简繁转换")
    return {"changed": int(changed or 0)}


def _convert_paragraph(p: Any, start: int, end: int, to: str) -> int:
    """Convert the characters ``start``..``end``; the whole paragraph decides how."""
    if not any(isinstance(i, (TextItem, RubyItem, EqItem)) for i in p.runs):
        return 0
    if start > 0 or end < plen(p):
        split_at(p, start)
        split_at(p, end)
    items = [i for i in p.runs if isinstance(i, (TextItem, RubyItem))]
    texts = [i.text if isinstance(i, TextItem) else i.base for i in items]
    new = dict(zip(map(id, items), convert_pieces(texts, to)))
    changed = at = 0
    for item in p.runs:
        length = ilen(item)
        inside = start <= at and at + length <= end
        at += length
        if isinstance(item, EqItem) and inside:
            codes = [code for code, _r_pr in item.parts]
            converted = convert_pieces(codes, to)
            if converted != codes:
                changed += 1
                item.parts = [(c, r_pr) for c, (_old, r_pr) in zip(converted, item.parts)]
            continue
        text = new.get(id(item))
        if text is None or not inside:
            continue
        old = item.text if isinstance(item, TextItem) else item.base
        if text != old:
            changed += 1
            setattr(item, "text" if isinstance(item, TextItem) else "base", text)
    normalize(p)
    return changed


def commands() -> list[CommandSpec]:
    rows: tuple[tuple[str, str, Any, type, str], ...] = (
        (
            "quire.text.phonetic_guide",
            "拼音指南",
            phonetic_guide,
            PhoneticGuideParams,
            "Show readings such as pinyin above characters, or remove them.",
        ),
        (
            "quire.text.enclose",
            "带圈字符",
            enclose,
            EncloseParams,
            "Put a circle, square, triangle or diamond around a character.",
        ),
        (
            "quire.text.combine_characters",
            "合并字符",
            combine_characters,
            CombineParams,
            "Combine up to six characters into the space of one.",
        ),
        (
            "quire.text.two_lines_in_one",
            "双行合一",
            two_lines_in_one,
            TwoLinesParams,
            "Set text as two small lines within one line.",
        ),
        (
            "quire.text.fit_width",
            "调整宽度",
            fit_text,
            FitTextParams,
            "Space characters so that they fill a given width.",
        ),
        (
            "quire.text.convert_chinese",
            "简繁转换",
            convert_chinese,
            ConvertChineseParams,
            "Convert text between Simplified and Traditional Chinese characters.",
        ),
    )
    return [
        CommandSpec(
            name=name,
            label=label,
            run=run,
            params_model=model,
            kind=WRITER,
            summary=summary,
            scope="blocks",
        )
        for name, label, run, model, summary in rows
    ]
