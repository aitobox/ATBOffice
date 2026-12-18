"""Quire's formats are FormatAdapter plugins (#696)."""

from __future__ import annotations

import io
from pathlib import Path

import pytest

from atboffice.model.formats import WRITER, ReadOptions, UnsupportedFormatError, get_format_registry
from atboffice.modules.writer.io.adapters import (
    DOCX_ADAPTER_ID,
    LOSSY_TEXT_WARNING,
    MarkdownZipFormatAdapter,
    read_document,
    write_document,
    writer_adapters,
    writer_for,
)
from atboffice.modules.writer.models.document import (
    Document,
    Paragraph,
    TextItem,
    plain_text,
)


def _doc(*lines: str) -> Document:
    doc = Document()
    doc.main.blocks = []
    for line in lines:
        paragraph = Paragraph()
        paragraph.runs.append(TextItem(text=line))
        doc.main.blocks.append(paragraph)
    return doc


def _texts(doc: Document) -> list[str]:
    return [plain_text(block) for block in doc.main.blocks if isinstance(block, Paragraph)]


def test_every_writer_adapter_is_registered() -> None:
    registry = get_format_registry()
    for adapter in writer_adapters():
        assert registry.get(adapter.id) is not None
        assert adapter.kind == WRITER


@pytest.mark.parametrize("suffix", [".docx", ".rtf", ".html", ".md", ".txt"])
def test_round_trip_through_the_adapter_for_each_extension(tmp_path: Path, suffix: str) -> None:
    target = tmp_path / f"note{suffix}"
    adapter = write_document(_doc("alpha", "beta"), target)
    assert suffix in getattr(adapter, "write_extensions", adapter.extensions)
    result = read_document(target)
    assert _texts(result.model)[:2] == ["alpha", "beta"]
    assert result.metadata["kind"] == WRITER


def test_docx_is_the_adapter_that_asks_about_compatibility(tmp_path: Path) -> None:
    for name in ("a.docx", "a.docm", "a.dotx"):
        adapter = writer_for(tmp_path / name)
        assert adapter is not None and adapter.id == DOCX_ADAPTER_ID


def test_binary_word_97_is_not_saved_or_read(tmp_path: Path) -> None:
    assert writer_for(tmp_path / "old.doc") is None
    legacy = tmp_path / "old.doc"
    legacy.write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 600)
    with pytest.raises(UnsupportedFormatError):
        read_document(legacy)


def test_rtf_and_html_hiding_behind_doc_are_read(tmp_path: Path) -> None:
    rtf = tmp_path / "rtf.doc"
    rtf.write_bytes(b"{\\rtf1\\ansi hello rtf\\par}")
    assert "hello rtf" in " ".join(_texts(read_document(rtf).model))
    html = tmp_path / "page.doc"
    html.write_bytes(b"<p>hello html</p>")  # no Word marker: still HTML once Quire has it
    assert "hello html" in " ".join(_texts(read_document(html).model))


def test_lossy_text_returns_a_warning_instead_of_showing_one(tmp_path: Path) -> None:
    source = tmp_path / "bad.txt"
    source.write_bytes(b"\xef\xbb\xbfok\n\xff\xfe\xfd")
    result = read_document(source)
    assert result.warnings == [LOSSY_TEXT_WARNING]
    assert result.metadata["lossy"] is True


def test_empty_file_opens_as_an_empty_document(tmp_path: Path) -> None:
    source = tmp_path / "empty.docx"
    source.write_bytes(b"")
    result = read_document(source)
    assert result.metadata == {"empty": True}
    assert not any(_texts(result.model))


def test_decrypted_bytes_are_read_as_docx_whatever_the_name(tmp_path: Path) -> None:
    payload = io.BytesIO()
    get_format_registry().write(_doc("secret"), payload, adapter_id=DOCX_ADAPTER_ID)
    result = read_document(tmp_path / "locked.doc", source=payload.getvalue())
    assert "secret" in _texts(result.model)


def test_markdown_zip_is_written_but_not_claimed_on_open(tmp_path: Path) -> None:
    bundle = tmp_path / "bundle.zip"
    write_document(_doc("zipped"), bundle)
    adapter = MarkdownZipFormatAdapter()
    assert not adapter.can_read(bundle, bundle.read_bytes()[:512])
    assert "zipped" in _texts(adapter.read(bundle, ReadOptions()).model)
