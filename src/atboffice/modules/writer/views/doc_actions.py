# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Document-model operations behind Quire's dialogs and toolbar commands.

Each function mutates ``canvas.doc`` at the caret. Callers wrap them in
``WriterCanvasView.run_undoable`` so every command is one undo step.
"""

from __future__ import annotations

import copy
import datetime as _dt
import os
import re
import uuid
from typing import Any

from atboffice.core.i18n import safe_tr
from atboffice.modules.writer.models.document import (
    BookmarkEndItem,
    BookmarkStartItem,
    BreakItem,
    FieldBeginItem,
    FieldEndItem,
    FieldSeparateItem,
    NoteRefItem,
    Paragraph,
    Story,
    TabItem,
    Table,
    TextItem,
    ilen,
    paras_between,
    plen,
    reindex,
)
from atboffice.modules.writer.models.document import plain_text as ptext
from atboffice.modules.writer.models.properties import RunProperties
from atboffice.modules.writer.views.caret_controller import DocPos, Selection, split_paragraph

# ---------------------------------------------------------------------------
# Caret helpers
# ---------------------------------------------------------------------------


def current_paragraph(canvas: Any) -> Paragraph | None:
    return canvas.controller._paragraph_by_id(canvas.controller.pos.para_id)


def _story_blocks_of(canvas: Any, para: Paragraph) -> list[Any]:
    """The block list (body, table cell, header...) that directly holds ``para``."""
    from atboffice.modules.writer.models.document import info

    inf = info(canvas.doc, para.id)
    parents = (inf or {}).get("parents") or []
    for parent in reversed(parents):
        if isinstance(parent, dict) and parent.get("cell") is not None:
            return parent["cell"].blocks
    story = (inf or {}).get("story")
    return story.blocks if story is not None else canvas.doc.main.blocks


def _split_runs_at(p: Paragraph, offset: int) -> int:
    """Split ``p``'s runs so a run boundary falls at ``offset``; return its run index."""
    cur = 0
    for i, it in enumerate(p.runs):
        n = ilen(it)
        if offset == cur:
            return i
        if it.t == "text" and cur < offset < cur + n:
            local = offset - cur
            tail = TextItem(it.text[local:], copy.deepcopy(it.r_pr))
            it.text = it.text[:local]
            p.runs.insert(i + 1, tail)
            return i + 1
        cur += n
    return len(p.runs)


def _caret_r_pr(p: Paragraph, offset: int) -> RunProperties:
    cur = 0
    for it in p.runs:
        n = ilen(it)
        if cur <= offset <= cur + n and it.t == "text":
            return copy.deepcopy(it.r_pr)
        cur += n
    return copy.deepcopy(p.runs[-1].r_pr if p.runs else p.r_pr)


def selection_run_props(canvas: Any) -> list[RunProperties]:
    """The formatting of every text run the selection covers (the caret run when collapsed)."""
    ctrl = canvas.controller
    if ctrl.selection.is_collapsed:
        p = current_paragraph(canvas)
        return [] if p is None else [_caret_r_pr(p, ctrl.pos.offset)]
    start, end = ctrl.selection.ordered_range(canvas.doc)
    out: list[RunProperties] = []
    for p in canvas._get_selected_paragraphs():
        s = start.offset if p.id == start.para_id else 0
        e = end.offset if p.id == end.para_id else None
        cur = 0
        for it in p.runs:
            n = ilen(it)
            if it.t == "text" and n and cur + n > s and (e is None or cur < e):
                out.append(it.r_pr or RunProperties())
            cur += n
    return out


# Font dialog fields, grouped so a changed value carries its tri-state/explicit partner.
_FONT_FIELD_GROUPS: tuple[tuple[str, ...], ...] = (
    ("font",),
    ("font_ea",),
    ("font_cs",),
    ("sz",),
    ("b", "b_off"),
    ("i", "i_off"),
    ("u",),
    ("color",),
    ("vert",),
    ("strike", "strike_off"),
    ("dstrike", "dstrike_off"),
    ("caps", "caps_off"),
    ("small_caps", "small_caps_off"),
    ("spacing",),
    ("highlight",),
    ("kern",),
    ("vanish", "vanish_off"),
    ("w_scale", "w_scale_explicit"),
    ("position",),
)

MIXED_FONT_FIELDS = ("font", "font_ea", "sz")


def mixed_font_fields(props: list[RunProperties]) -> set[str]:
    """The Font dialog fields whose value differs across ``props``."""
    return {f for f in MIXED_FONT_FIELDS if len({getattr(r, f, None) for r in props}) > 1}


def changed_font_fields(baseline: Any, new: Any) -> list[str]:
    """Fields the person changed in the Font dialog (``baseline`` = the dialog untouched)."""
    out: list[str] = []
    for group in _FONT_FIELD_GROUPS:
        if any(getattr(baseline, f, None) != getattr(new, f, None) for f in group):
            out.extend(f for f in group if hasattr(new, f))
    return out


_PARA_SCALARS = (
    "jc",
    "outline_level",
    "keep_next",
    "keep_lines",
    "page_break_before",
    "widow_control",
    "contextual",
    "snap_to_grid",
    "kinsoku",
    "word_wrap",
    "overflow_punct",
    "top_line_punct",
    "auto_space_de",
    "auto_space_dn",
)


def apply_paragraph_changes(paras: list[Paragraph], baseline: Any, new: Any) -> None:
    """Write only what changed between the untouched Paragraph dialog and its result.

    Each paragraph keeps its own tabs, indents, spacing and ``*_explicit`` / auto flags
    except for the values the person edited (#578).
    """
    from atboffice.modules.writer.models.properties import IndentProperties, SpacingProperties

    names = [n for n in _PARA_SCALARS if getattr(baseline, n) != getattr(new, n)]
    b_ind, n_ind = baseline.ind or IndentProperties(), new.ind or IndentProperties()
    ind = [a for a in ("left", "right", "first_line") if getattr(b_ind, a) != getattr(n_ind, a)]
    b_sp, n_sp = baseline.sp or SpacingProperties(), new.sp or SpacingProperties()
    sp = [a for a in ("before", "after") if getattr(b_sp, a) != getattr(n_sp, a)]
    line = (b_sp.line, b_sp.line_rule) != (n_sp.line, n_sp.line_rule)
    tabs = baseline.tabs != new.tabs
    for p in paras:
        for name in names:
            setattr(p.p_pr, name, copy.deepcopy(getattr(new, name)))
            if name == "jc":
                p.p_pr.jc_explicit = True
        if ind:
            if p.p_pr.ind is None:
                p.p_pr.ind = IndentProperties()
            for a in ind:
                setattr(p.p_pr.ind, a, getattr(n_ind, a))
                setattr(p.p_pr.ind, f"{a}_explicit", True)
        if sp or line:
            if p.p_pr.sp is None:
                p.p_pr.sp = SpacingProperties()
            for a in sp:
                setattr(p.p_pr.sp, a, getattr(n_sp, a))
                setattr(p.p_pr.sp, f"{a}_explicit", True)
                setattr(p.p_pr.sp, f"{a}_auto", False)
            if line:
                p.p_pr.sp.line, p.p_pr.sp.line_rule = n_sp.line, n_sp.line_rule
                p.p_pr.sp.line_explicit = p.p_pr.sp.line_rule_explicit = True
        if tabs:
            p.p_pr.tabs = copy.deepcopy(new.tabs)


def insert_items(canvas: Any, items: list[Any]) -> None:
    """Insert inline run items at the caret and move the caret after them."""
    ctrl = canvas.controller
    if not ctrl.selection.is_collapsed:
        ctrl.delete_selection()
    p = current_paragraph(canvas)
    if p is None:
        return
    idx = _split_runs_at(p, ctrl.pos.offset)
    for k, item in enumerate(items):
        p.runs.insert(idx + k, item)
    advance = sum(ilen(it) for it in items)
    ctrl.pos = DocPos(p.id, ctrl.pos.offset + advance)
    ctrl.selection = Selection(ctrl.pos, ctrl.pos)


def insert_plain_text(canvas: Any, text: str) -> None:
    p = current_paragraph(canvas)
    if p is None or not text:
        return
    insert_items(canvas, [TextItem(text, _caret_r_pr(p, canvas.controller.pos.offset))])


def insert_field(canvas: Any, code: str, result: str, field_type: str = "") -> None:
    """Insert a complex field (begin / code / separate / cached result / end)."""
    p = current_paragraph(canvas)
    if p is None:
        return
    r_pr = _caret_r_pr(p, canvas.controller.pos.offset)
    name = field_type or (code.strip().split() or [""])[0].upper()
    insert_items(
        canvas,
        [
            FieldBeginItem(field_type=name, instr=f" {code.strip()} ", r_pr=copy.deepcopy(r_pr)),
            FieldSeparateItem(r_pr=copy.deepcopy(r_pr)),
            TextItem(result, copy.deepcopy(r_pr)),
            FieldEndItem(r_pr=copy.deepcopy(r_pr)),
        ],
    )


def insert_paragraphs_after(canvas: Any, texts: list[str], style: str | None = None) -> None:
    """Insert new paragraphs after the caret paragraph and put the caret at the last one."""
    p = current_paragraph(canvas)
    if p is None:
        return
    blocks = _story_blocks_of(canvas, p)
    idx = blocks.index(p) + 1 if p in blocks else len(blocks)
    last = p
    for k, text in enumerate(texts):
        np = Paragraph(p_pr=copy.deepcopy(p.p_pr), r_pr=copy.deepcopy(p.r_pr))
        np.p_pr.num = None
        if style:
            np.p_pr.style = style
        if text:
            np.runs.append(TextItem(text, copy.deepcopy(p.r_pr)))
        blocks.insert(idx + k, np)
        last = np
    reindex(canvas.doc)
    canvas.controller.pos = DocPos(last.id, sum(ilen(it) for it in last.runs))
    canvas.controller.selection = Selection(canvas.controller.pos, canvas.controller.pos)


# ---------------------------------------------------------------------------
# Insert menu
# ---------------------------------------------------------------------------


def insert_break(canvas: Any, kind: str, value: str) -> None:
    """Insert → Break: page / column / text-wrapping, or a section break."""
    ctrl = canvas.controller
    if kind == "break":
        insert_items(canvas, [BreakItem({"wrap": "line"}.get(value, value))])
        return
    # Section break: end the current paragraph here and give it the section's
    # properties (the paragraph carries w:sectPr for the section that ends).
    p = current_paragraph(canvas)
    if p is None:
        return
    tail = split_paragraph(p, ctrl.pos.offset)
    blocks = _story_blocks_of(canvas, p)
    idx = blocks.index(p) + 1 if p in blocks else len(blocks)
    blocks.insert(idx, tail)
    sect = copy.deepcopy(canvas.doc.sect)
    sect.sect_type = value or "nextPage"
    p.sect = sect  # type: ignore[attr-defined]
    reindex(canvas.doc)
    ctrl.pos = DocPos(tail.id, 0)
    ctrl.selection = Selection(ctrl.pos, ctrl.pos)


def insert_symbol(canvas: Any, char: str) -> None:
    insert_plain_text(canvas, char)


def _format_date(fmt: str, when: _dt.datetime | None = None) -> str:
    """Render a Word date picture (``MMMM d, yyyy``, ``yyyy-MM-dd``, ``h:mm am/pm``...)."""
    when = when or _dt.datetime.now()
    tokens = [
        ("yyyy", f"{when.year:04d}"),
        ("yy", f"{when.year % 100:02d}"),
        ("MMMM", when.strftime("%B")),
        ("MMM", when.strftime("%b")),
        ("MM", f"{when.month:02d}"),
        ("M", str(when.month)),
        ("dddd", when.strftime("%A")),
        ("ddd", when.strftime("%a")),
        ("dd", f"{when.day:02d}"),
        ("d", str(when.day)),
        ("HH", f"{when.hour:02d}"),
        ("H", str(when.hour)),
        ("hh", f"{(when.hour % 12) or 12:02d}"),
        ("h", str((when.hour % 12) or 12)),
        ("mm", f"{when.minute:02d}"),
        ("ss", f"{when.second:02d}"),
        ("am/pm", "am" if when.hour < 12 else "pm"),
        ("AM/PM", "AM" if when.hour < 12 else "PM"),
    ]
    pattern = "|".join(re.escape(t) for t, _ in tokens)
    mapping = dict(tokens)
    return re.sub(pattern, lambda m: mapping[m.group(0)], fmt)


def locale_date_picture(kind: str = "date") -> str:
    """A Word date/time picture in the UI language's short format (``yyyy/M/d``, ``M/d/yyyy``)."""
    from PySide6.QtCore import QLocale

    from atboffice.core.i18n import get_i18n_manager

    loc = QLocale(get_i18n_manager().current_locale.replace("-", "_"))
    if kind == "time":
        fmt = loc.timeFormat(QLocale.FormatType.ShortFormat).replace(" t", "")
        # Qt writes AM/PM as "AP"/"A" (or lower case); Word pictures use "AM/PM".
        return re.sub(r"[Aa][Pp]?", lambda m: "AM/PM" if m[0][0].isupper() else "am/pm", fmt)
    fmt = loc.dateFormat(QLocale.FormatType.ShortFormat)
    # Show the full year, as Word's default date fields do.
    return fmt if "yyyy" in fmt else fmt.replace("yy", "yyyy")


def insert_date_time(canvas: Any, fmt_text: str, update_automatically: bool) -> None:
    """Insert → Date and Time. ``fmt_text`` is the chosen sample shown in the dialog."""
    if update_automatically:
        insert_field(canvas, f'DATE \\@ "{fmt_text}"', fmt_text, "DATE")
    else:
        insert_plain_text(canvas, fmt_text)


def insert_field_from_dialog(canvas: Any, data: dict[str, str]) -> None:
    code = (data.get("code") or f"{data.get('name', '')} {data.get('args', '')}").strip()
    if not code:
        return
    name = (data.get("name") or code.split()[0]).upper()
    results = {
        "DATE": _format_date(locale_date_picture("date")),
        "TIME": _format_date(locale_date_picture("time")),
        "PAGE": "1",
        "NUMPAGES": "1",
        "AUTHOR": str(canvas.doc.props.get("creator", "")),
        "TITLE": str(canvas.doc.props.get("title", "")),
        "FILENAME": str(canvas.doc.props.get("filename", "")),
    }
    insert_field(canvas, code, results.get(name, f"«{name}»"), name)


def _new_bookmark_id(doc: Any) -> int:
    ids = [
        getattr(it, "bookmark_id", 0)
        for p in doc.all_paras()
        for it in p.runs
        if getattr(it, "t", "") == "bs"
    ]
    return (max(ids) + 1) if ids else 1


def document_bookmarks(doc: Any) -> list[str]:
    return [
        it.name
        for p in doc.all_paras()
        for it in p.runs
        if getattr(it, "t", "") == "bs" and getattr(it, "name", "")
    ]


def add_bookmark(canvas: Any, name: str) -> bool:
    """Insert → Bookmark → Add: wrap the selection (or mark the caret) with a bookmark."""
    name = re.sub(r"\s+", "_", name.strip())
    if not name or name in document_bookmarks(canvas.doc):
        return False
    ctrl = canvas.controller
    bid = _new_bookmark_id(canvas.doc)
    start, end = (
        ctrl.selection.ordered_range(canvas.doc)
        if not ctrl.selection.is_collapsed
        else (ctrl.pos, ctrl.pos)
    )
    if start.para_id == end.para_id:
        p = (
            current_paragraph(canvas)
            if ctrl.pos.para_id == start.para_id
            else (ctrl._paragraph_by_id(start.para_id))
        )
        if p is None:
            return False
        e_idx = _split_runs_at(p, end.offset)
        p.runs.insert(e_idx, BookmarkEndItem(bookmark_id=bid))
        s_idx = _split_runs_at(p, start.offset)
        p.runs.insert(s_idx, BookmarkStartItem(name=name, bookmark_id=bid))
        return True
    p_start = ctrl._paragraph_by_id(start.para_id)
    p_end = ctrl._paragraph_by_id(end.para_id)
    if p_start is None or p_end is None:
        return False
    p_end.runs.insert(_split_runs_at(p_end, end.offset), BookmarkEndItem(bookmark_id=bid))
    p_start.runs.insert(
        _split_runs_at(p_start, start.offset), BookmarkStartItem(name=name, bookmark_id=bid)
    )
    return True


def delete_bookmark(canvas: Any, name: str) -> bool:
    bid = None
    for p in canvas.doc.all_paras():
        for it in list(p.runs):
            if getattr(it, "t", "") == "bs" and getattr(it, "name", "") == name:
                bid = it.bookmark_id
                p.runs.remove(it)
    if bid is None:
        return False
    for p in canvas.doc.all_paras():
        p.runs[:] = [
            it
            for it in p.runs
            if not (getattr(it, "t", "") == "be" and getattr(it, "bookmark_id", None) == bid)
        ]
    return True


def insert_hyperlink(canvas: Any, data: dict[str, Any]) -> None:
    """Insert → Hyperlink: link the selection, or insert the display text as a link."""
    target = (data.get("target") or "").strip()
    if not target:
        return
    text = (data.get("text") or "").strip() or target
    link: dict[str, Any] = {"tooltip": data.get("screentip", "")}
    if data.get("kind") == "bookmark" or target.startswith("#"):
        link["anchor"] = target.lstrip("#")
    else:
        if data.get("kind") == "email" and not target.lower().startswith("mailto:"):
            target = f"mailto:{target}"
        link["url"] = target
    ctrl = canvas.controller
    p = current_paragraph(canvas)
    if p is None:
        return
    r_pr = _caret_r_pr(p, ctrl.pos.offset)
    r_pr.link = link
    r_pr.color = "0563C1"
    r_pr.u = "single"
    insert_items(canvas, [TextItem(text, r_pr)])


def insert_footnote(canvas: Any, settings: dict[str, Any]) -> None:
    """Insert → Reference → Footnote/Endnote: a reference mark and an empty note story."""
    kind = "en" if settings.get("type") == "endnote" else "fn"
    notes = canvas.doc.en if kind == "en" else canvas.doc.fn
    numeric = [int(k) for k in notes if str(k).lstrip("-").isdigit()]
    note_id = str(max([n for n in numeric if n > 0], default=0) + 1)
    mark = settings.get("custom_mark", "") or ""
    p = current_paragraph(canvas)
    if p is None:
        return
    r_pr = _caret_r_pr(p, canvas.controller.pos.offset)
    r_pr.vert = "superscript"
    insert_items(canvas, [NoteRefItem(kind=kind, note_id=note_id, custom_mark=mark, r_pr=r_pr)])
    style = "EndnoteText" if kind == "en" else "FootnoteText"
    body = Paragraph(runs=[TextItem(" ")])
    body.p_pr.style = style
    notes[note_id] = Story(kind="endnote" if kind == "en" else "footnote", blocks=[body])
    # As in Word, the caret moves into the new note so its text can be typed (#519).
    canvas.refresh_layout()
    canvas.controller.set_pos(DocPos(body.id, 1))


def _seq_count(doc: Any, label: str) -> int:
    pattern = re.compile(rf"^{re.escape(label)}\s+\d+")
    return sum(1 for p in doc.all_paras() if pattern.match(ptext(p)))


def insert_caption(canvas: Any, data: dict[str, Any]) -> None:
    """Insert → Reference → Caption: a ``Caption`` paragraph with a SEQ number."""
    label = (data.get("label") or "Figure").strip()
    caption = data.get("caption") or ""
    number = _seq_count(canvas.doc, label) + 1
    if data.get("exclude_label"):
        text = f"{number}{caption}"
    else:
        text = caption if caption.startswith(label) else f"{label} {number}{caption}"
    p = current_paragraph(canvas)
    if p is None:
        return
    blocks = _story_blocks_of(canvas, p)
    cap = Paragraph()
    cap.p_pr.style = "Caption"
    cap.runs.append(TextItem(text, copy.deepcopy(p.r_pr)))
    idx = blocks.index(p) if p in blocks else len(blocks)
    blocks.insert(idx + (0 if data.get("position") == "above" else 1), cap)
    reindex(canvas.doc)
    canvas.controller.pos = DocPos(cap.id, len(text))
    canvas.controller.selection = Selection(canvas.controller.pos, canvas.controller.pos)


_CAPTION_LABELS = {
    "equation": ("公式", "Equation"),
    "figure": ("图", "图表", "Figure"),
    "table": ("表", "表格", "Table"),
}


def cross_ref_targets(doc: Any, kind: str) -> list[tuple[str, Any]]:
    """``(label, target)`` items Cross-reference can point at, for a reference ``kind``.

    Targets are paragraphs, except bookmarks (their names) and notes (``(kind, id)``).
    """
    from atboffice.modules.writer.models.field import find_bookmarks

    out: list[tuple[str, Any]] = []
    if kind == "heading":
        for p in doc.all_paras():
            m = re.match(r"(?i)heading\s*([1-9])$", p.p_pr.style or "")
            if (m or p.p_pr.outline_level is not None) and ptext(p).strip():
                out.append((ptext(p).strip(), p))
    elif kind == "numbered":
        for p in doc.main.paras:
            if p.p_pr.num is not None and ptext(p).strip():
                out.append((ptext(p).strip(), p))
    elif kind == "bookmark":
        for name in sorted(find_bookmarks(doc)):
            if not name.startswith("_"):  # hidden _Toc / _Ref anchors are not listed
                out.append((name, name))
    elif kind in ("footnote", "endnote"):
        notes = doc.fn if kind == "footnote" else doc.en
        for nid, story in notes.items():
            if str(nid).lstrip("-").isdigit() and int(nid) > 0:
                text = " ".join(ptext(b) for b in story.blocks if isinstance(b, Paragraph))
                out.append((f"{nid} {text.strip()}".strip(), (kind, str(nid))))
    else:
        labels = _CAPTION_LABELS.get(kind, ())
        for p in doc.all_paras():
            text = ptext(p).strip()
            if (p.p_pr.style or "").lower() == "caption" or any(
                text.startswith(lbl) for lbl in labels
            ):
                if any(text.startswith(lbl) for lbl in labels):
                    out.append((text, p))
    return out


def _page_of(canvas: Any, para: Paragraph) -> str:
    for page in getattr(canvas.pagination, "pages", []):
        for reg in page.regions:
            for col in reg.columns:
                if any(f.paragraph is para for f in col.fragments):
                    return str(page.page_number)
    return "1"


def insert_cross_reference(canvas: Any, data: dict[str, Any]) -> None:
    """Insert → Reference → Cross-reference: a working REF / PAGEREF field (#519)."""
    from atboffice.modules.writer.models.field import ensure_para_bookmark, find_bookmarks

    target = data.get("target")
    if target is None or target == "":
        return
    doc = canvas.doc
    mode = data.get("insert_as") or "text"
    if isinstance(target, tuple):  # a footnote / endnote reference mark
        kind, nid = target
        para = next(
            (
                p
                for p in doc.main.paras
                if any(
                    isinstance(it, NoteRefItem)
                    and it.kind == ("en" if kind == "endnote" else "fn")
                    and str(it.note_id) == nid
                    for it in p.runs
                )
            ),
            None,
        )
        if para is None:
            return
        bookmark = ensure_para_bookmark(doc, para, prefix="_Ref")
        insert_field(canvas, f"NOTEREF {bookmark} \\h", nid, "NOTEREF")
        return
    if isinstance(target, Paragraph):
        bookmark = ensure_para_bookmark(doc, target, prefix="_Ref")
        para = target
    else:
        bookmark = str(target)
        bms = find_bookmarks(doc)
        para = bms[bookmark].p if bookmark in bms else None
    link = " \\h" if data.get("as_hyperlink", True) else ""
    if mode == "page":
        result = _page_of(canvas, para) if isinstance(para, Paragraph) else "1"
        insert_field(canvas, f"PAGEREF {bookmark}{link}", result, "PAGEREF")
        return
    text = ptext(para).strip() if isinstance(para, Paragraph) else bookmark
    if mode == "number":
        m = re.search(r"\d+(?:\.\d+)*", text)
        insert_field(canvas, f"REF {bookmark} \\r{link}", m.group(0) if m else text, "REF")
    elif mode == "above_below":
        insert_field(canvas, f"REF {bookmark} \\p{link}", safe_tr("见上方"), "REF")
    else:
        insert_field(canvas, f"REF {bookmark}{link}", text, "REF")


def _bookmark_text(doc: Any, name: str) -> str | None:
    from atboffice.modules.writer.models.field import find_bookmarks

    b = find_bookmarks(doc).get(name)
    if b is None:
        return None
    if b.end_p is None or b.end_p is b.p:
        end = b.end_offset if b.end_p is b.p and b.end_offset > b.offset else plen(b.p)
        return ptext(b.p)[b.offset : end].strip()
    return ptext(b.p)[b.offset :].strip()


def update_fields(canvas: Any, all_fields: bool = False) -> int:
    """F9 / Update Field: recompute the results of fields in the selection (#519).

    ``all_fields`` updates every story. DATE, TIME, PAGE, NUMPAGES, AUTHOR, REF,
    PAGEREF and the other evaluable fields get fresh results; returns how many changed.
    """
    from atboffice.modules.writer.models.field import FieldContext, evaluate_field

    doc = canvas.doc
    doc._last_pagination = canvas.pagination
    pages = getattr(canvas.pagination, "pages", []) or []
    if all_fields:
        paras = doc.all_paras()
    else:
        ctl = canvas.controller
        a, b = ctl.selection.ordered_range(doc)
        pa, pb = ctl._paragraph_by_id(a.para_id), ctl._paragraph_by_id(b.para_id)
        paras = paras_between(doc, pa, pb) if pa is not None and pb is not None else []
    page_of: dict[int, int] = {}
    for page in pages:
        for reg in page.regions:
            for col in reg.columns:
                for frag in col.fragments:
                    if frag.paragraph is not None:
                        page_of.setdefault(frag.paragraph.id, page.page_number)
    changed = 0
    for para in paras:
        runs = para.runs
        i = 0
        while i < len(runs):
            begin = runs[i]
            if getattr(begin, "t", "") != "fb":
                i += 1
                continue
            sep = next(
                (k for k in range(i + 1, len(runs)) if getattr(runs[k], "t", "") in ("fs", "fb")),
                None,
            )
            end = next(
                (k for k in range(i + 1, len(runs)) if getattr(runs[k], "t", "") == "fe"), None
            )
            if sep is None or end is None or getattr(runs[sep], "t", "") != "fs" or end < sep:
                i += 1
                continue
            instr = str(getattr(begin, "instr", "") or "").strip()
            kind = (instr.split() or [""])[0].upper()
            if kind == "REF":
                parts = instr.split()
                result = _bookmark_text(doc, parts[1]) if len(parts) > 1 else None
            elif kind in ("TOC", "SEQ", "INDEX", "HYPERLINK", "EQ", "FORMTEXT", "INCLUDEPICTURE"):
                result = None  # rebuilt by their own commands, or not computed fields
            else:
                ctx = FieldContext(
                    page_number=page_of.get(para.id, 1), total_pages=max(1, len(pages))
                )
                result = evaluate_field(instr, doc, ctx)
            old = "".join(getattr(r, "text", "") for r in runs[sep + 1 : end])
            if result is not None and result != old:
                tmpl = next((r for r in runs[sep + 1 : end] if getattr(r, "t", "") == "text"), None)
                r_pr = copy.deepcopy(tmpl.r_pr if tmpl is not None else begin.r_pr)
                runs[sep + 1 : end] = [TextItem(result, r_pr)]
                end = sep + 2
                changed += 1
            i = end + 1
    if changed:
        reindex(doc)
    return changed


def headings(doc: Any, max_level: int = 3) -> list[tuple[int, str]]:
    out: list[tuple[int, str]] = []
    for p in doc.all_paras():
        style = p.p_pr.style or ""
        m = re.match(r"(?i)heading\s*([1-9])$", style)
        lvl = (
            int(m.group(1))
            if m
            else ((p.p_pr.outline_level + 1) if p.p_pr.outline_level is not None else None)
        )
        if lvl and lvl <= max_level and ptext(p).strip():
            out.append((lvl, ptext(p).strip()))
    return out


_TOC_LEADERS = {".......": "dot", "-------": "hyphen", "_______": "underscore"}


def _toc_entries(canvas: Any, instr: str, options: dict[str, Any]) -> list[Paragraph]:
    """TOC entry paragraphs from ``layout.toc``: real page numbers, _Toc links (#519)."""
    from atboffice.modules.writer.layout.toc import build_toc

    entries = build_toc(canvas.doc, instr, canvas.pagination)
    if len(entries) == 1 and not any(getattr(it, "t", "") == "fb" for it in entries[0].runs):
        empty = Paragraph(runs=[TextItem(safe_tr("未找到目录项。"))])
        empty.p_pr.style = "TOC1"
        return [empty]
    leader = options.get("leader", "dot")
    for para in entries:
        if not options.get("show_pages", True):
            cut = next((i for i, it in enumerate(para.runs) if getattr(it, "t", "") == "tab"), None)
            if cut is not None:
                del para.runs[cut:]
            para.p_pr.tabs = []
            continue
        for stop in para.p_pr.tabs:
            stop.leader = leader
            if not options.get("right_align", True):
                stop.align = "left"
                stop.leader = "none"
    return entries


def _toc_options(doc: Any) -> dict[str, Any]:
    return dict(doc.settings.get("tocOptions") or {})


def insert_table_of_contents(canvas: Any, data: dict[str, Any]) -> None:
    """Index and Tables → Table of Contents: a TOC field with the document's headings."""
    levels = int(data.get("toc_levels") or 3)
    options = {
        "show_pages": bool(data.get("toc_show_pages", True)),
        "right_align": bool(data.get("toc_right_align", True)),
        "leader": _TOC_LEADERS.get(str(data.get("toc_leader", ".......")), "none"),
    }
    canvas.doc.settings["tocOptions"] = options
    links = " \\h" if data.get("toc_hyperlinks", True) else ""
    instr = f'TOC \\o "1-{levels}"{links} \\z \\u' + ("" if options["show_pages"] else " \\n")
    p = current_paragraph(canvas)
    if p is None:
        return
    blocks = _story_blocks_of(canvas, p)
    idx = blocks.index(p) + 1 if p in blocks else len(blocks)
    title = Paragraph()
    title.p_pr.style = "TOCHeading"
    title.runs.extend([FieldBeginItem(field_type="TOC", instr=f" {instr} "), FieldSeparateItem()])
    title.runs.append(TextItem(safe_tr("目录")))
    new = [title, *_toc_entries(canvas, instr, options)]
    new[-1].runs.append(FieldEndItem())
    for k, para in enumerate(new):
        blocks.insert(idx + k, para)
    reindex(canvas.doc)
    # The TOC itself moves later text to other pages: number the entries again.
    canvas.refresh_layout()
    update_table_of_contents(canvas)


def update_table_of_contents(canvas: Any) -> bool:
    """References → Update Table: rebuild the TOC entries with current page numbers."""
    doc = canvas.doc
    blocks = doc.main.blocks
    for i, block in enumerate(blocks):
        if not isinstance(block, Paragraph):
            continue
        begin = next(
            (
                it
                for it in block.runs
                if getattr(it, "t", "") == "fb" and getattr(it, "field_type", "") == "TOC"
            ),
            None,
        )
        if begin is None:
            continue
        end_idx = i
        while end_idx < len(blocks) and not (
            isinstance(blocks[end_idx], Paragraph)
            and any(getattr(it, "t", "") == "fe" for it in blocks[end_idx].runs)
        ):
            end_idx += 1
        if end_idx == i:  # the field ends in its first paragraph: keep that paragraph
            block.runs = [it for it in block.runs if getattr(it, "t", "") != "fe"]
        instr = str(getattr(begin, "instr", "") or 'TOC \\o "1-3" \\h \\z \\u').strip()
        options = _toc_options(doc)
        if "\\n" in instr:
            options["show_pages"] = False
        canvas.refresh_layout()  # page numbers of the current layout
        style = (block.p_pr.style or "").upper()
        # Word files start the field inside the first entry: that entry is rebuilt too.
        keep_first = style == "TOCHEADING" or not style.startswith("TOC")
        start = i + 1 if keep_first else i
        del blocks[start : end_idx + 1]
        entries = _toc_entries(canvas, instr, options)
        if not keep_first:
            entries[0].runs[0:0] = [begin, FieldSeparateItem()]
        entries[-1].runs.append(FieldEndItem())
        blocks[start:start] = entries
        reindex(doc)
        return True
    return False


def toc_paragraph(doc: Any) -> Paragraph | None:
    for p in doc.all_paras():
        if any(
            getattr(it, "t", "") == "fb" and getattr(it, "field_type", "") == "TOC" for it in p.runs
        ):
            return p
    return None


# ---------------------------------------------------------------------------
# Format menu
# ---------------------------------------------------------------------------


_NUMBER_FORMATS: dict[int, tuple[str, str]] = {
    1: ("decimal", "%1."),
    2: ("decimal", "%1)"),
    3: ("upperRoman", "%1."),
    4: ("upperLetter", "%1."),
    5: ("lowerLetter", "%1)"),
    6: ("lowerLetter", "%1."),
    7: ("lowerRoman", "%1."),
}
_OUTLINE_FORMATS: dict[int, list[tuple[str, str]]] = {
    1: [("decimal", "%1."), ("decimal", "%1.%2"), ("decimal", "%1.%2.%3")],
    2: [("decimal", "%1)"), ("lowerLetter", "%2)"), ("lowerRoman", "%3)")],
    3: [("chineseCounting", "第%1章"), ("decimal", "第%2条"), ("decimal", "%2.%3")],
    4: [("upperRoman", "Article %1."), ("decimalZero", "Section %1.%2"), ("lowerLetter", "(%3)")],
    5: [("upperRoman", "%1."), ("upperLetter", "%2."), ("decimal", "%3.")],
    6: [("chineseCounting", "%1、"), ("chineseCounting", "(%2)"), ("decimal", "%3.")],
    7: [("decimal", "%1."), ("lowerLetter", "%2."), ("lowerRoman", "%3.")],
}


def _add_numbering(doc: Any, levels: list[tuple[str, str, str]]) -> str:
    """Register a list definition of ``(format, level text, glyph font)`` levels; num id."""
    nb = doc.numbering
    abs_map, nums = nb.setdefault("abs", {}), nb.setdefault("nums", {})
    aid = 0
    while str(aid) in abs_map or aid in abs_map:
        aid += 1
    lvls = []
    for i in range(9):
        fmt, text, font = (
            levels[min(i, len(levels) - 1)] if i < len(levels) else levels[i % len(levels)]
        )
        if i >= len(levels) and fmt != "bullet":
            fmt, text = levels[-1][0], f"%{i + 1}."
        lvls.append(
            {
                "start": 1,
                "fmt": fmt,
                "text": text,
                "glyph": text if fmt == "bullet" else "",
                "jc": "left",
                "ind": {"l": 36 + i * 36, "fl": -18},
                "r_pr": {"font": font} if font else {},
                "suff": "tab",
            }
        )
    abs_map[str(aid)] = {"id": aid, "levels": lvls, "multi": "hybridMultilevel"}
    nid = 1
    while str(nid) in nums or nid in nums:
        nid += 1
    nums[str(nid)] = {"abs": str(aid), "ov": {}}
    return str(nid)


def list_kind(doc: Any, num: Any) -> str | None:
    """``"bullet"`` or ``"number"`` for a paragraph's numbering reference, from its definition."""
    from atboffice.modules.writer.layout.portions import num_level_def

    num_id = getattr(num, "id", None)
    if num_id is None or str(num_id) in ("", "0"):
        return None
    lvl = int(getattr(num, "lvl", 0) or 0)
    level = num_level_def(doc, num_id, lvl) or num_level_def(doc, num_id, 0)
    if not level:
        return None
    return "bullet" if level.get("fmt") == "bullet" else "number"


def apply_bullets_numbering(canvas: Any, result: dict[str, Any]) -> None:
    """Format > Bullets and Numbering: the chosen list style on the selected paragraphs."""
    from atboffice.modules.writer.models.properties import NumberingRef

    paras = canvas._get_selected_paragraphs()
    if not paras:
        return
    kind = result.get("kind", "none")
    idx = int(result.get("choice_idx", 0) or 0)
    if kind == "none" or idx == 0:
        for p in paras:
            p.p_pr.num = None
        return
    if kind == "bullet":
        levels = [("bullet", str(result.get("char") or "•"), "")]
    elif kind == "number":
        fmt, text = _NUMBER_FORMATS.get(idx, ("decimal", "%1."))
        levels = [(fmt, text, "")]
    else:
        levels = [(f, t, "") for f, t in _OUTLINE_FORMATS.get(idx, _OUTLINE_FORMATS[1])]
    nid = _add_numbering(canvas.doc, levels)
    for p in paras:
        lvl = p.p_pr.num.lvl if p.p_pr.num is not None and kind == "outline" else 0
        p.p_pr.num = NumberingRef(id=nid, lvl=lvl)


def _is_drop_cap(p: Any) -> bool:
    return bool(isinstance(p, Paragraph) and p.p_pr.frame_pr and p.p_pr.frame_pr.get("dropCap"))


def apply_drop_cap(canvas: Any, data: dict[str, Any]) -> None:
    """Format > Drop Cap, as Word stores it: the first letter in its own framed paragraph.

    The letter paragraph has ``w:framePr w:dropCap`` and exact line spacing spanning
    ``lines`` body lines, so the frame layout wraps the following text around it (#520).
    """
    p = current_paragraph(canvas)
    if p is None:
        return
    blocks = _story_blocks_of(canvas, p)
    idx = blocks.index(p) if p in blocks else -1
    # Re-applying or removing: fold an existing drop cap back into its paragraph.
    if _is_drop_cap(p) and idx + 1 < len(blocks) and isinstance(blocks[idx + 1], Paragraph):
        body = blocks[idx + 1]
        body.runs[0:0] = [it for it in p.runs if it.t == "text"]
        del blocks[idx]
        p, idx = body, idx
    elif idx > 0 and _is_drop_cap(blocks[idx - 1]):
        body = p
        body.runs[0:0] = [it for it in blocks[idx - 1].runs if it.t == "text"]
        del blocks[idx - 1]
        idx -= 1
    position = data.get("position", "none")
    if position in (None, "", "none") or idx < 0:
        reindex(canvas.doc)
        return
    text = ptext(p)
    if not text.strip():
        return
    first_off = len(text) - len(text.lstrip())
    letter = text[first_off]
    src_pr = _caret_r_pr(p, first_off + 1)
    lines = max(1, int(data.get("lines", 3)))
    base_sz = float(src_pr.sz or 12.0)
    line_h = base_sz * 1.15
    cap_pr = copy.deepcopy(src_pr)
    cap_pr.sz = round(line_h * lines * 0.85, 1)
    if data.get("font"):
        cap_pr.font = str(data["font"])
    # Remove the letter from the paragraph and put it in the frame paragraph.
    from atboffice.modules.writer.views.caret_controller import delete_range_in_paragraph

    delete_range_in_paragraph(p, first_off, first_off + 1)
    cap = Paragraph(runs=[TextItem(letter, cap_pr)])
    cap.p_pr = copy.deepcopy(p.p_pr)
    cap.p_pr.num = None
    cap.p_pr.frame_pr = {
        "dropCap": "margin" if position == "margin" else "drop",
        "lines": str(lines),
        "wrap": "around",
        "vAnchor": "text",
        "hAnchor": "margin" if position == "margin" else "text",
        "hSpace": str(int(float(data.get("distance_cm", 0) or 0) * 567)),
        # The frame is as wide as the letter and as tall as the dropped lines.
        "w": str(int(cap_pr.sz * (1.0 if ord(letter) > 0x2E80 else 0.75) * 20)),
        "h": str(int(line_h * lines * 20)),
        "hRule": "exact",
    }
    cap.p_pr.sp.line_rule = "exact"
    cap.p_pr.sp.line = round(line_h * lines, 2)
    cap.p_pr.sp.before = 0.0
    cap.p_pr.sp.after = 0.0
    blocks.insert(idx, cap)
    reindex(canvas.doc)
    canvas.controller.pos = DocPos(p.id, 0)
    canvas.controller.selection = Selection(canvas.controller.pos, canvas.controller.pos)


def apply_text_direction(canvas: Any, direction: str) -> bool:
    """Format > Text Direction for a table cell or a text box / shape (#520).

    As in Word 2003 the command applies only there; elsewhere it changes nothing.
    """
    owner = canvas.controller.drawing_owner()
    if owner is not None and hasattr(owner, "text_dir"):
        owner.text_dir = {"vert": "vert", "vert270": "vert270"}.get(direction, "horz")
        from atboffice.modules.writer.views.shape_painter import invalidate_shape_text

        invalidate_shape_text(owner)
        return True
    ctx = canvas.get_current_table_context()
    if ctx is not None:
        ctx["cell"].tc_pr.text_direction = {"vert": "tbRl", "vert270": "btLr"}.get(
            direction, "lrTb"
        )
        return True
    return False


WATERMARK_NAME = "PowerPlusWaterMarkObject"


def _remove_watermarks(doc: Any) -> None:
    for story in doc.hf.values():
        for para in story.blocks:
            if isinstance(para, Paragraph):
                para.runs = [
                    it
                    for it in para.runs
                    if not str(getattr(it, "name", "") or "").startswith(WATERMARK_NAME)
                ]


def apply_watermark(canvas: Any, data: dict[str, Any]) -> None:
    """Format > Background > Printed Watermark, stored as Word stores it (#520).

    The watermark is a behind-text shape (text) or picture centred on the page and
    anchored in the default header, so it shows on every page, prints, and saves as
    standard DrawingML.
    """
    from atboffice.drawing.dml import DmlFill
    from atboffice.drawing.shape_style import DmlLine
    from atboffice.modules.writer.models.drawing import (
        FloatProperties,
        PictureItem,
        PositionH,
        PositionV,
        ShapeItem,
        WrapMode,
    )

    doc = canvas.doc
    _remove_watermarks(doc)
    doc.settings.pop("watermark", None)
    kind = data.get("type")
    if kind not in ("text", "picture"):
        return
    float_pr = FloatProperties(
        wrap=WrapMode.BEHIND,
        behind=True,
        pos_h=PositionH(rel="margin", align="center"),
        pos_v=PositionV(rel="margin", align="center"),
        z_index=-251654144,
    )
    item: Any
    if kind == "text":
        text = str(data.get("text") or safe_tr("机密"))
        try:
            size = float(str(data.get("size", "")).strip())
        except ValueError:
            size = 72.0  # "Auto"
        color = str(data.get("color") or "#C0C0C0")
        if data.get("semitransparent", True):
            from PySide6.QtGui import QColor

            qc = QColor(color)
            qc = QColor.fromRgbF(0.5 + qc.redF() / 2, 0.5 + qc.greenF() / 2, 0.5 + qc.blueF() / 2)
            color = qc.name().upper()
        r_pr = RunProperties(sz=size, color=color.lstrip("#"), font=str(data.get("font") or ""))
        para = Paragraph(runs=[TextItem(text, r_pr)])
        para.p_pr.jc = "center"
        item = ShapeItem(
            name=f"{WATERMARK_NAME}1",
            width=round(max(size, len(text) * size * 0.75), 1),
            height=round(size * 1.4, 1),
            rotation=315.0 if data.get("layout", "diagonal") == "diagonal" else 0.0,
            float_pr=float_pr,
            geometry="rect",
            fill=DmlFill(kind="none"),
            line=DmlLine(visible=False),
            story=Story(kind="textbox", blocks=[para]),
            text_wrap="none",
            v_anchor="ctr",
        )
    else:
        path = str(data.get("picture_path") or "")
        try:
            with open(path, "rb") as fh:
                raw = fh.read()
        except OSError:
            return
        from PySide6.QtGui import QImage

        img = QImage.fromData(raw)
        if img.isNull():
            return
        scale = str(data.get("scale", "")).rstrip("%")
        factor = float(scale) / 100.0 if scale.replace(".", "", 1).isdigit() else 1.0
        ext = os.path.splitext(path)[1].lstrip(".").lower() or "png"
        item = PictureItem(
            name=f"{WATERMARK_NAME}1",
            width=round(img.width() * 0.75 * factor, 1),
            height=round(img.height() * 0.75 * factor, 1),
            float_pr=float_pr,
            raw_data={"bytes": raw, "ext": ext, "color_mode": "washout"}
            if data.get("washout", True)
            else {"bytes": raw, "ext": ext},
            image_part=f"media/watermark.{ext}",
            washout=bool(data.get("washout", True)),
        )
    story = _hf_story(doc, "hdr")
    assert story is not None
    first = next((b for b in story.blocks if isinstance(b, Paragraph)), None)
    if first is None:
        first = Paragraph()
        story.blocks.insert(0, first)
    first.runs.insert(0, item)


def _hf_story(doc: Any, kind: str, create: bool = True) -> Story | None:
    """The default header (``hdr``) or footer (``ftr``) story, created when missing."""
    refs = doc.sect.refs.setdefault(kind, {})
    rid = refs.get("default")
    if rid and rid in doc.hf:
        return doc.hf[rid]
    if not create:
        return None
    rid = f"rId_{kind}_{uuid.uuid4().hex[:8]}"
    refs["default"] = rid
    story = Story(kind=kind, blocks=[Paragraph()], id=rid)
    story.blocks[0].p_pr.style = "Header" if kind == "hdr" else "Footer"
    doc.hf[rid] = story
    return story


def new_hf_story(doc: Any, sect: Any, kind: str, source: Story | None = None) -> Story:
    """Give section ``sect`` its own default header (``hdr``) / footer (``ftr``) story.

    ``source`` (the story the section showed until now) is copied, as Word does when a
    section's header is unlinked from the previous one.
    """
    import copy

    rid = f"rId_{kind}_{uuid.uuid4().hex[:8]}"
    if source is not None:
        story = copy.deepcopy(source)
        for para in story.blocks:
            if isinstance(para, Paragraph):
                para.id = Paragraph().id  # fresh ids: the copy is a separate story
        story.id = rid
    else:
        story = Story(kind=kind, blocks=[Paragraph()], id=rid)
        story.blocks[0].p_pr.style = "Header" if kind == "hdr" else "Footer"
    sect.refs.setdefault(kind, {})["default"] = rid
    doc.hf[rid] = story
    return story


def apply_page_numbers(canvas: Any, settings: dict[str, Any]) -> None:
    """Insert → Page Numbers: a PAGE field in the header or footer."""
    doc = canvas.doc
    kind = "hdr" if str(settings.get("position", "bottom")).startswith("top") else "ftr"
    story = _hf_story(doc, kind)
    assert story is not None
    para = Paragraph()
    para.p_pr.style = "Header" if kind == "hdr" else "Footer"
    para.p_pr.jc = {
        "left": "left",
        "center": "center",
        "right": "right",
        "inside": "left",
        "outside": "right",
    }.get(str(settings.get("alignment", "right")), "right")
    para.runs = [
        FieldBeginItem(field_type="PAGE", instr=" PAGE "),
        FieldSeparateItem(),
        TextItem("1"),
        FieldEndItem(),
    ]
    blocks = [b for b in story.blocks if not (isinstance(b, Paragraph) and not b.runs)]
    story.blocks = [*blocks, para]
    doc.sect.title_pg = not settings.get("show_first_page", True)
    fmt = settings.get("number_format")
    if fmt:
        doc.sect.pg_num.fmt = fmt
    if not settings.get("continue_numbering", True):
        doc.sect.pg_num.start = int(settings.get("start_at", 1))
    else:
        doc.sect.pg_num.start = None


def change_case(canvas: Any, mode: str) -> bool:
    """Format → Change Case on the selection (or the word at the caret)."""
    ctrl = canvas.controller
    if ctrl.selection.is_collapsed:
        ctrl.select_word_at(ctrl.pos)
    if ctrl.selection.is_collapsed:
        return False
    start, end = ctrl.selection.ordered_range(ctrl.doc)

    def convert(text: str, at_start: bool) -> str:
        if mode == "upper":
            return text.upper()
        if mode == "lower":
            return text.lower()
        if mode == "title":
            return re.sub(r"\b(\w)(\w*)", lambda m: m.group(1).upper() + m.group(2).lower(), text)
        if mode == "toggle":
            return text.swapcase()
        if mode == "sentence":
            low = text.lower()
            return (low[:1].upper() + low[1:]) if at_start else low
        return text

    first = True
    for p in ctrl.doc.all_paras():
        if p.id not in {start.para_id, end.para_id} and not _between(ctrl, p, start, end):
            continue
        lo = start.offset if p.id == start.para_id else 0
        hi = end.offset if p.id == end.para_id else sum(ilen(it) for it in p.runs)
        cur = 0
        for it in p.runs:
            n = ilen(it)
            if it.t == "text":
                a, b = max(lo, cur), min(hi, cur + n)
                if a < b:
                    la, lb = a - cur, b - cur
                    it.text = it.text[:la] + convert(it.text[la:lb], first) + it.text[lb:]
                    first = False
            cur += n
    return True


def _between(ctrl: Any, p: Paragraph, start: DocPos, end: DocPos) -> bool:
    paras = ctrl.doc.all_paras()
    ids = [x.id for x in paras]
    try:
        return ids.index(start.para_id) < ids.index(p.id) < ids.index(end.para_id)
    except ValueError:
        return False


def apply_hyphenation(canvas: Any, settings: dict[str, Any]) -> None:
    s = canvas.doc.settings
    s["autoHyphenation"] = bool(settings.get("auto"))
    s["doNotHyphenateCaps"] = not settings.get("hyphenate_caps", True)
    s["hyphenationZone"] = float(settings.get("zone_pt", 18.0))
    limit = settings.get("limit")
    s["consecutiveHyphenLimit"] = int(limit) if str(limit).isdigit() else 0


# ---------------------------------------------------------------------------
# Tools menu
# ---------------------------------------------------------------------------


def insert_letter(canvas: Any, data: dict[str, Any]) -> None:
    """Letter Wizard: write the letter at the caret."""
    lines: list[str] = []
    if data.get("date_line"):
        lines.append(_format_date(data.get("date_format") or "MMMM d, yyyy"))
        lines.append("")
    for key in ("recipient_name", "recipient_addr"):
        if data.get(key):
            lines.extend(str(data[key]).splitlines())
    lines.append("")
    if data.get("subject"):
        lines.extend([str(data["subject"]), ""])
    salutation = data.get("salutation") or ""
    name = data.get("recipient_name") or ""
    lines.append(f"{salutation} {name},".strip() if salutation else "")
    lines.extend(["", "", data.get("closing") or "", "", data.get("sender_name") or ""])
    if data.get("sender_addr"):
        lines.extend(str(data["sender_addr"]).splitlines())
    insert_paragraphs_after(canvas, lines)


def insert_envelope(canvas: Any, data: dict[str, Any]) -> None:
    """Envelopes and Labels → Add to Document: addresses at the start of the document."""
    lines: list[str] = []
    if data.get("tab") == "labels":
        lines.extend(str(data.get("label_addr", "")).splitlines())
    else:
        if not data.get("omit_return"):
            lines.extend(str(data.get("return_addr", "")).splitlines())
            lines.append("")
        lines.extend(str(data.get("delivery", "")).splitlines())
    lines = [ln for ln in lines]
    if not any(ln.strip() for ln in lines):
        return
    blocks = canvas.doc.main.blocks
    new = []
    for text in lines:
        p = Paragraph()
        if text:
            p.runs.append(TextItem(text))
        new.append(p)
    new[-1].p_pr.page_break_before = False
    after = blocks[0] if blocks else None
    if isinstance(after, Paragraph):
        after.p_pr.page_break_before = True
    blocks[0:0] = new
    reindex(canvas.doc)


def summary_sentences(canvas: Any, data: dict[str, Any]) -> list[str]:
    """The leading sentences AutoSummarize keeps, in document order."""
    paras = [p for p in canvas.doc.main.blocks if isinstance(p, Paragraph) and ptext(p).strip()]
    if not paras:
        return []
    pct = max(1, min(100, int(data.get("length", 25))))
    keep = max(1, round(len(paras) * pct / 100))
    ranked = sorted(paras, key=lambda p: len(ptext(p)), reverse=True)[:keep]
    chosen = [p for p in paras if any(p is r for r in ranked)]
    return [re.split(r"(?<=[.!?。！？])\s*", ptext(p).strip())[0] for p in chosen]


def auto_summarize(canvas: Any, data: dict[str, Any]) -> bool:
    """AutoSummarize: keep the leading sentence of the most important paragraphs."""
    paras = [p for p in canvas.doc.main.blocks if isinstance(p, Paragraph) and ptext(p).strip()]
    if not paras:
        return False
    pct = max(1, min(100, int(data.get("length", 25))))
    keep = max(1, round(len(paras) * pct / 100))
    ranked = sorted(paras, key=lambda p: len(ptext(p)), reverse=True)[:keep]
    chosen = [p for p in paras if p in ranked]
    sentences = [re.split(r"(?<=[.!?。！？])\s*", ptext(p).strip())[0] for p in chosen]
    mode = data.get("mode", "highlight")
    if mode == "highlight":
        for p in chosen:
            for it in p.runs:
                if it.t == "text":
                    it.r_pr.highlight = "yellow"
        return True
    summary = [Paragraph()]
    summary[0].p_pr.style = "Heading1"
    summary[0].runs.append(TextItem(safe_tr("摘要")))
    for text in sentences:
        sp = Paragraph()
        sp.runs.append(TextItem(text))
        summary.append(sp)
    if mode == "new_doc":
        canvas.doc.settings["autoSummary"] = sentences
        return True
    canvas.doc.main.blocks[0:0] = summary
    reindex(canvas.doc)
    return True


# ---------------------------------------------------------------------------
# Table menu
# ---------------------------------------------------------------------------


def table_insert_cells(canvas: Any, action: str) -> None:
    """Insert Cells: ``right``/``down`` shift cells, ``row``/``col`` insert whole lines (#516)."""
    if action == "row":
        canvas.insert_table_row(above=True)
    elif action == "col":
        canvas.insert_table_col(left=True)
    elif action in ("right", "down"):
        canvas.run_undoable(lambda: _shift_cells(canvas, action, insert=True))


def table_delete_cells(canvas: Any, action: str) -> None:
    """Delete Cells: ``left``/``up`` shift cells, ``row``/``col`` delete whole lines (#516)."""
    if action == "row":
        canvas.delete_table_row()
    elif action == "col":
        canvas.delete_table_col()
    elif action in ("left", "up"):
        canvas.run_undoable(lambda: _shift_cells(canvas, action, insert=False))


def _empty_blocks() -> list[Any]:
    from atboffice.modules.writer.models.document import TextItem

    return [Paragraph(runs=[TextItem()])]


def _shift_cells(canvas: Any, action: str, *, insert: bool) -> bool:
    """Shift the active cell's neighbours like Word's Insert / Delete Cells dialogs."""
    import copy

    from atboffice.modules.writer.models.document import Cell
    from atboffice.modules.writer.models.table import cell_at, insert_rows

    ctx = canvas.get_current_table_context()
    if ctx is None:
        return False
    tbl, r_idx, c_idx, cell = ctx["tbl"], ctx["row_idx"], ctx["col_idx"], ctx["cell"]
    row = tbl.rows[r_idx]
    pos = next((i for i, c in enumerate(row.cells) if c is cell), None)
    if pos is None:
        return False
    if action in ("right", "left"):
        if insert:  # a new cell before the active one; the row grows to the right
            width = tbl.grid[min(c_idx, len(tbl.grid) - 1)] if tbl.grid else 72.0
            new = Cell(tc_pr=copy.deepcopy(cell.tc_pr), blocks=_empty_blocks())
            new.tc_pr.grid_span, new.tc_pr.v_merge = 1, None
            row.cells.insert(pos, new)
            spans = sum(max(1, c.tc_pr.grid_span or 1) for c in row.cells)
            while len(tbl.grid) < spans + int(row.tr_pr.grid_before or 0):
                tbl.grid.append(round(width, 2))
            canvas._caret_into_cell(new)  # the new cell is active, as in Word
        else:  # cells to the right move left; the row ends one cell shorter
            if len(row.cells) <= 1:
                return False
            del row.cells[pos]
        return True
    # Up / down: move the contents of this grid column by one row.
    if insert:
        insert_rows(tbl, len(tbl.rows) - 1, count=1, above=False)
    cells = [cell_at(tbl, r, c_idx) for r in range(r_idx, len(tbl.rows))]
    if any(c is None or c.tc_pr.v_merge for c in cells):
        return False
    contents = [c.blocks for c in cells]  # type: ignore[union-attr]
    shifted = [_empty_blocks(), *contents[:-1]] if insert else [*contents[1:], _empty_blocks()]
    for target, blocks in zip(cells, shifted, strict=True):
        target.blocks = blocks  # type: ignore[union-attr]
    canvas._caret_into_cell(cells[0])
    return True


def table_autoformat(canvas: Any, settings: dict[str, Any]) -> None:
    ctx = canvas.get_current_table_context()
    if ctx is None:
        return
    from atboffice.modules.writer.models.table_autoformat import (
        ensure_table_style,
        gallery_name,
    )

    tbl: Table = ctx["tbl"]
    style = settings.get("style")
    if style:
        name = gallery_name(style)
        if name is not None:
            style = ensure_table_style(
                canvas.doc,
                name,
                borders=bool(settings.get("borders", True)),
                shading=bool(settings.get("shading", True)),
                font=bool(settings.get("font", True)),
                color=bool(settings.get("color", True)),
            )
        tbl.tbl_pr.style = style
        # Like Word, AutoFormat replaces direct borders / shading so the style shows.
        from atboffice.modules.writer.models.properties import ShadingProperties

        clear_borders = bool(settings.get("borders", True))
        clear_shading = bool(settings.get("shading", True))
        if clear_borders:
            tbl.tbl_pr.borders = {}
        if clear_shading:
            tbl.tbl_pr.shd = ShadingProperties()
        for row in tbl.rows:
            for cell in row.cells:
                if clear_borders:
                    cell.tc_pr.borders = {}
                if clear_shading:
                    cell.tc_pr.shd = ShadingProperties()
    look = getattr(tbl.tbl_pr, "look", None)
    flags = {
        "firstRow": bool(settings.get("heading_rows", True)),
        "firstCol": bool(settings.get("first_col", True)),
        "lastRow": bool(settings.get("last_row", False)),
        "lastCol": bool(settings.get("last_col", False)),
    }
    if isinstance(look, dict):
        look.update(flags)
    else:
        tbl.tbl_pr.look = flags  # type: ignore[attr-defined]


def table_formula(canvas: Any, formula: str, number_format: str) -> None:
    """Table → Formula: an ``=`` field with the computed result."""
    ctx = canvas.get_current_table_context()
    expr = formula.strip().lstrip("=")
    result = ""
    if ctx is not None:
        m = re.match(r"(?i)(SUM|AVERAGE|MIN|MAX|COUNT)\((ABOVE|LEFT|BELOW|RIGHT)\)", expr)
        if m:
            fn, direction = m.group(1).upper(), m.group(2).upper()
            values = _neighbour_numbers(ctx, direction)
            if values or fn == "COUNT":
                calc = {
                    "SUM": sum(values),
                    "AVERAGE": (sum(values) / len(values)) if values else 0,
                    "MIN": min(values) if values else 0,
                    "MAX": max(values) if values else 0,
                    "COUNT": len(values),
                }[fn]
                result = f"{calc:g}" if not number_format else _format_number(calc, number_format)
    p = current_paragraph(canvas)
    if p is None:
        return
    insert_field(
        canvas,
        f"={expr}" + (f' \\# "{number_format}"' if number_format else ""),
        result or "!Syntax Error",
        "=",
    )


def _format_number(value: float, fmt: str) -> str:
    decimals = len(fmt.split(".")[1].rstrip("%")) if "." in fmt else 0
    text = f"{value:,.{decimals}f}" if "," in fmt else f"{value:.{decimals}f}"
    if fmt.startswith("$"):
        text = "$" + text
    if fmt.endswith("%"):
        text = text + "%"
    return text


def _neighbour_numbers(ctx: dict[str, Any], direction: str) -> list[float]:
    from atboffice.modules.writer.models.table import table_map

    tbl, r_idx, c_idx = ctx["tbl"], ctx["row_idx"], ctx["col_idx"]
    grid = table_map(tbl)  # grid coordinates, not list positions (#516)
    cells: list[Any] = []
    if direction in ("ABOVE", "BELOW"):
        rows = grid[:r_idx] if direction == "ABOVE" else grid[r_idx + 1 :]
        for row_entries in rows:
            for e in row_entries:
                if not e.is_hidden and e.col_idx <= c_idx < e.col_idx + e.span:
                    cells.append(e.cell)
    elif direction == "LEFT":
        cells = [e.cell for e in grid[r_idx] if e.col_idx < c_idx and not e.is_hidden]
    elif direction == "RIGHT":
        cells = [e.cell for e in grid[r_idx] if e.col_idx > c_idx and not e.is_hidden]
    out: list[float] = []
    for cell in cells:
        text = " ".join(ptext(b) for b in cell.blocks if isinstance(b, Paragraph))
        m = re.search(r"-?\d[\d,]*\.?\d*", text)
        if m:
            try:
                out.append(float(m.group(0).replace(",", "")))
            except ValueError:
                pass  # Not a number: it is left out.
    return out


# ---------------------------------------------------------------------------
# Columns, breaks, selection
# ---------------------------------------------------------------------------


APPLY_TO_SECTION, APPLY_TO_WHOLE, APPLY_TO_FORWARD = "section", "all", "forward"


def _caret_block_index(canvas: Any) -> int | None:
    """Index in the body of the top-level block holding the caret (None outside the body)."""
    from atboffice.modules.writer.models.document import info

    doc = canvas.doc
    p = current_paragraph(canvas)
    inf = info(doc, p.id) if p is not None else None
    if not inf or inf["story"] is not doc.main:
        return None
    parents = inf.get("parents") or []
    top = parents[0]["tbl"] if parents else p
    return next((i for i, b in enumerate(doc.main.blocks) if b is top), None)


def caret_section(canvas: Any) -> Any:
    """The SectionProperties governing the caret (the final section outside the body)."""
    from atboffice.modules.writer.models.document import sections

    i = _caret_block_index(canvas)
    if i is None:
        return canvas.doc.sect
    return next(s["sect"] for s in sections(canvas.doc) if i < s["to"] or s["end_para"] is None)


def target_sections(canvas: Any, apply_to: str, new_start: str = "nextPage") -> list[Any]:
    """The sections a Page Setup / Columns change applies to (Word's "Apply to").

    ``forward`` starts a new section at the caret's paragraph (``new_start`` is how it
    begins) unless the caret is already at the start of its section.
    """
    from atboffice.modules.writer.models.document import sections

    doc = canvas.doc
    secs = sections(doc)
    if apply_to == APPLY_TO_WHOLE:
        return [s["sect"] for s in secs]
    i = _caret_block_index(canvas)
    if i is None:
        return [doc.sect] if apply_to == APPLY_TO_SECTION else [secs[-1]["sect"]]
    idx = next(k for k, s in enumerate(secs) if i < s["to"] or s["end_para"] is None)
    if apply_to == APPLY_TO_SECTION:
        return [secs[idx]["sect"]]
    cur = secs[idx]["sect"]
    if i > secs[idx]["from"]:
        prev = doc.main.blocks[i - 1]
        if not isinstance(prev, Paragraph) or prev.sect is not None:
            prev = Paragraph()
            doc.main.blocks.insert(i, prev)
            doc._idx_dirty = True
        # The part before the caret keeps the old settings and start; the caret's part
        # becomes a new section beginning at the caret.
        prev.sect = copy.deepcopy(cur)
        cur.sect_type = new_start
    return [s["sect"] for s in secs[idx:]]


def set_columns(canvas: Any, preset: int | str) -> None:
    """Format → Columns presets: 1, 2 or 3 equal columns, or two unequal ``left``/``right``.

    Applies to the caret's section, as Word's toolbar button does.
    """
    sect = caret_section(canvas)
    cols = sect.cols
    cols.space = cols.space or 36.0
    if preset in ("left", "right"):
        text_w = sect.pg_w - sect.ml - sect.mr - cols.space
        narrow = round(text_w / 3.0, 2)
        wide = round(text_w - narrow, 2)
        cols.num = 2
        cols.equal_width = False
        cols.widths = [narrow, wide] if preset == "left" else [wide, narrow]
        cols.spaces = [cols.space, 0.0]
        return
    cols.num = max(1, int(preset))
    cols.equal_width = True
    cols.widths = []
    cols.spaces = []


def insert_page_break(canvas: Any) -> None:
    insert_items(canvas, [BreakItem("page")])


def insert_blank_page(canvas: Any) -> None:
    """Insert a blank page at the caret via two consecutive page breaks."""
    insert_items(canvas, [BreakItem("page"), BreakItem("page")])


def select_table(canvas: Any) -> bool:
    """Table → Select → Table: select from the first to the last cell paragraph."""
    ctx = canvas.get_current_table_context()
    if ctx is None:
        return False
    paras: list[Paragraph] = []

    def walk(blocks: list[Any]) -> None:
        for b in blocks:
            if isinstance(b, Paragraph):
                paras.append(b)
            elif isinstance(b, Table):
                for row in b.rows:
                    for cell in row.cells:
                        walk(cell.blocks)

    walk([ctx["tbl"]])
    if not paras:
        return False
    first, last = paras[0], paras[-1]
    end = DocPos(last.id, sum(ilen(it) for it in last.runs))
    canvas.controller.selection = Selection(DocPos(first.id, 0), end)
    canvas.controller.pos = end
    canvas.controller.selection_changed.emit()
    canvas.viewport().update()
    return True


def set_language(canvas: Any, lang: str) -> None:
    """Tools → Language: tag the selection (or the caret paragraph) with ``lang``."""

    def apply(r_pr: RunProperties) -> None:
        if re.match(r"^(zh|ja|ko)", lang):
            r_pr.lang_ea = lang
        else:
            r_pr.lang = lang

    canvas.format_range(apply)


# ---------------------------------------------------------------------------
# Table menu: Convert Text to Table / Table to Text (#584, Q51)
# ---------------------------------------------------------------------------


def _text_separator(lines: list[str]) -> str | None:
    """Word's guess for the column separator: tabs, else commas, else one column."""
    if any("\t" in line for line in lines):
        return "\t"
    if any("," in line for line in lines):
        return ","
    return None


def convert_text_to_table(canvas: Any) -> bool:
    """Table > Convert > Text to Table: the selected paragraphs become table rows."""
    from atboffice.modules.writer.models.table import create_simple_table

    paras = canvas._get_selected_paragraphs()
    if not paras:
        return False
    blocks = _story_blocks_of(canvas, paras[0])
    if any(p not in blocks for p in paras):
        return False
    lines = [ptext(p) for p in paras]
    sep = _text_separator(lines)
    rows = [line.split(sep) if sep else [line] for line in lines]
    cols = max(len(r) for r in rows)
    page_w = canvas.pagination.pages[0].body_width if canvas.pagination.pages else 468.0
    tbl = create_simple_table(len(rows), cols, width=page_w)
    for r_idx, cells in enumerate(rows):
        r_pr = copy.deepcopy(paras[r_idx].runs[0].r_pr) if paras[r_idx].runs else None
        for c_idx, text in enumerate(cells):
            cell_p = tbl.rows[r_idx].cells[c_idx].blocks[0]
            cell_p.p_pr = copy.deepcopy(paras[r_idx].p_pr)
            cell_p.runs = [TextItem(text.strip() if sep == "," else text, r_pr=r_pr)]
    start = blocks.index(paras[0])
    blocks[start : start + len(paras)] = [tbl]
    if start + 1 >= len(blocks):
        blocks.append(Paragraph())  # a paragraph must follow a table
    reindex(canvas.doc)
    first = tbl.rows[0].cells[0].blocks[0]
    canvas.controller.pos = DocPos(first.id, 0)
    canvas.controller.selection = Selection(canvas.controller.pos, canvas.controller.pos)
    return True


def convert_table_to_text(canvas: Any) -> bool:
    """Table > Convert > Table to Text: each row becomes a tab-separated paragraph."""
    ctx = canvas.get_current_table_context()
    if ctx is None:
        return False
    tbl = ctx["tbl"]
    holder = _story_blocks_of(canvas, current_paragraph(canvas))
    blocks = next(
        (b for b in (holder, canvas.doc.main.blocks) if any(x is tbl for x in b)),
        None,
    )
    if blocks is None:
        return False
    new_paras: list[Paragraph] = []
    for row in tbl.rows:
        p = Paragraph()
        for c_idx, cell in enumerate(row.cells):
            if c_idx:
                p.runs.append(TabItem())
            cell_paras = [b for b in cell.blocks if isinstance(b, Paragraph)]
            if cell_paras and c_idx == 0:
                p.p_pr = copy.deepcopy(cell_paras[0].p_pr)
            for k, cp in enumerate(cell_paras):
                if k:
                    p.runs.append(TextItem(" "))
                p.runs.extend(copy.deepcopy(cp.runs))
        new_paras.append(p)
    i = next(k for k, b in enumerate(blocks) if b is tbl)
    blocks[i : i + 1] = new_paras
    reindex(canvas.doc)
    canvas.controller.pos = DocPos(new_paras[0].id, 0)
    canvas.controller.selection = Selection(canvas.controller.pos, canvas.controller.pos)
    return True


def go_to(canvas: Any, kind: str, value: str) -> bool:
    """Edit > Go To: put the caret at the start of a page or section, or at a bookmark."""
    from PySide6.QtCore import QPointF

    from atboffice.modules.writer.models.document import sections

    if kind == "bookmark":
        return bool(value) and bool(canvas.jump_to_bookmark(value))
    try:
        n = int(value)
    except ValueError:
        return False
    ctl = canvas.controller
    if kind == "page":
        pages = canvas.pagination.pages
        if not 1 <= n <= len(pages):
            return False
        page = pages[n - 1]
        pos = ctl.canvas_to_pos(n - 1, QPointF(page.body_left + 1.0, page.body_top + 1.0))
    elif kind == "section":
        secs = sections(canvas.doc)
        if not 1 <= n <= len(secs):
            return False
        blocks = canvas.doc.main.blocks[secs[n - 1]["from"] :]
        first = next(iter(blocks), None)
        while isinstance(first, Table):
            first = first.rows[0].cells[0].blocks[0] if first.rows else None
        if not isinstance(first, Paragraph):
            return False
        pos = DocPos(first.id, 0)
    else:
        return False
    ctl.set_pos(pos)
    canvas.viewport().update()
    return True
