# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""What the embed facade says about a file before it is opened (#1349, #1351)."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from atboffice.embed import NUITKA_EXCLUDES, EmbedCapabilities, create_embed_widget, probe
from atboffice.model.formats import UnsupportedFormatError
from tests._legacy_fixtures import build_biff8_xls
from tests.architecture.layer_rules import EMBED_EXCLUDED

WRITER = (".docx", ".docm", ".dotx", ".dotm")
SPREADSHEET = (".xlsx", ".xlsm", ".xltx", ".xltm")
PRESENTATION = (".pptx", ".pptm", ".ppsx", ".ppsm", ".potx", ".potm")
NOTHING = EmbedCapabilities(
    supported=False,
    kind=None,
    adapter_id=None,
    can_read=False,
    can_write=False,
    supports_encrypted=False,
    suggested_save_ext=None,
)
OLE = bytes.fromhex("d0cf11e0a1b11ae1") + bytes(2048)
RTF = rb"{\rtf1\ansi text}"
WORD_HTML = b'<html xmlns:w="urn:schemas-microsoft-com:office:word"><body>text</body></html>'
WORD_ML = (
    b'<?xml version="1.0"?><?mso-application progid="Word.Document"?>'
    b'<w:wordDocument xmlns:w="http://schemas.microsoft.com/office/word/2003/wordml"/>'
)
EXCEL_ML = (
    b'<?xml version="1.0"?><?mso-application progid="Excel.Sheet"?>'
    b'<Workbook xmlns="urn:schemas-microsoft-com:office:spreadsheet"/>'
)


def made(folder: Path, name: str, data: bytes = b"") -> Path:
    path = folder / name
    path.write_bytes(data)
    return path


@pytest.mark.parametrize(
    ("suffix", "kind", "sample_kind"),
    [
        *((suffix, "writer", "docx") for suffix in WRITER),
        *((suffix, "spreadsheet", "xlsx") for suffix in SPREADSHEET),
        *((suffix, "presentation", "pptx") for suffix in PRESENTATION),
    ],
)
def test_office_packages_can_do_everything(suffix, kind, sample_kind, samples, tmp_path) -> None:
    path = made(tmp_path, f"file{suffix.upper()}", samples[sample_kind].read_bytes())
    caps = probe(str(path))
    assert caps.supported and caps.kind == kind and caps.adapter_id
    assert caps.can_read and caps.can_write and caps.supports_encrypted
    assert caps.suggested_save_ext is None


@pytest.mark.parametrize("suffix", [".xls", ".xlt"])
@pytest.mark.parametrize("data", [build_biff8_xls(), EXCEL_ML], ids=["binary", "xml"])
def test_old_workbooks_are_read_and_saved_as_xlsx(suffix, data, tmp_path) -> None:
    caps = probe(made(tmp_path, f"book{suffix}", data))
    assert caps.kind == "spreadsheet" and caps.can_read and not caps.can_write
    assert caps.suggested_save_ext == ".xlsx"


@pytest.mark.parametrize("suffix", [".doc", ".dot"])
@pytest.mark.parametrize("data", [RTF, WORD_HTML, WORD_ML], ids=["rtf", "html", "wordml"])
def test_disguised_word_files_are_saved_as_docx(suffix, data, tmp_path) -> None:
    caps = probe(made(tmp_path, f"letter{suffix}", data))
    assert caps.kind == "writer" and caps.can_read and not caps.can_write
    assert caps.suggested_save_ext == ".docx"


def test_rtf_and_xml_spreadsheets_are_saved_in_place(tmp_path) -> None:
    for name, data, kind in (
        ("letter.rtf", RTF, "writer"),
        ("book.xml", EXCEL_ML, "spreadsheet"),
        ("book.xmlss", EXCEL_ML, "spreadsheet"),
    ):
        caps = probe(made(tmp_path, name, data))
        assert caps.kind == kind and caps.can_read and caps.can_write, name
        assert caps.suggested_save_ext is None and not caps.supports_encrypted


@pytest.mark.parametrize("suffix", [".doc", ".ppt", ".pps", ".pot", ".odt", ".ods", ".odp", ".abc"])
def test_formats_without_a_reader(suffix, tmp_path) -> None:
    data = b"PK\x03\x04" if suffix.startswith(".od") else OLE
    path = made(tmp_path, f"file{suffix}", data)
    assert probe(path) == probe(path, office_only=False) == NOTHING


def test_missing_files_and_folders(tmp_path) -> None:
    (tmp_path / "folder.docx").mkdir()
    for path in (tmp_path / "missing.docx", tmp_path / "folder.docx", tmp_path, ""):
        assert probe(path) == NOTHING


@pytest.mark.parametrize("suffix", [".txt", ".md", ".markdown", ".csv", ".tsv", ".html", ".htm"])
def test_text_files_are_left_to_the_host(suffix, tmp_path) -> None:
    path = made(tmp_path, f"notes{suffix}", b"a,b\n")
    assert probe(path) == NOTHING
    caps = probe(path, office_only=False)
    assert caps.supported and caps.can_read and caps.can_write
    assert caps.kind == ("spreadsheet" if suffix in (".csv", ".tsv") else "writer")


def test_markdown_bundles_are_left_to_the_host(tmp_path) -> None:
    bundle, other = tmp_path / "notes.zip", tmp_path / "other.zip"
    for path, name in ((bundle, "notes.md"), (other, "program.exe")):
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr(name, "# Title")
    assert probe(bundle) == NOTHING
    assert probe(bundle, office_only=False).adapter_id == "atboffice.writer.markdown_zip"
    assert probe(other, office_only=False) == NOTHING


def test_a_bundle_can_be_opened(tmp_path, qtbot) -> None:
    from atboffice.embed.writer_embed import WriterEmbedWidget

    path = tmp_path / "notes.zip"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("notes.md", "# Title")
    widget = WriterEmbedWidget()
    qtbot.addWidget(widget)
    with qtbot.waitSignal(widget.document_loaded, timeout=5000):
        widget.load_file(path)
    assert widget.find("title") == (0, 1)


@pytest.mark.parametrize(
    ("name", "kind"),
    [
        ("notes.txt", "writer"),
        ("notes.md", "writer"),
        ("notes.html", "writer"),
        ("notes.zip", "writer"),
        ("notes.csv", "spreadsheet"),
    ],
)
def test_the_factory_opens_text_files_when_asked_to(name, kind, tmp_path, qtbot) -> None:
    path = tmp_path / name
    if path.suffix == ".zip":
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("notes.md", "hay")
    else:
        path.write_text("hay", encoding="utf-8")
    with pytest.raises(UnsupportedFormatError):
        create_embed_widget(path)
    widget = create_embed_widget(path, office_only=False)
    qtbot.addWidget(widget)
    assert widget.KIND == kind
    with qtbot.waitSignal(widget.document_loaded, timeout=5000):
        widget.load_file(path)
    assert widget.find("hay") == (0, 1)


def test_excluded_packages_match_the_architecture_gate() -> None:
    ours = tuple(name for name in NUITKA_EXCLUDES if name.startswith("atboffice."))
    assert ours == EMBED_EXCLUDED
    assert not any(name.endswith(".commands") for name in NUITKA_EXCLUDES)


def test_public_names() -> None:
    from atboffice import embed

    assert set(embed.__all__) == {
        "EmbedMode",
        "EmbedCapabilities",
        "EmbedConfig",
        "OfficeEmbedWidget",
        "probe",
        "init_embedded_runtime",
        "create_embed_widget",
        "set_embed_translator",
        "NUITKA_EXCLUDES",
    }
    assert all(hasattr(embed, name) for name in embed.__all__)
