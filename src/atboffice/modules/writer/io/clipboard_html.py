# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Formatted (HTML) clipboard flavour for a Quire selection."""

from __future__ import annotations

import html
import logging
from dataclasses import dataclass, field
from typing import Any

from atboffice.modules.writer.models.document import ilen

logger = logging.getLogger(__name__)


def _run_style(r_pr: Any) -> str:
    parts = []
    font = getattr(r_pr, "font", None)
    if font:
        parts.append(f"font-family:'{html.escape(str(font), quote=True)}'")
    sz = getattr(r_pr, "sz", None)
    if sz:
        parts.append(f"font-size:{float(sz):g}pt")
    color = getattr(r_pr, "color", "auto")
    if color and color != "auto":
        parts.append(f"color:#{str(color).lstrip('#')}")
    hl = getattr(r_pr, "highlight", None)
    if hl and hl != "none":
        parts.append(f"background-color:{html.escape(str(hl))}")
    return ";".join(parts)


def _wrap(text: str, r_pr: Any) -> str:
    out = html.escape(text).replace("\t", "&emsp;").replace("\n", "<br/>")
    if getattr(r_pr, "b", False):
        out = f"<b>{out}</b>"
    if getattr(r_pr, "i", False):
        out = f"<i>{out}</i>"
    if getattr(r_pr, "u", "none") not in (None, "", "none"):
        out = f"<u>{out}</u>"
    if getattr(r_pr, "strike", False):
        out = f"<s>{out}</s>"
    vert = getattr(r_pr, "vert", "baseline")
    if vert == "superscript":
        out = f"<sup>{out}</sup>"
    elif vert == "subscript":
        out = f"<sub>{out}</sub>"
    style = _run_style(r_pr)
    return f'<span style="{style}">{out}</span>' if style else out


ImageSource = Any  # Callable[[item], tuple[bytes, str] | None]


def _img_html(item: Any, image_src: ImageSource) -> str:
    """``<img>`` with the picture embedded as a ``data:`` URI (other apps paste it)."""
    import base64

    found = image_src(item) if image_src is not None else None
    if not found:
        return ""
    data, ext = found
    mime = "jpeg" if ext in ("jpg", "jpeg") else ext
    w_px = round(float(getattr(item, "width", 0.0) or 0.0) / 0.75)
    h_px = round(float(getattr(item, "height", 0.0) or 0.0) / 0.75)
    alt = html.escape(str(getattr(item, "alt_text", "") or ""), quote=True)
    src = f"data:image/{mime};base64,{base64.b64encode(data).decode('ascii')}"
    return f'<img src="{src}" width="{w_px}" height="{h_px}" alt="{alt}"/>'


def paragraph_html(
    p: Any, start: int = 0, end: int | None = None, image_src: ImageSource = None
) -> str:
    """HTML for characters [start, end) of paragraph ``p`` (offsets as in ``ptext``)."""
    pieces: list[str] = []
    pos = 0
    for it in p.runs:
        length = ilen(it)
        a, b = pos, pos + length
        pos = b
        lo = max(a, start)
        hi = b if end is None else min(b, end)
        if hi <= lo:
            continue
        r_pr = getattr(it, "r_pr", None)
        if it.t == "text":
            pieces.append(_wrap(it.text[lo - a : hi - a], r_pr))
        elif it.t == "tab":
            pieces.append("&emsp;")
        elif it.t == "br":
            pieces.append("<br/>")
        elif it.t == "ruby":
            reading = html.escape(it.rt)
            pieces.append(f"<ruby>{_wrap(it.base, r_pr)}<rt>{reading}</rt></ruby>")
        elif it.t == "eq":
            pieces.append(_wrap(it.shown(), r_pr))
        elif getattr(it, "image_part", None):
            pieces.append(_img_html(it, image_src))
    return "".join(pieces)


_JC_CSS = {"center": "center", "right": "right", "both": "justify", "distribute": "justify"}


def _paragraph_tag_and_style(p: Any) -> tuple[str, str]:
    p_pr = getattr(p, "p_pr", None)
    if p_pr is None:
        return "p", ""
    parts = []
    align = _JC_CSS.get(str(getattr(p_pr, "jc", "left")))
    if align:
        parts.append(f"text-align:{align}")
    ind = getattr(p_pr, "ind", None)
    if ind is not None:
        if ind.left:
            parts.append(f"margin-left:{float(ind.left):g}pt")
        if ind.right:
            parts.append(f"margin-right:{float(ind.right):g}pt")
        if ind.first_line:
            parts.append(f"text-indent:{float(ind.first_line):g}pt")
    style = str(getattr(p_pr, "style", "") or "")
    tag = "p"
    if style.lower().startswith("heading") and style[7:].strip().isdigit():
        level = int(style[7:].strip())
        if 1 <= level <= 6:
            tag = f"h{level}"
    return tag, ";".join(parts)


def blocks_html(blocks: list[Any], image_src: ImageSource = None) -> str:
    """HTML document for copied blocks: paragraph formatting, pictures and tables."""
    from atboffice.modules.writer.models.document import Paragraph, Table

    def para(p: Any) -> str:
        tag, style = _paragraph_tag_and_style(p)
        attr = f' style="{style}"' if style else ""
        return f"<{tag}{attr}>{paragraph_html(p, image_src=image_src)}</{tag}>"

    def table(t: Any) -> str:
        rows = []
        for row in t.rows:
            cells = []
            for cell in row.cells:
                span = int(getattr(getattr(cell, "tc_pr", None), "grid_span", 1) or 1)
                attr = f' colspan="{span}"' if span > 1 else ""
                inner = "".join(
                    para(b) if isinstance(b, Paragraph) else table(b)
                    for b in cell.blocks
                    if isinstance(b, (Paragraph, Table))
                )
                cells.append(f"<td{attr}>{inner}</td>")
            rows.append(f"<tr>{''.join(cells)}</tr>")
        return f'<table border="1" style="border-collapse:collapse">{"".join(rows)}</table>'

    body = "".join(
        para(b) if isinstance(b, Paragraph) else table(b)
        for b in blocks
        if isinstance(b, (Paragraph, Table))
    )
    return f"<html><body><!--StartFragment-->{body}<!--EndFragment--></body></html>"


def _parse_css_props(style_str: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for decl in style_str.split(";"):
        if ":" not in decl:
            continue
        k, v = decl.split(":", 1)
        out[k.strip().lower()] = v.strip()
    return out


def _apply_html_style(r_pr: Any, tag: str, attrs: dict[str, str]) -> Any:
    import copy

    nxt = copy.deepcopy(r_pr)
    if tag in ("b", "strong"):
        nxt.b = True
    elif tag in ("i", "em"):
        nxt.i = True
    elif tag == "u":
        nxt.u = "single"
    elif tag in ("s", "del", "strike"):
        nxt.strike = True
    elif tag == "sup":
        nxt.vert = "superscript"
    elif tag == "sub":
        nxt.vert = "subscript"

    style = _parse_css_props(attrs.get("style", ""))
    if "font-family" in style:
        fam = style["font-family"].split(",")[0].strip().strip("'\"")
        if fam:
            nxt.font = fam
    if "font-size" in style:
        sz_s = style["font-size"].lower().strip()
        try:
            if sz_s.endswith("pt"):
                nxt.sz = float(sz_s[:-2])
            elif sz_s.endswith("px"):
                nxt.sz = round(float(sz_s[:-2]) * 0.75, 1)
        except ValueError:
            logger.debug("Ignoring malformed pasted font size", exc_info=True)
    if "color" in style:
        col = style["color"].strip()
        if col.startswith("#") and len(col) in (4, 7):
            nxt.color = col[1:]
    if "background-color" in style:
        bg = style["background-color"].strip()
        if bg and bg not in ("transparent", "none"):
            nxt.highlight = bg
    if "font-weight" in style and style["font-weight"] in ("bold", "700", "800", "900"):
        nxt.b = True
    if "font-style" in style and style["font-style"] == "italic":
        nxt.i = True
    if "text-decoration" in style:
        if "underline" in style["text-decoration"]:
            nxt.u = "single"
        if "line-through" in style["text-decoration"]:
            nxt.strike = True
    return nxt


class HtmlParagraph(list):  # type: ignore[type-arg]
    """A pasted paragraph: its runs, plus paragraph formatting in ``props``.

    ``props`` may hold ``align`` (left/center/right/both), ``ind_left``,
    ``ind_right`` and ``ind_first`` (points), ``heading`` (1-6) and ``list``
    (``("bullet" | "number", level)``).
    """

    def __init__(self, *args: Any) -> None:
        super().__init__(*args)
        self.props: dict[str, Any] = {}


_CSS_ALIGN = {"left": "left", "center": "center", "right": "right", "justify": "both"}


def _css_length_pt(value: str | None) -> float | None:
    if not value:
        return None
    v = value.strip().lower()
    for unit, scale in (
        ("pt", 1.0),
        ("px", 0.75),
        ("in", 72.0),
        ("cm", 72 / 2.54),
        ("mm", 72 / 25.4),
    ):
        if v.endswith(unit):
            try:
                return float(v[: -len(unit)]) * scale
            except ValueError:
                return None
    if v.endswith("em"):
        try:
            return float(v[:-2]) * 12.0
        except ValueError:
            return None
    try:
        return float(v) * 0.75
    except ValueError:
        return None


def _paragraph_props(node: Any, tag: str) -> dict[str, Any]:
    """Paragraph formatting of a block element (alignment, indents, heading, list)."""
    props: dict[str, Any] = {}
    style = _parse_css_props(node.get("style", ""))
    align = _CSS_ALIGN.get((style.get("text-align") or node.get("align") or "").lower())
    if align:
        props["align"] = align
    for css, key in (
        ("margin-left", "ind_left"),
        ("margin-right", "ind_right"),
        ("text-indent", "ind_first"),
    ):
        length = _css_length_pt(style.get(css))
        if length is not None:
            props[key] = round(length, 2)
    if len(tag) == 2 and tag[0] == "h" and tag[1] in "123456":
        props["heading"] = int(tag[1])
    if tag == "li":
        lists = [
            a for a in node.iterancestors() if isinstance(a.tag, str) and a.tag in ("ul", "ol")
        ]
        if lists:
            kind = "number" if lists[0].tag == "ol" else "bullet"
            props["list"] = (kind, min(8, len(lists) - 1))
    return props


@dataclass
class HtmlImage:
    """A picture from pasted HTML: ``<img>`` with a ``data:`` or local ``file:`` source."""

    data: bytes
    ext: str
    width: float | None = None  # points, from the width/height attributes
    height: float | None = None
    alt: str = ""


@dataclass
class HtmlTable:
    """A pasted ``<table>``: rows of cells; a cell is a list of paragraphs of runs."""

    rows: list[list[list[list[tuple[Any, Any]]]]] = field(default_factory=list)
    spans: list[list[int]] = field(default_factory=list)  # colspan of each cell

    @property
    def num_cols(self) -> int:
        return max((sum(r) for r in self.spans), default=0)


# Largest picture accepted from pasted HTML (decoded or read from disk).
_MAX_IMAGE_BYTES = 20 * 1024 * 1024
_IMAGE_EXTS = {"png", "jpeg", "jpg", "gif", "bmp", "webp", "tiff", "svg+xml"}


def _image_from_src(src: str) -> tuple[bytes, str] | None:
    """Image bytes and extension for a ``data:`` URI or a local ``file:`` URL.

    Remote (http/https) sources are not fetched: pasting must not touch the network.
    """
    import base64
    import binascii
    import logging
    from pathlib import Path
    from urllib.parse import unquote, urlparse
    from urllib.request import url2pathname

    src = (src or "").strip()
    if src.lower().startswith("data:image/"):
        head, _, payload = src.partition(",")
        ext = head[len("data:image/") :].split(";", 1)[0].lower()
        if ext not in _IMAGE_EXTS or ";base64" not in head.lower():
            return None
        try:
            data = base64.b64decode(payload, validate=False)
        except (binascii.Error, ValueError):
            logging.getLogger(__name__).warning("Pasted image has invalid base64 data")
            return None
        if not data or len(data) > _MAX_IMAGE_BYTES:
            return None
        return data, "jpeg" if ext == "jpg" else ext.split("+", 1)[0]
    if src.lower().startswith("file:"):
        path = Path(url2pathname(unquote(urlparse(src).path)))
        ext = path.suffix.lower().lstrip(".")
        if ext not in _IMAGE_EXTS:
            return None
        try:
            if not path.is_file() or path.stat().st_size > _MAX_IMAGE_BYTES:
                return None
            return path.read_bytes(), ext
        except OSError:
            logging.getLogger(__name__).warning("Cannot read pasted image %s", path, exc_info=True)
            return None
    return None


def _length_pt(value: str | None) -> float | None:
    """Points for an HTML width/height attribute (CSS pixels or ``pt``)."""
    if not value:
        return None
    v = value.strip().lower()
    try:
        if v.endswith("pt"):
            return float(v[:-2])
        return round(float(v.removesuffix("px")) * 0.75, 2)
    except ValueError:
        return None


def html_to_blocks(html_text: str) -> list[Any]:
    """Parse an HTML clipboard fragment into blocks (#521).

    A block is either a paragraph (a list of ``(text, RunProperties)`` runs, where an
    :class:`HtmlImage` may stand in place of the text) or an :class:`HtmlTable`.
    """
    import re

    from lxml import html as lxml_html

    from atboffice.modules.writer.models.properties import RunProperties

    if not html_text or not html_text.strip():
        return []

    frag_m = re.search(
        r"<!--StartFragment-->(.*?)<!--EndFragment-->",
        html_text,
        flags=re.DOTALL | re.IGNORECASE,
    )
    snippet = frag_m.group(1) if frag_m else html_text
    if not snippet.strip():
        return []

    try:
        root = lxml_html.fragment_fromstring(snippet, create_parent="div")
    except Exception:
        logging.getLogger(__name__).warning("Cannot parse pasted HTML", exc_info=True)
        return []
    return _parse_flow(root, RunProperties(), tables=True)


def _parse_flow(root: Any, base_pr: Any, *, tables: bool) -> list[Any]:
    """Blocks of the content of ``root``; nested tables are flattened when not ``tables``."""
    import re

    blocks: list[Any] = [HtmlParagraph()]
    # Indices of paragraphs that are empty on purpose (<p></p>, <p><br></p>): kept (#521).
    kept_empty: set[int] = set()
    block_tags = {"p", "div", "li", "h1", "h2", "h3", "h4", "h5", "h6", "blockquote", "tr"}
    skip_tags = {"style", "script", "head", "meta", "title"}

    def _cur() -> list[tuple[Any, Any]]:
        if not isinstance(blocks[-1], list):
            blocks.append(HtmlParagraph())
        return blocks[-1]

    def _append_text(txt: str | None, r_pr: Any) -> None:
        if not txt:
            return
        cleaned = txt.replace("\r\n", "\n").replace("\r", "\n")
        cleaned = re.sub(r"[ \t]*\n[ \t]*", " ", cleaned)
        para = _cur()
        if cleaned == "" or (cleaned == " " and not para):
            return
        cleaned = cleaned.replace("\u2003", "\t")
        if para and isinstance(para[-1][0], str) and para[-1][1] == r_pr:
            prev_t, prev_p = para[-1]
            para[-1] = (prev_t + cleaned, prev_p)
        else:
            para.append((cleaned, r_pr))

    def _table(node: Any, cur_pr: Any) -> HtmlTable:
        tbl = HtmlTable()
        for tr in node.iter("tr"):
            # Rows of a nested table belong to that table, not this one.
            if next((a for a in tr.iterancestors("table")), None) is not node:
                continue
            row: list[list[list[tuple[Any, Any]]]] = []
            spans: list[int] = []
            for td in tr:
                if not isinstance(td.tag, str) or td.tag.lower() not in ("td", "th"):
                    continue
                pr = _apply_html_style(cur_pr, "b" if td.tag.lower() == "th" else "", {})
                cell = [b for b in _parse_flow(td, pr, tables=False) if isinstance(b, list)]
                row.append(cell or [[]])
                try:
                    spans.append(max(1, min(63, int(td.get("colspan", "1")))))
                except ValueError:
                    spans.append(1)
            if row:
                tbl.rows.append(row)
                tbl.spans.append(spans)
        return tbl

    def _walk(node: Any, cur_pr: Any) -> None:
        tag = node.tag.lower() if isinstance(node.tag, str) else ""
        if tag in skip_tags:
            return
        if tag == "br":
            if not _cur():
                kept_empty.add(len(blocks) - 1)
            blocks.append(HtmlParagraph())
            return
        if tag == "img":
            found = _image_from_src(node.get("src", ""))
            if found is not None:
                img = HtmlImage(
                    data=found[0],
                    ext=found[1],
                    width=_length_pt(node.get("width")),
                    height=_length_pt(node.get("height")),
                    alt=node.get("alt", "") or "",
                )
                _cur().append((img, cur_pr))
            elif node.get("alt"):
                _append_text(node.get("alt"), cur_pr)
            return
        if tag == "table" and tables and node is not root:
            tbl = _table(node, cur_pr)
            if tbl.rows:
                if isinstance(blocks[-1], list) and not blocks[-1]:
                    blocks.pop()
                blocks.append(tbl)
                blocks.append(HtmlParagraph())
            return
        if tag in ("td", "th") and node.getprevious() is not None:
            _cur().append(("\t", cur_pr))  # cells of a flattened row are tab separated
        nxt_pr = _apply_html_style(cur_pr, tag, dict(node.attrib)) if tag else cur_pr
        if tag in block_tags and node is not root and _cur():
            blocks.append(HtmlParagraph())
        if tag in block_tags and node is not root and tag != "tr":
            cur = _cur()
            if isinstance(cur, HtmlParagraph):
                cur.props.update(_paragraph_props(node, tag))
        _append_text(node.text, nxt_pr)
        for child in node:
            _walk(child, nxt_pr)
            _append_text(child.tail, nxt_pr)
        if tag in block_tags and node is not root:
            if _cur():
                blocks.append(HtmlParagraph())
            elif tag in ("p", "div") and not (node.text or "").strip() and len(node) <= 1:
                kept_empty.add(len(blocks) - 1)  # an empty line
                blocks.append(HtmlParagraph())

    _walk(root, base_pr)
    while len(blocks) > 1 and blocks[-1] == [] and len(blocks) - 1 not in kept_empty:
        blocks.pop()
    if not any(blocks):
        return []
    return [b for i, b in enumerate(blocks) if b or i in kept_empty]
