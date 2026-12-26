# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Cell comments in XLSX packages: the comments part and its VML note shapes.

A comment read from a file keeps a reference to its original ``<comment>`` element and
note shape (:class:`CommentSource`). Saving puts those back, so an edit to one comment
does not cost the others their formatting, size or place.
"""

from __future__ import annotations

import copy
import logging
import re
from collections.abc import Iterator
from typing import Any

from atboffice.modules.spreadsheet.calc.references import MAXC, MAXR, cell_name, parse_cell
from atboffice.modules.spreadsheet.models.sheet_model import CommentSource
from atboffice.vfs.xml_tree import (
    LET,
    find_all_local,
    find_local,
    local_name,
    namespace_of,
    parse_lxml,
    serialize_lxml,
)

logger = logging.getLogger(__name__)

NS_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"
_XML_ILLEGAL_RE = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")

_VML_HEAD = (
    '<xml xmlns:v="urn:schemas-microsoft-com:vml"\r\n'
    ' xmlns:o="urn:schemas-microsoft-com:office:office"\r\n'
    ' xmlns:x="urn:schemas-microsoft-com:office:excel">\r\n'
    ' <o:shapelayout v:ext="edit"><o:idmap v:ext="edit" data="1"/></o:shapelayout>\r\n'
)
_VML_NOTE_SHAPETYPE = (
    ' <v:shapetype id="_x0000_t202" coordsize="21600,21600" o:spt="202"\r\n'
    '  path="m,l,21600r21600,l21600,xe">\r\n'
    '  <v:stroke joinstyle="miter"/>\r\n'
    '  <v:path gradientshapeok="t" o:connecttype="rect"/>\r\n'
    " </v:shapetype>\r\n"
)
_VML_SHAPE_RE = re.compile(r"<v:shape\b[^>]*>.*?</v:shape>", re.DOTALL)
# Shapes VML names by their form instead of a <v:shape> type, e.g. the line of a split header
_VML_OTHER_RE = re.compile(r"<v:(?:line|rect|oval|roundrect|polyline|curve|arc|image|group)\b")
_VML_SHAPE_ID_RE = re.compile(r"_x0000_s(\d+)")
_VML_IDMAP_RE = re.compile(r'(<o:idmap\b[^>]*\bdata=")([^"]*)(")')
_VML_STYLE_RE = re.compile(r"(<v:shape\b[^>]*?\bstyle=)(['\"])(.*?)\2", re.DOTALL)
_VML_ANCHOR_RE = re.compile(r"(<x:Anchor>)([^<]*)(</x:Anchor>)", re.IGNORECASE)
_VML_ROW_RE = re.compile(r"(<x:Row>)\s*(\d+)\s*(</x:Row>)", re.IGNORECASE)
_VML_COL_RE = re.compile(r"(<x:Column>)\s*(\d+)\s*(</x:Column>)", re.IGNORECASE)
_VML_VISIBLE_RE = re.compile(r"\s*<x:Visible\s*/>|\s*<x:Visible>[^<]*</x:Visible>", re.IGNORECASE)

# Excel's own note box: 96 x 55.5 pt, starting 15 px right of the cell and 10 px down
# the row above it.
_NOTE_W_PX = 128
_NOTE_H_PX = 74
_NOTE_DX_PX = 15
_NOTE_DY_PX = 10
_PT_PER_PX = 0.75

_VML_NOTE_RE = re.compile(r"""\bObjectType\s*=\s*["']Note["']""")
_VML_NS = {
    "v": "urn:schemas-microsoft-com:vml",
    "o": "urn:schemas-microsoft-com:office:office",
    "x": "urn:schemas-microsoft-com:office:excel",
}
_LEGACY_RE = re.compile(rb"<(?:\w+:)?legacyDrawing(HF)?\s[^>]*?\bid\s*=\s*[\"']([^\"']+)[\"']")

Cell = tuple[int, int]
Anchor = tuple[int, ...]


def strip_author_prefix(text: str, author: str) -> str:
    """Drop the ``"Author:"`` header Excel stores at the start of a note.

    Excel writes the author as a bold leading run (``"Author:"`` followed by a
    line break). The callout painter draws the author header itself, so keep
    only the body here to avoid showing the name twice.
    """
    name = (author or "").strip()
    if not name:
        return text
    prefix = f"{name}:"
    if not text.startswith(prefix):
        return text
    return text[len(prefix) :].lstrip(" \t").removeprefix("\r\n").removeprefix("\n")


# ---------------------------------------------------------------- reading


def notes_rel_id(worksheet: bytes, vml_rel_ids: list[str]) -> str | None:
    """The relationship of the VML part that holds a sheet's notes and controls.

    A sheet can have a second VML part, for the pictures in its header and footer.
    ``vml_rel_ids`` are the sheet's VML relationships.
    """
    used = {bool(hf): rel_id.decode() for hf, rel_id in _LEGACY_RE.findall(worksheet)}
    if used.get(False) in vml_rel_ids:
        return used[False]
    return next((rel_id for rel_id in vml_rel_ids if rel_id != used.get(True)), None)


def vml_text(vml: bytes) -> str:
    """A VML part as text in which VML, Office and Excel names have their usual prefixes.

    Programs other than Excel choose prefixes of their own (openpyxl: ``ns0:shape``) and
    leave out those they do not use.
    """
    text = vml.decode("utf-8", errors="surrogateescape")
    start = re.search(r"<xml\b[^>]*>", text)
    if start and all(f"xmlns:{p}=" in start.group(0) for p in _VML_NS):
        return text
    try:
        old = parse_lxml(vml)
    except LET.XMLSyntaxError:
        if start is None:
            return text
        missing = "".join(
            f' {p}="{uri}"'
            for p, uri in ((f"xmlns:{p}", u) for p, u in _VML_NS.items())
            if f"{p}=" not in start.group(0)
        )
        return text[: start.start() + 4] + missing + text[start.start() + 4 :]
    root = LET.Element(old.tag, nsmap=_VML_NS)
    root.text = old.text
    for name, value in old.attrib.items():
        root.set(name, value)
    for child in list(old):
        root.append(child)
    LET.cleanup_namespaces(root, top_nsmap=_VML_NS, keep_ns_prefixes=list(_VML_NS))
    return str(LET.tostring(root, encoding="unicode"))


def note_shapes(vml: str) -> dict[Cell, str]:
    """The markup of each comment note shape in a VML part, by the cell it belongs to."""
    notes: dict[Cell, str] = {}
    for m in _VML_SHAPE_RE.finditer(vml):
        shape = m.group(0)
        if not _VML_NOTE_RE.search(shape):
            continue
        row, col = _VML_ROW_RE.search(shape), _VML_COL_RE.search(shape)
        if row and col:
            notes.setdefault((int(row.group(2)), int(col.group(2))), shape)
    return notes


def attach_comment_sources(
    comments: dict[Cell, Any], comments_xml: bytes, vml: bytes | None
) -> None:
    """Give each comment read from a file its original element and note shape."""
    try:
        listed = find_local(parse_lxml(comments_xml), "commentList")
    except LET.XMLSyntaxError:
        logger.warning("Could not keep the original comment markup", exc_info=True)
        return
    notes = note_shapes(vml_text(vml)) if vml else {}
    for element in find_all_local(listed, "comment"):
        loc = parse_cell(element.get("ref") or "")
        if not loc:
            continue
        cell = (loc["r"], loc["c"])
        cm = comments.get(cell)
        if cm is None:
            continue
        cm.source = CommentSource(
            cell=cell,
            text=cm.text,
            author=cm.author,
            visible=cm.visible,
            xml=LET.tostring(element, with_tail=False),
            shape=notes.get(cell, ""),
        )


# ---------------------------------------------------------------- comments part


def _clean(text: Any) -> str:
    """``text`` with characters XML does not allow in SpreadsheetML's ``_xHHHH_`` form."""
    return _XML_ILLEGAL_RE.sub(lambda m: f"_x{ord(m.group(0)):04X}_", str(text or ""))


def _set_text(parent: LET._Element, ns: str, text: str) -> None:
    t = LET.SubElement(parent, f"{{{ns}}}t")
    t.text = _clean(text)
    if t.text and (t.text != t.text.strip() or "\n" in t.text or "\r" in t.text):
        t.set(_XML_SPACE, "preserve")


def _run(parent: LET._Element, ns: str, like: LET._Element | None, text: str) -> None:
    """Append a run of ``text`` formatted as the run ``like``."""
    run = LET.SubElement(parent, f"{{{ns}}}r")
    props = find_local(like, "rPr")
    if props is not None:
        run.append(copy.deepcopy(props))
    _set_text(run, ns, text)


def _rewrite_text(element: LET._Element, ns: str, cm: Any) -> None:
    """Put the text of ``cm`` in ``element``, in the formatting the element had."""
    old = find_local(element, "text")
    new = LET.Element(f"{{{ns}}}text")
    runs = find_all_local(old, "r")
    text, author = str(cm.text or ""), str(cm.author or "").strip()
    if runs:
        source = cm.source
        stored = "".join(t.text or "" for r in runs for t in find_all_local(r, "t"))
        had_prefix = strip_author_prefix(stored, source.author) != stored
        if had_prefix and author:
            _run(new, ns, runs[0], f"{author}:")
            _run(new, ns, runs[-1], f"\n{text}")
        else:
            _run(new, ns, runs[-1], text)
    else:
        _set_text(new, ns, text)
    if old is None:
        element.insert(0, new)
    else:
        element.replace(old, new)


def _comment_element(ns: str, cm: Any) -> LET._Element:
    """The ``<comment>`` for ``cm``: the original one where there is one."""
    source = getattr(cm, "source", None)
    if source is None or not source.xml:
        element = LET.Element(f"{{{ns}}}comment")
        _set_text(LET.SubElement(element, f"{{{ns}}}text"), ns, cm.text)
        return element
    element = parse_lxml(source.xml)
    own = namespace_of(element)
    if own != ns:
        for el in element.iter(f"{{{own}}}*"):
            el.tag = f"{{{ns}}}{local_name(el)}"
    if (cm.text, cm.author) != (source.text, source.author):
        _rewrite_text(element, ns, cm)
    return element


def _drop_foreign_attributes(
    element: LET._Element, known: set[str], used_ids: set[tuple[str, str]]
) -> None:
    """Remove attributes the part does not declare, and ids another comment already has."""
    for name, value in list(element.attrib.items()):
        ns = name[1:].split("}", 1)[0] if name.startswith("{") else ""
        is_id = name == "guid" or name.endswith("}uid")
        if (ns and ns not in known) or (is_id and (name, value) in used_ids):
            del element.attrib[name]
        elif is_id:
            used_ids.add((name, value))


def comments_part_xml(existing: bytes | None, comments: dict[Cell, Any]) -> bytes:
    """The comments part for ``comments``, edited into the sheet's original part if it has one."""
    root = None
    if existing:
        try:
            root = parse_lxml(existing)
        except LET.XMLSyntaxError:
            logger.warning("Replacing an unreadable comments part", exc_info=True)
    if root is None:
        root = LET.Element(f"{{{NS_MAIN}}}comments", nsmap={None: NS_MAIN})
    ns = namespace_of(root) or NS_MAIN

    authors_el = find_local(root, "authors")
    if authors_el is None:
        authors_el = LET.Element(f"{{{ns}}}authors")
        root.insert(0, authors_el)
    authors: dict[str, int] = {}
    for i, a in enumerate(find_all_local(authors_el, "author")):
        authors.setdefault(a.text or "", i)
    author_count = len(find_all_local(authors_el, "author"))

    listed = find_local(root, "commentList")
    if listed is None:
        listed = LET.Element(f"{{{ns}}}commentList")
        authors_el.addnext(listed)
    for child in list(listed):
        listed.remove(child)

    known = {uri for uri in root.nsmap.values() if uri}
    used_ids: set[tuple[str, str]] = set()
    elements: dict[Cell, LET._Element] = {}
    for cell, cm in _originals_first(comments):
        element = _comment_element(ns, cm)
        _drop_foreign_attributes(element, known, used_ids)
        author = _clean(cm.author)
        if author not in authors:
            authors[author] = author_count
            author_count += 1
            LET.SubElement(authors_el, f"{{{ns}}}author").text = author
        element.set("ref", cell_name(*cell))
        element.set("authorId", str(authors[author]))
        elements[cell] = element
    for cell in sorted(elements):
        listed.append(elements[cell])
    # mc:Choice names the prefixes it needs in an attribute, where they do not look used.
    required = {p for el in listed.iter() for p in (el.get("Requires") or "").split()}
    LET.cleanup_namespaces(listed, keep_ns_prefixes=sorted(required))
    return serialize_lxml(root)


def _originals_first(comments: dict[Cell, Any]) -> Iterator[tuple[Cell, Any]]:
    """The comments, those still in the cell they were read from before any copies of them."""

    def rank(item: tuple[Cell, Any]) -> tuple[bool, Cell]:
        source = getattr(item[1], "source", None)
        return (source is None or source.cell != item[0], item[0])

    return iter(sorted(comments.items(), key=rank))


# ---------------------------------------------------------------- VML part


def _parse_anchor(shape: str) -> Anchor | None:
    """``x:Anchor``: from column, dx, from row, dy, to column, dx, to row, dy (pixels)."""
    m = _VML_ANCHOR_RE.search(shape)
    if not m:
        return None
    try:
        values = tuple(int(float(v)) for v in m.group(2).split(","))
    except ValueError:
        return None
    return values if len(values) == 8 else None


def note_anchor(cell: Cell, cm: Any) -> Anchor | None:
    """Where the file puts the note of ``cm``, which has moved with its cell; None for a
    comment made here."""
    source = getattr(cm, "source", None)
    anchor = _parse_anchor(source.shape) if source is not None and source.shape else None
    if anchor is None:
        return None
    return _shifted_anchor(anchor, cell[0] - source.cell[0], cell[1] - source.cell[1])


def _shifted_anchor(anchor: Anchor, dr: int, dc: int) -> Anchor | None:
    """``anchor`` moved by whole rows and columns, or None when it leaves the sheet."""
    c1, x1, r1, y1, c2, x2, r2, y2 = anchor
    moved = (c1 + dc, x1, r1 + dr, y1, c2 + dc, x2, r2 + dr, y2)
    if moved[0] < 0 or moved[2] < 0 or moved[4] >= MAXC or moved[6] >= MAXR:
        return None
    return moved


def _line_at(size: Any, limit: int, start: int, px: int) -> tuple[int, int]:
    """The line ``px`` pixels after the start of line ``start``, and the offset into it."""
    line = start
    while line < limit - 1 and px >= size(line):
        px -= size(line)
        line += 1
    return line, max(0, min(px, max(0, size(line) - 1)))


def _has_room(size: Any, limit: int, start: int, px: int) -> bool:
    """Whether the lines from ``start`` to the end of the sheet hold ``px`` pixels."""
    for line in range(start, limit):
        px -= size(line)
        if px <= 0:
            return True
    return False


def _default_anchor(geometry: Any, r: int, c: int, size: tuple[int, int]) -> Anchor:
    """Where Excel puts a new note: beside its cell, or left of it at the last columns."""
    width, height = size
    col_w, row_h = geometry.col_size, geometry.row_size
    if _has_room(col_w, MAXC, c + 1, width + _NOTE_DX_PX):
        c1, x1 = _line_at(col_w, MAXC, c + 1, _NOTE_DX_PX)
    else:
        c1, left = c, width + _NOTE_DX_PX
        while c1 > 0 and left > 0:
            c1 -= 1
            left -= col_w(c1)
        x1 = max(0, -left)
    r1 = r - 1 if r else 0
    y1 = _NOTE_DY_PX if r else 2
    if not _has_room(row_h, MAXR, r1, y1 + height):  # the last rows: move up until it fits
        need = height
        r1, y1 = MAXR, 0
        while r1 > 0 and need > 0:
            r1 -= 1
            need -= row_h(r1)
        y1 = max(0, -need)
    c2, x2 = _line_at(col_w, MAXC, c1, x1 + width)
    r2, y2 = _line_at(row_h, MAXR, r1, y1 + height)
    return (c1, x1, r1, y1, c2, x2, r2, y2)


def _style_parts(shape: str) -> dict[str, str]:
    m = _VML_STYLE_RE.search(shape)
    pairs = (p.split(":", 1) for p in (m.group(3) if m else "").split(";") if ":" in p)
    return {k.strip().lower(): v.strip() for k, v in pairs}


def _pt(px: float) -> str:
    return f"{px * _PT_PER_PX:g}pt"


def _anchor_offsets(geometry: Any, anchor: Anchor) -> tuple[str, str]:
    """The ``margin-left`` and ``margin-top`` of a shape at ``anchor``."""
    c1, x1, r1, y1 = anchor[:4]
    return _pt(geometry.col_pos(c1) + x1), _pt(geometry.row_pos(r1) + y1)


def _patched_shape(shape: str, cell: Cell, cm: Any, geometry: Any) -> str:
    """The original note shape, changed only for a moved cell or a new visibility."""
    source = cm.source
    if cell != source.cell:
        r, c = cell
        shape = _VML_ROW_RE.sub(rf"\g<1>{r}\g<3>", shape, count=1)
        shape = _VML_COL_RE.sub(rf"\g<1>{c}\g<3>", shape, count=1)
        anchor = _parse_anchor(shape)
        if anchor is not None:
            moved = _shifted_anchor(anchor, r - source.cell[0], c - source.cell[1])
            if moved is None:
                moved = _default_anchor(geometry, r, c, (_NOTE_W_PX, _NOTE_H_PX))
            joined = ", ".join(str(v) for v in moved)
            shape = _VML_ANCHOR_RE.sub(rf"\g<1>{joined}\g<3>", shape, count=1)
            left, top = _anchor_offsets(geometry, moved)
            shape = _set_style(shape, {"margin-left": left, "margin-top": top})
    if bool(cm.visible) != bool(source.visible):
        shape = _VML_VISIBLE_RE.sub("", shape)
        if cm.visible:
            shape = shape.replace("</x:ClientData>", " <x:Visible/>\r\n  </x:ClientData>", 1)
        shape = _set_style(shape, {"visibility": "visible" if cm.visible else "hidden"})
    return shape


def _set_style(shape: str, changes: dict[str, str]) -> str:
    """``shape`` with some properties of its CSS style replaced or added."""

    def sub(m: re.Match[str]) -> str:
        left = dict(changes)
        out = []
        for part in m.group(3).split(";"):
            key = part.split(":", 1)[0].strip().lower()
            if key in left:
                pad = part[: len(part) - len(part.lstrip())]
                part = f"{pad}{key}:{left.pop(key)}"
            if part.strip():
                out.append(part)
        out += [f"{k}:{v}" for k, v in left.items()]
        return m.group(1) + m.group(2) + ";".join(out) + m.group(2)

    return _VML_STYLE_RE.sub(sub, shape, count=1)


def _new_shape(cell: Cell, cm: Any, geometry: Any, shape_id: int, z: int) -> str:
    """A note shape for a comment that has none in this part.

    A comment copied from another cell or sheet keeps the size and offset of its note.
    """
    r, c = cell
    anchor = None
    source = getattr(cm, "source", None)
    if source is not None and source.shape:
        original = _parse_anchor(source.shape)
        if original is not None:
            anchor = _shifted_anchor(original, r - source.cell[0], c - source.cell[1])
    if anchor is None:
        anchor = _default_anchor(geometry, r, c, (_NOTE_W_PX, _NOTE_H_PX))
    left, top = _anchor_offsets(geometry, anchor)
    size = _style_parts(source.shape) if source is not None and source.shape else {}
    width = size.get("width", _pt(_NOTE_W_PX))
    height = size.get("height", _pt(_NOTE_H_PX))
    vis_css = "visible" if cm.visible else "hidden"
    vis_tag = "<x:Visible/>" if cm.visible else ""
    return (
        f' <v:shape id="_x0000_s{shape_id}" type="#_x0000_t202"'
        f" style='position:absolute;margin-left:{left};margin-top:{top};"
        f"width:{width};height:{height};z-index:{z};"
        f'visibility:{vis_css}\' fillcolor="infoBackground [80]" o:insetmode="auto">\r\n'
        '  <v:fill color2="infoBackground [80]"/>\r\n'
        '  <v:shadow on="t" color="black" obscured="t"/>\r\n'
        '  <v:path o:connecttype="none"/>\r\n'
        "  <v:textbox style='mso-direction-alt:auto'>"
        "<div style='text-align:left'></div></v:textbox>\r\n"
        '  <x:ClientData ObjectType="Note">\r\n'
        "   <x:MoveWithCells/><x:SizeWithCells/>\r\n"
        f"   <x:Anchor>{', '.join(str(v) for v in anchor)}</x:Anchor>\r\n"
        "   <x:AutoFill>False</x:AutoFill>\r\n"
        f"   <x:Row>{r}</x:Row><x:Column>{c}</x:Column>{vis_tag}\r\n"
        "  </x:ClientData>\r\n"
        " </v:shape>\r\n"
    )


def _vml_without_notes(vml: bytes) -> tuple[str, bool]:
    """The VML text with its comment (Note) shapes removed, and whether other shapes remain.

    ActiveX controls, form controls and other legacy shapes share the sheet's VML part
    with comment notes, so a comment edit must leave them in place.
    """
    text = vml_text(vml)
    kept_other = False

    def _drop_note(m: re.Match[str]) -> str:
        nonlocal kept_other
        if _VML_NOTE_RE.search(m.group(0)):
            return ""
        kept_other = True
        return m.group(0)

    text = _VML_SHAPE_RE.sub(_drop_note, text)
    return text, kept_other or _VML_OTHER_RE.search(text) is not None


def vml_without_notes(vml: bytes) -> bytes:
    """A VML part with its comment notes removed."""
    return _vml_without_notes(vml)[0].encode("utf-8", errors="surrogateescape")


def vml_has_non_note_shapes(vml: bytes) -> bool:
    """True when a VML drawing holds shapes other than comment notes."""
    return _vml_without_notes(vml)[1]


def comments_vml(existing: bytes | None, comments: dict[Cell, Any], geometry: Any) -> bytes:
    """The sheet's VML part with a note shape for each comment.

    Notes that were in ``existing`` keep their markup, and so does every other shape. New
    notes are numbered after the highest shape id in the part, and the ``o:idmap`` blocks
    are extended to cover them. ``geometry`` gives the sheet's column and row sizes.
    """
    original = vml_text(existing) if existing else ""
    text = _vml_without_notes(existing)[0] if existing else ""
    if "</xml>" not in text:
        original, text = "", _VML_HEAD + _VML_NOTE_SHAPETYPE + "</xml>"
    available = set(note_shapes(original).values())
    next_id = max([1024, *(int(m) for m in _VML_SHAPE_ID_RE.findall(original))]) + 1

    shapes: dict[Cell, str] = {}
    needed: set[int] = set()
    for z, (cell, cm) in enumerate(_originals_first(comments), start=1):
        source = getattr(cm, "source", None)
        if source is not None and source.shape in available:
            available.discard(source.shape)
            shapes[cell] = _patched_shape(source.shape, cell, cm, geometry)
            continue
        shapes[cell] = _new_shape(cell, cm, geometry, next_id, z)
        needed.add(next_id // 1024)
        next_id += 1
    if needed:
        m = _VML_IDMAP_RE.search(text)
        if m:
            blocks = [b.strip() for b in m.group(2).split(",") if b.strip()]
            blocks += [str(b) for b in sorted(needed) if str(b) not in blocks]
            text = text[: m.start()] + m.group(1) + ",".join(blocks) + m.group(3) + text[m.end() :]
    cut = text.rindex("</xml>")
    shapetype = "" if 'id="_x0000_t202"' in text else _VML_NOTE_SHAPETYPE
    body = "".join(shapes[cell] for cell in sorted(shapes))
    merged = text[:cut] + shapetype + body + text[cut:]
    return merged.encode("utf-8", errors="surrogateescape")
