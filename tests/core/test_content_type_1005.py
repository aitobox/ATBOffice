# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Files whose extension does not fit their content (#1005)."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from atboffice.model.content_type import content_extension, mismatched_extension
from atboffice.model.formats import get_format_registry
from atboffice.modules.presentation.io import write_pptx
from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.modules.spreadsheet.io.adapters import read_workbook
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel
from atboffice.modules.writer.io import write_docx
from atboffice.modules.writer.models.document import Document
from atboffice.ui.shell.ledger_window import LedgerWindow
from atboffice.ui.shell.quire_window import QuireWindow
from tests._legacy_fixtures import build_biff8_xls, build_legacy_doc, build_legacy_ppt


def _workbook() -> bytes:
    workbook = WorkbookModel()
    workbook.sheets[0].set_cell_value(0, 0, 42)
    return write_xlsx(workbook)


def _odf(kind: str) -> bytes:
    import io

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("mimetype", f"application/vnd.oasis.opendocument.{kind}")
        z.writestr("content.xml", "<x/>")
    return buf.getvalue()


def _content(kind: str) -> bytes:
    if kind == ".docx":
        return write_docx(Document())
    if kind == ".xlsx":
        return _workbook()
    if kind == ".pptx":
        return write_pptx(Presentation.create_new())
    if kind == ".xls":
        return build_biff8_xls()
    if kind in (".doc", ".ppt"):
        return build_legacy_doc() if kind == ".doc" else build_legacy_ppt()
    return _odf({".odt": "text", ".ods": "spreadsheet", ".odp": "presentation"}[kind])


_KINDS = {
    ".docx": "writer",
    ".doc": "writer",
    ".odt": "writer",
    ".xlsx": "spreadsheet",
    ".xls": "spreadsheet",
    ".ods": "spreadsheet",
    ".pptx": "presentation",
    ".ppt": "presentation",
    ".odp": "presentation",
}


@pytest.mark.parametrize("real", _KINDS)
@pytest.mark.parametrize("named", [".docx", ".doc", ".xlsm", ".xls", ".pptx", ".pps", ".odt"])
def test_every_mismatch_is_routed_by_content(tmp_path: Path, real: str, named: str) -> None:
    path = tmp_path / f"file{named}"
    path.write_bytes(_content(real))
    same = {".xlsm": ".xlsx", ".pps": ".ppt"}.get(named, named) == real
    assert content_extension(path) == real
    assert mismatched_extension(path) == (None if same else real)
    assert get_format_registry().detect_kind(path) == _KINDS[real]


@pytest.mark.parametrize("named", [".docx", ".xls"])
@pytest.mark.parametrize(
    "content",
    [b"", b"plain text", b"<html></html>", b"PK\x03\x04 cut", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"],
)
def test_the_name_counts_when_the_content_says_nothing(
    tmp_path: Path, named: str, content: bytes
) -> None:
    path = tmp_path / f"file{named}"
    path.write_bytes(content)
    assert mismatched_extension(path) is None
    assert mismatched_extension(tmp_path / f"missing{named}") is None


def test_other_extensions_are_left_alone(tmp_path: Path) -> None:
    path = tmp_path / "archive.zip"
    path.write_bytes(_workbook())
    assert mismatched_extension(path) is None


@pytest.mark.parametrize(("real", "named"), [(".xlsx", ".xls"), (".xls", ".xlsx")])
def test_ledger_reads_either_workbook(tmp_path: Path, real: str, named: str) -> None:
    path = tmp_path / f"book{named}"
    path.write_bytes(_content(real))
    result = read_workbook(path)
    assert result.metadata["adapter"] == f"atboffice.spreadsheet{real}"
    assert result.model.sheets[0].cells


def test_window_opens_tells_and_offers_the_right_name(qtbot, tmp_path: Path) -> None:
    path = tmp_path / "book.xls"
    path.write_bytes(_workbook())
    window = LedgerWindow()
    qtbot.addWidget(window)
    assert window.open_file(path)
    assert window.spreadsheet_view.workbook.sheets[0].get_cell_value(0, 0) == 42
    assert not window.is_read_only_import
    assert ".xlsx" in window.status_bar.currentMessage()
    assert window._default_save_target_path() == str(path.with_suffix(".xlsx"))


def test_window_reads_a_word_file_named_doc(qtbot, tmp_path: Path) -> None:
    path = tmp_path / "text.doc"
    path.write_bytes(_content(".docx"))
    window = QuireWindow()
    qtbot.addWidget(window)
    assert window.open_file(path)
    assert window._default_save_target_path() == str(path.with_suffix(".docx"))


@pytest.mark.parametrize(
    ("real", "named", "says"),
    [
        (".odt", ".docx", "OpenDocument"),
        (".odt", ".odt", "OpenDocument"),
        (".xlsx", ".docx", "Ledger"),
        (".doc", ".docm", ".docm"),
        (".ppt", ".docx", "PowerPoint"),
    ],
)
def test_window_says_what_it_cannot_open(
    qtbot, monkeypatch, tmp_path: Path, real: str, named: str, says: str
) -> None:
    path = tmp_path / f"file{named}"
    path.write_bytes(_content(real))
    window = QuireWindow()
    qtbot.addWidget(window)
    shown: list[str] = []
    monkeypatch.setattr(window, "_show_warning_dialog", lambda title, text: shown.append(text))
    assert not window.open_file(path)
    assert window.last_open_failure == "rejected"
    assert len(shown) == 1 and says in shown[0]


@pytest.mark.parametrize(("real", "named"), [(".xls", ".xlsx"), (".xlsx", ".xls")])
def test_save_asks_for_a_name_and_keeps_the_original(
    qtbot, monkeypatch, tmp_path: Path, real: str, named: str
) -> None:
    path = tmp_path / f"book{named}"
    path.write_bytes(_content(real))
    window = LedgerWindow()
    qtbot.addWidget(window)
    assert window.open_file(path)
    if real == ".xls":
        assert window.is_read_only_import and "97" in window.status_bar.currentMessage()
    asked: list[bool] = []
    monkeypatch.setattr(window, "save_file_as", lambda: asked.append(True) or False)
    assert not window.save_file()
    assert asked == [True]
    assert mismatched_extension(path) == real  # not written over
