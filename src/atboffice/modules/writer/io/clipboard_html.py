# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Formatted (HTML) clipboard flavour for a Quire selection."""

from __future__ import annotations

import html
from typing import Any

from atboffice.modules.writer.models.document import ilen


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


def paragraph_html(p: Any, start: int = 0, end: int | None = None) -> str:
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
    return "".join(pieces)


def selection_html(segments: list[tuple[Any, int, int | None]]) -> str:
    """``segments`` = [(paragraph, start, end)] in document order."""
    body = "".join(f"<p>{paragraph_html(p, a, b)}</p>" for p, a, b in segments)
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
            pass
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


def html_to_paragraphs(html_text: str) -> list[list[tuple[str, Any]]]:
    """Parse HTML clipboard fragment into paragraphs of ``(text, RunProperties)`` runs."""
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
        return []

    paragraphs: list[list[tuple[str, Any]]] = [[]]
    # Indices of paragraphs that are empty on purpose (<p></p>, <p><br></p>): kept (#521).
    kept_empty: set[int] = set()
    block_tags = {"p", "div", "li", "h1", "h2", "h3", "h4", "h5", "h6", "blockquote", "tr"}
    skip_tags = {"style", "script", "head", "meta", "title"}

    def _append_text(txt: str | None, r_pr: Any) -> None:
        if not txt:
            return
        cleaned = txt.replace("\r\n", "\n").replace("\r", "\n")
        cleaned = re.sub(r"[ \t]*\n[ \t]*", " ", cleaned)
        if cleaned == "" or (cleaned == " " and not paragraphs[-1]):
            return
        cleaned = cleaned.replace("\u2003", "\t")
        if paragraphs[-1] and paragraphs[-1][-1][1] == r_pr:
            prev_t, prev_p = paragraphs[-1][-1]
            paragraphs[-1][-1] = (prev_t + cleaned, prev_p)
        else:
            paragraphs[-1].append((cleaned, r_pr))

    def _walk(node: Any, cur_pr: Any) -> None:
        tag = node.tag.lower() if isinstance(node.tag, str) else ""
        if tag in skip_tags:
            return
        if tag == "br":
            if not paragraphs[-1]:
                kept_empty.add(len(paragraphs) - 1)
            paragraphs.append([])
            return
        if tag in ("td", "th") and node.getprevious() is not None:
            paragraphs[-1].append(("\t", cur_pr))  # cells of a row are tab separated
        nxt_pr = _apply_html_style(cur_pr, tag, dict(node.attrib)) if tag else cur_pr
        if tag in block_tags and node is not root and paragraphs[-1]:
            paragraphs.append([])
        _append_text(node.text, nxt_pr)
        for child in node:
            _walk(child, nxt_pr)
            _append_text(child.tail, nxt_pr)
        if tag in block_tags and node is not root:
            if paragraphs[-1]:
                paragraphs.append([])
            elif tag in ("p", "div") and not (node.text or "").strip() and len(node) <= 1:
                kept_empty.add(len(paragraphs) - 1)  # an empty line
                paragraphs.append([])

    _walk(root, RunProperties())
    while len(paragraphs) > 1 and not paragraphs[-1] and len(paragraphs) - 1 not in kept_empty:
        paragraphs.pop()
    if not any(paragraphs):
        return []
    return [runs for i, runs in enumerate(paragraphs) if runs or i in kept_empty]
