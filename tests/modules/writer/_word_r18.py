# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Small Word packages for the tests of Epic #1265.

The issues name corpus files that are not kept in the repository; the tests rebuild the part of
each file that matters.
"""

from __future__ import annotations

import io
import re
import zipfile
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.models.document import Document, Paragraph
from atboffice.modules.writer.models.drawing import ShapeItem
from atboffice.modules.writer.views.canvas_view import WriterCanvasView

NS = (
    'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
    'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
    'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
    'xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape" '
    'xmlns:w14="http://schemas.microsoft.com/office/word/2010/wordml" '
    'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
    'xmlns:v="urn:schemas-microsoft-com:vml" xmlns:o="urn:schemas-microsoft-com:office:office"'
)
_PACKAGE = "http://schemas.openxmlformats.org/package/2006/"
_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"


def docx(
    path: Path,
    body: str,
    parts: Mapping[str, str | bytes] | None = None,
    rels: Mapping[str, tuple[str, str]] | None = None,
    styles: str = "",
) -> Path:
    """Write a document with ``body``; ``rels`` maps an id to a relationship type and target.

    ``parts`` adds or replaces parts, and ``styles`` goes at the end of the style sheet.
    """
    parts = {k: v.encode() if isinstance(v, str) else v for k, v in (parts or {}).items()}
    parts["word/document.xml"] = (f"<w:document {NS}><w:body>{body}</w:body></w:document>").encode()
    plain = io.BytesIO()
    write_docx(Document(), plain)
    with zipfile.ZipFile(plain) as old:
        content = {name: old.read(name) for name in old.namelist()}
    # The writer's own parts have a prefix, so what is added names its namespace.
    links = "".join(
        f'<Relationship xmlns="{_PACKAGE}relationships" Id="{rid}" Type="{_REL}{kind}" '
        f'Target="{target}"/>'
        for rid, (kind, target) in (rels or {}).items()
    )
    name = "word/_rels/document.xml.rels"
    content[name] = re.sub(
        rb"</(\w+:)?Relationships>\s*$", lambda m: links.encode() + m[0], content[name]
    )
    content["word/styles.xml"] = re.sub(
        rb"</(\w+:)?styles>\s*$", lambda m: styles.encode() + m[0], content["word/styles.xml"]
    )
    types = "".join(
        f'<Default xmlns="{_PACKAGE}content-types" Extension="{ext}" ContentType="image/{ext}"/>'
        for ext in ("png", "jpeg")
        if f'Extension="{ext}"'.encode() not in content["[Content_Types].xml"]
    )
    content["[Content_Types].xml"] = re.sub(
        rb"(<(\w+:)?Types[^>]*>)", lambda m: m[0] + types.encode(), content["[Content_Types].xml"]
    )
    with zipfile.ZipFile(path, "w") as new:
        for name, data in {**content, **parts}.items():
            new.writestr(name, data)
    return path


def shape_xml(
    text: str = "",
    *,
    geometry: str = "rect",
    size: tuple[float, float] = (200.0, 200.0),
    props: str = '<a:solidFill><a:srgbClr val="4F81BD"/></a:solidFill>',
    body_pr: str = "<wps:bodyPr/>",
    ident: int = 1,
) -> str:
    """A paragraph with one floating shape of ``size`` points; ``text`` holds its blocks."""
    cx, cy = (round(v * 12700) for v in size)
    box = f"<wps:txbx><w:txbxContent>{text}</w:txbxContent></wps:txbx>" if text else ""
    return (
        '<w:p><w:r><w:drawing><wp:anchor distT="0" distB="0" distL="0" distR="0" simplePos="0" '
        'relativeHeight="1" behindDoc="0" locked="0" layoutInCell="1" allowOverlap="1">'
        '<wp:simplePos x="0" y="0"/><wp:positionH relativeFrom="column"><wp:posOffset>0'
        '</wp:posOffset></wp:positionH><wp:positionV relativeFrom="paragraph"><wp:posOffset>0'
        f'</wp:posOffset></wp:positionV><wp:extent cx="{cx}" cy="{cy}"/><wp:wrapNone/>'
        f'<wp:docPr id="{ident}" name="Shape {ident}"/><a:graphic><a:graphicData '
        'uri="http://schemas.microsoft.com/office/word/2010/wordprocessingShape"><wps:wsp>'
        f'<wps:cNvSpPr/><wps:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{cx}" cy="{cy}"/>'
        f'</a:xfrm><a:prstGeom prst="{geometry}"><a:avLst/></a:prstGeom>{props}</wps:spPr>'
        f"{box}{body_pr}</wps:wsp></a:graphicData></a:graphic></wp:anchor></w:drawing></w:r></w:p>"
    )


def paragraph(text: str) -> str:
    return f"<w:p><w:r><w:t>{text}</w:t></w:r></w:p>"


def shapes(doc: Document) -> list[ShapeItem]:
    return [
        run
        for block in doc.main.blocks
        if isinstance(block, Paragraph)
        for run in block.runs
        if isinstance(run, ShapeItem)
    ]


def saved_part(doc: Any, name: str) -> bytes:
    """``name`` as it is in the package that ``doc`` is saved to."""
    out = io.BytesIO()
    write_docx(doc, out)
    with zipfile.ZipFile(out) as package:
        return package.read(name)


def page_image(doc: Document) -> tuple[QImage, float]:
    """The first page as it is painted on screen, and its pixels to a point."""
    canvas = WriterCanvasView(doc)
    page = canvas.pagination.pages[0]
    rect = QRectF(0, 0, canvas.pt_to_px(page.width), canvas.pt_to_px(page.height))
    image = QImage(int(rect.width()), int(rect.height()), QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    canvas._paint_page_content(painter, rect, page)
    painter.end()
    return image, canvas.pt_to_px(1000.0) / 1000.0
