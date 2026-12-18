# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""PDF output for mail merge.

The merge itself is plain model work (``MailMergeEngine.build_merged_document``);
drawing the merged pages needs Qt's printer, so it lives here with the rest of
the layout code and keeps ``modules/writer/models`` free of Qt.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QPointF
from PySide6.QtGui import QColor, QFont, QPageSize, QPainter, QPen
from PySide6.QtPrintSupport import QPrinter

from atboffice.modules.writer.layout.pagination import paginate_document
from atboffice.modules.writer.layout.portions import PortionType
from atboffice.modules.writer.models.document import Document
from atboffice.modules.writer.models.mailmerge import MailMergeEngine


def render_document_pdf(doc: Document, output_path: str | Path) -> None:
    """Paginate ``doc`` and draw its text into an A4 PDF at ``output_path``."""
    printer = QPrinter(QPrinter.PrinterMode.HighResolution)
    printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
    printer.setOutputFileName(str(output_path))
    printer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))

    pag_res = paginate_document(doc)

    painter = QPainter(printer)
    try:
        for i, pg in enumerate(pag_res.pages):
            if i > 0:
                printer.newPage()

            for reg in pg.regions:
                for col in reg.columns:
                    for frag in col.fragments:
                        frag_top = pg.body_top + col.top + frag.top
                        for line in frag.lines:
                            line_y = frag_top + line.top
                            cur_x = pg.body_left + col.left + line.indent_left
                            for po in line.portions:
                                if po.type == PortionType.TEXT and po.text:
                                    font = QFont(po.font_family or "Times New Roman")
                                    font.setPointSizeF(po.font_size or 12.0)
                                    painter.setFont(font)
                                    painter.setPen(QPen(QColor(0, 0, 0)))
                                    painter.drawText(
                                        QPointF(cur_x, line_y + (line.baseline - line.top)),
                                        po.text,
                                    )
                                cur_x += po.width
    finally:
        painter.end()


def export_merged_pdf(engine: MailMergeEngine, src_doc: Document, output_path: str | Path) -> bool:
    """Merge ``src_doc`` with ``engine``'s records and write the result as PDF."""
    merged_doc = engine.build_merged_document(src_doc)
    if not merged_doc:
        return False
    render_document_pdf(merged_doc, output_path)
    return True
