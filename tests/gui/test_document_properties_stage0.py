# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""File > Properties loads from and saves to DOCX/XLSX/PPTX (issue #508)."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path
from typing import Any

import pytest

from atboffice.ui.shell.lectern_window import LecternWindow
from atboffice.ui.shell.ledger_window import LedgerWindow
from atboffice.ui.shell.quire_window import QuireWindow
from atboffice.vfs.doc_props import DocProps, apply_doc_props, read_doc_props

EDITORS = [(QuireWindow, ".docx"), (LedgerWindow, ".xlsx"), (LecternWindow, ".pptx")]


def _new(cls: type, qtbot) -> Any:
    win = cls()
    qtbot.addWidget(win)
    return win


@pytest.mark.parametrize(("cls", "suffix"), EDITORS)
def test_document_properties_round_trip(qtbot, tmp_path: Path, cls: type, suffix: str) -> None:
    win = _new(cls, qtbot)
    meta = win.get_document_metadata()
    meta.title = "Quarterly"
    meta.subject = "Numbers"
    meta.author = "Ann"
    meta.keywords = "q1, plan"
    meta.comments = "Draft"
    meta.category = "Report"
    meta.company = "ACME"
    meta.custom_properties = {"Project": {"type": "text", "value": "Atlas"}}
    win.set_document_metadata(meta)
    assert win.is_modified

    path = tmp_path / f"props{suffix}"
    assert win.save_file(path, confirm_overwrite=False)

    again = _new(cls, qtbot)
    assert again.open_file(path)
    m2 = again.get_document_metadata()
    assert (m2.title, m2.subject, m2.author) == ("Quarterly", "Numbers", "Ann")
    assert (m2.keywords, m2.comments, m2.category, m2.company) == (
        "q1, plan",
        "Draft",
        "Report",
        "ACME",
    )
    assert m2.custom_properties["Project"]["value"] == "Atlas"

    # Saving again without touching the dialog keeps every field.
    path2 = tmp_path / f"props2{suffix}"
    assert again.save_file(path2, confirm_overwrite=False)
    assert read_doc_props(path2.read_bytes()).title == "Quarterly"
    for w in (win, again):
        w.set_modified(False)


def test_untouched_core_fields_and_extensions_are_preserved() -> None:
    core = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/'
        'core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/" '
        'xmlns:dcterms="http://purl.org/dc/terms/" '
        'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
        "<dc:title>Old</dc:title><cp:contentStatus>Final</cp:contentStatus>"
        "<dc:language>fr-FR</dc:language></cp:coreProperties>"
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(
            "[Content_Types].xml",
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Override PartName="/docProps/core.xml" ContentType="application/vnd.'
            'openxmlformats-package.core-properties+xml"/></Types>',
        )
        zf.writestr(
            "_rels/.rels",
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId9" Type="http://schemas.openxmlformats.org/package/2006/'
            'relationships/metadata/core-properties" Target="docProps/core.xml"/></Relationships>',
        )
        zf.writestr("docProps/core.xml", core)
    props = read_doc_props(buf.getvalue())
    assert props.title == "Old"
    props.title = "New"
    out = apply_doc_props(buf.getvalue(), props)
    xml = zipfile.ZipFile(io.BytesIO(out)).read("docProps/core.xml").decode()
    assert "<dc:title>New</dc:title>" in xml
    assert "contentStatus>Final<" in xml and "language>fr-FR<" in xml
    assert read_doc_props(out).title == "New"
    assert isinstance(read_doc_props(b"not a zip"), DocProps)


def test_statistics_are_real_counts(qtbot) -> None:
    quire = _new(QuireWindow, qtbot)
    quire.writer_view.canvas_view.controller.insert_text("one two three")
    meta = quire.get_document_metadata()
    assert meta.words == 3 and meta.pages >= 1
    ledger = _new(LedgerWindow, qtbot)
    ledger_meta = ledger.get_document_metadata()
    assert ledger_meta.sheets == len(ledger.spreadsheet_view.workbook.sheets)
    from atboffice.ui.dialogs.document_properties_dialog import DocumentPropertiesDialog

    dlg = DocumentPropertiesDialog(ledger_meta, ledger)
    assert dlg.table_stats.rowCount() == 7
    lectern = _new(LecternWindow, qtbot)
    assert lectern.get_document_metadata().slides == len(lectern.presentation.slides)
    for w in (quire, ledger, lectern):
        w.set_modified(False)
