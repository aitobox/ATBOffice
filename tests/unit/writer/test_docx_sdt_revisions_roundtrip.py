# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Tests for DOCX Content Controls (SDT) and Revisions (Track Changes) Roundtrip Preservation.

Tests issue #286:
- poi__60316.docx: 27 content controls in body and drawing textboxes must be preserved.
- libreoffice__tdf125881.docx: ins and del revision tags must be preserved roundtrip.
- Relationships in word/_rels/document.xml.rels (customXml, etc.) must remain intact.
- Lossy saving protection: cancellation aborts saving without file corruption.
"""

from __future__ import annotations

import io
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.models.document import (
    Document,
    Paragraph,
    SdtEndItem,
    SdtStartItem,
    TextItem,
)
from atboffice.modules.writer.models.properties import RevisionStamp, RunProperties

CORPUS_POI = Path("tests/docs/word/docx/poi__60316.docx")
CORPUS_TDF = Path("tests/docs/word/docx/libreoffice__tdf125881.docx")


def test_poi_60316_sdt_roundtrip_preservation():
    """Verify that all 27 content controls in poi__60316.docx are preserved on roundtrip."""
    assert CORPUS_POI.exists(), f"Missing corpus file: {CORPUS_POI}"

    # Read original
    doc = read_docx(CORPUS_POI)
    assert len(doc.main.blocks) > 0

    # Write out
    out_bytes = write_docx(doc)
    assert len(out_bytes) > 0

    # Inspect XML in saved archive
    with zipfile.ZipFile(io.BytesIO(out_bytes)) as zf:
        doc_xml = zf.read("word/document.xml")
        root = ET.fromstring(doc_xml)
        sdts = list(root.iter("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}sdt"))
        assert len(sdts) == 27, f"Expected 27 sdt elements, got {len(sdts)}"

        # Check relationships in document.xml.rels
        rels_xml = zf.read("word/_rels/document.xml.rels")
        rels_root = ET.fromstring(rels_xml)
        rel_tag = "{http://schemas.openxmlformats.org/package/2006/relationships}Relationship"
        custom_rels = [
            r for r in rels_root.iter(rel_tag) if "customXml" in r.attrib.get("Type", "")
        ]
        assert len(custom_rels) >= 2, f"Expected customXml rels preserved, got {len(custom_rels)}"

    # Re-open saved package and verify no crash
    doc2 = read_docx(io.BytesIO(out_bytes))
    assert len(doc2.main.blocks) == len(doc.main.blocks)


def test_tdf125881_revisions_roundtrip_preservation():
    """Verify paragraph mark revisions in libreoffice__tdf125881.docx are preserved."""
    assert CORPUS_TDF.exists(), f"Missing corpus file: {CORPUS_TDF}"

    doc = read_docx(CORPUS_TDF)
    out_bytes = write_docx(doc)

    with zipfile.ZipFile(io.BytesIO(out_bytes)) as zf:
        doc_xml = zf.read("word/document.xml")
        root = ET.fromstring(doc_xml)
        ins_elems = list(
            root.iter("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}ins")
        )
        del_elems = list(
            root.iter("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}del")
        )

        assert len(ins_elems) >= 2, f"Expected at least 2 ins elements, got {len(ins_elems)}"
        assert len(del_elems) >= 1, f"Expected at least 1 del elements, got {len(del_elems)}"

    # Re-open saved package
    doc2 = read_docx(io.BytesIO(out_bytes))
    p0 = doc2.main.blocks[0]
    assert p0.mark_ins is not None
    assert p0.mark_ins.author == "Szerző"


def test_inline_sdt_synthetic_roundtrip():
    """Verify synthetic inline SDT item start and end markers roundtrip cleanly."""
    doc = Document()
    p = Paragraph()
    shell_xml = (
        '<w:sdt xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        '<w:sdtPr><w:alias w:val="Test Control"/><w:tag w:val="TEST"/></w:sdtPr>'
        "<w:sdtContent></w:sdtContent></w:sdt>"
    )
    control = {
        "key": "ctrl_test_1",
        "shell_xml": shell_xml,
        "alias": "Test Control",
        "tag": "TEST",
    }
    p.runs.append(SdtStartItem(control=control))
    p.runs.append(TextItem(text="Hello Inside Control"))
    p.runs.append(SdtEndItem(key="ctrl_test_1"))
    doc.main.blocks.append(p)

    out_bytes = write_docx(doc)
    with zipfile.ZipFile(io.BytesIO(out_bytes)) as zf:
        doc_xml = zf.read("word/document.xml")
        root = ET.fromstring(doc_xml)
        sdt = root.find(".//{http://schemas.openxmlformats.org/wordprocessingml/2006/main}sdt")
        assert sdt is not None
        alias = sdt.find(".//{http://schemas.openxmlformats.org/wordprocessingml/2006/main}alias")
        assert alias is not None
        val_attr = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}val"
        assert alias.attrib.get(val_attr) == "Test Control"


def test_run_revisions_synthetic_roundtrip():
    """Verify synthetic run-level ins and del revisions roundtrip cleanly."""
    doc = Document()
    p = Paragraph()
    ins_stamp = RevisionStamp(author="Alice", date="2026-11-05T12:00:00Z", id=101)
    del_stamp = RevisionStamp(author="Bob", date="2026-11-05T12:01:00Z", id=102)

    p.runs.append(TextItem(text="Inserted Text", r_pr=RunProperties(ins=ins_stamp)))
    p.runs.append(TextItem(text="Deleted Text", r_pr=RunProperties(del_rev=del_stamp)))
    doc.main.blocks.append(p)

    out_bytes = write_docx(doc)
    with zipfile.ZipFile(io.BytesIO(out_bytes)) as zf:
        doc_xml = zf.read("word/document.xml")
        root = ET.fromstring(doc_xml)
        ins = root.find(".//{http://schemas.openxmlformats.org/wordprocessingml/2006/main}ins")
        del_elem = root.find(".//{http://schemas.openxmlformats.org/wordprocessingml/2006/main}del")
        assert ins is not None
        author_attr = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}author"
        assert ins.attrib.get(author_attr) == "Alice"
        assert del_elem is not None
        assert del_elem.attrib.get(author_attr) == "Bob"


def test_lossy_save_prompt_cancellation(qapp, tmp_path):
    """Verify saving document with losses prompts user, and cancellation aborts save."""
    from unittest.mock import patch

    from PySide6.QtWidgets import QDialog

    from atboffice.ui.dialogs.compatibility_dialog import CompatibilityDialog
    from atboffice.ui.shell.quire_window import QuireWindow

    win = QuireWindow()
    doc = Document()
    doc.losses.append("Unsupported ActiveX control")
    win.writer_view.canvas_view.set_document(doc)

    target_file = tmp_path / "test_lossy.docx"
    target_file.write_bytes(b"original content")

    # Simulate user clicking Cancel in the Compatibility Checker
    with patch.object(
        CompatibilityDialog, "exec", return_value=QDialog.DialogCode.Rejected
    ) as mock_exec:
        success = win.do_save(target_file)
        assert success is False
        assert mock_exec.called
        # Verify original file content was preserved untouched
        assert target_file.read_bytes() == b"original content"

    # Simulate user clicking Continue
    with patch.object(
        CompatibilityDialog, "exec", return_value=QDialog.DialogCode.Accepted
    ) as mock_exec:
        success = win.do_save(target_file)
        assert success is True
        assert mock_exec.called
        # Verify file was overwritten with valid docx
        assert target_file.read_bytes() != b"original content"


W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def test_inserted_then_deleted_text_nests_del_inside_ins():
    """#752: text inserted and then deleted is ``<w:ins><w:del><w:r><w:delText>``.

    Word refuses a ``<w:delText>`` whose nearest revision wrapper is ``<w:ins>``.
    """
    doc = Document()
    ins_stamp = RevisionStamp(author="Alice", date="2026-12-21T10:00:00Z")
    del_stamp = RevisionStamp(author="Bob", date="2026-12-21T10:05:00Z")
    p = Paragraph(
        runs=[
            TextItem(text="kept "),
            TextItem(text="gone", r_pr=RunProperties(ins=ins_stamp, del_rev=del_stamp)),
        ]
    )
    doc.main.blocks = [p]

    out = write_docx(doc)
    with zipfile.ZipFile(io.BytesIO(out)) as zf:
        root = ET.fromstring(zf.read("word/document.xml"))
    parents = {child: parent for parent in root.iter() for child in parent}
    del_texts = list(root.iter(f"{W_NS}delText"))
    assert [d.text for d in del_texts] == ["gone"]
    run = parents[del_texts[0]]
    wrapper = parents[run]
    assert wrapper.tag == f"{W_NS}del"
    assert wrapper.get(f"{W_NS}author") == "Bob"
    assert parents[wrapper].tag == f"{W_NS}ins"
    assert parents[wrapper].get(f"{W_NS}author") == "Alice"

    # Both revisions survive a reopen.
    again = read_docx(io.BytesIO(out))
    gone = next(r for r in again.main.blocks[0].runs if getattr(r, "text", "") == "gone")
    assert gone.r_pr.ins is not None and gone.r_pr.ins.author == "Alice"
    assert gone.r_pr.del_rev is not None and gone.r_pr.del_rev.author == "Bob"


def test_no_deltext_outside_del_after_overlap_roundtrip():
    """#752: a saved document never has ``<w:delText>`` outside ``<w:del>``."""
    doc = Document()
    stamp = RevisionStamp(author="A", date="2026-12-21T10:00:00Z")
    gone = RevisionStamp(author="B", date="2026-12-21T10:01:00Z")
    doc.main.blocks.append(
        Paragraph(
            runs=[
                TextItem(text="one ", r_pr=RunProperties(ins=stamp)),
                TextItem(text="two ", r_pr=RunProperties(ins=stamp, del_rev=gone)),
                TextItem(text="three", r_pr=RunProperties(del_rev=gone)),
            ]
        )
    )
    out = write_docx(read_docx(io.BytesIO(write_docx(doc))))
    with zipfile.ZipFile(io.BytesIO(out)) as zf:
        root = ET.fromstring(zf.read("word/document.xml"))
    parents = {child: parent for parent in root.iter() for child in parent}
    for dt in root.iter(f"{W_NS}delText"):
        node = parents[dt]
        while node.tag not in (f"{W_NS}ins", f"{W_NS}del", f"{W_NS}p"):
            node = parents[node]
        assert node.tag == f"{W_NS}del"
    for t in root.iter(f"{W_NS}t"):
        node = parents[t]
        while node.tag not in (f"{W_NS}ins", f"{W_NS}del", f"{W_NS}p"):
            node = parents[node]
        assert node.tag != f"{W_NS}del"
