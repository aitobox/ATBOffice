# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``<xdr:txBody>`` of a shape written from the model (the reading side is
``xlsx_drawing_shapes``)."""

from __future__ import annotations

from typing import Any
from xml.sax.saxutils import escape, quoteattr

from atboffice.modules.spreadsheet.models.shape_text import RUN_FIELDS, text_lines

_ALGN = {"center": "ctr", "right": "r"}
_ANCHOR = {"center": "ctr", "bottom": "b"}
_EMU_PER_PX = 9525


def _run_xml(run: dict[str, Any]) -> str:
    color = (str(run["color"] or "").lstrip("#").upper() or "000000")[:6]
    face = quoteattr(str(run["family"]))
    flags = "".join(
        f' {attr}="1"' for attr, key in (("b", "bold"), ("i", "italic")) if run.get(key)
    )
    return (
        f'<a:r><a:rPr lang="en-US" sz="{round(float(run["size"]) * 100)}"{flags}>'
        f'<a:solidFill><a:srgbClr val="{color}"/></a:solidFill>'
        f"<a:latin typeface={face}/><a:ea typeface={face}/></a:rPr>"
        f"<a:t>{escape(run['text'])}</a:t></a:r>"
    )


def _body_pr_xml(obj: Any) -> str:
    attrs = ['vertOverflow="clip"', 'horzOverflow="clip"']
    if not obj.text_wrap:
        attrs.append('wrap="none"')
    if obj.text_vert and obj.text_vert != "horz":
        attrs.append(f"vert={quoteattr(obj.text_vert)}")
    if obj.text_insets is not None:
        names = ("lIns", "tIns", "rIns", "bIns")
        attrs += [
            f'{name}="{round(px * _EMU_PER_PX)}"'
            for name, px in zip(names, obj.text_insets, strict=True)
        ]
    if obj.text_valign in _ANCHOR:
        attrs.append(f'anchor="{_ANCHOR[obj.text_valign]}"')
    if obj.text_upright:
        attrs.append('upright="1"')
    return f"<a:bodyPr {' '.join(attrs)}/>"


def shape_text_body_xml(obj: Any) -> str:
    """The text of ``obj``: one paragraph per line, one run per format."""
    lines = text_lines(obj)
    if lines is None:
        whole = {key: getattr(obj, name) for key, name in RUN_FIELDS.items()}
        lines = [
            {"align": obj.text_align, "runs": [{"text": text, **whole}]}
            for text in (obj.text or "").split("\n")
        ]
    paragraphs = []
    for line in lines:
        algn = _ALGN.get(line["align"])
        p_pr = f'<a:pPr algn="{algn}"/>' if algn else ""
        paragraphs.append(f"<a:p>{p_pr}{''.join(map(_run_xml, line['runs']))}</a:p>")
    return f"<xdr:txBody>{_body_pr_xml(obj)}<a:lstStyle/>{''.join(paragraphs)}</xdr:txBody>"
