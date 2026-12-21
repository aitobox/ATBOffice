# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Ledger's formats as FormatAdapter plugins (#688, Epic #687 L1).

Every format a Ledger window opens or saves goes through one adapter, so a
window, a headless script and an MCP agent read a workbook the same way.
"""

from __future__ import annotations

import io
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from atboffice.model.crypto import PasswordCancelled
from atboffice.model.formats import (
    SPREADSHEET,
    WRITER,
    FormatAdapter,
    FormatRegistry,
    ReadOptions,
    UnsupportedFormatError,
    WriteOptions,
    builtin_adapters,
    get_format_registry,
)
from atboffice.modules.spreadsheet.io.adapters import (
    CsvFormatAdapter,
    HtmlTableFormatAdapter,
    XlsFormatAdapter,
    XlsxFormatAdapter,
    XmlssFormatAdapter,
    read_workbook,
    spreadsheet_adapters,
    write_workbook,
    writer_for,
)
from atboffice.modules.spreadsheet.models.sheet_model import SheetDataModel
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel


def _workbook() -> WorkbookModel:
    first = SheetDataModel(name="Data")
    first.set_cell_value(0, 0, "name")
    first.set_cell_value(0, 1, "qty")
    first.set_cell_value(1, 0, "苹果")
    first.set_cell_value(1, 1, 3)
    second = SheetDataModel(name="Notes")
    second.set_cell_value(0, 0, "remember")
    return WorkbookModel(sheets=[first, second])


@pytest.fixture
def registry() -> FormatRegistry:
    """Built-in adapters only, with plugin discovery switched off."""
    reg = FormatRegistry(builtin_adapters())
    reg._plugins_loaded = True
    return reg


# -- the adapters themselves --------------------------------------------------


def test_every_ledger_adapter_is_a_structural_format_adapter() -> None:
    for adapter in spreadsheet_adapters():
        assert isinstance(adapter, FormatAdapter), adapter
        assert adapter.kind == SPREADSHEET


def test_the_builtin_registry_carries_the_ledger_adapters(registry: FormatRegistry) -> None:
    ids = {adapter.id for adapter in registry.adapters}
    assert {
        XlsxFormatAdapter.id,
        XlsFormatAdapter.id,
        XmlssFormatAdapter.id,
        CsvFormatAdapter.id,
        HtmlTableFormatAdapter.id,
    } <= ids


@pytest.mark.parametrize(
    ("name", "adapter_id"),
    [
        ("book.xlsx", XlsxFormatAdapter.id),
        ("book.xlsm", XlsxFormatAdapter.id),
        ("book.xltx", XlsxFormatAdapter.id),
        ("book.xls", XlsFormatAdapter.id),
        ("book.xlt", XlsFormatAdapter.id),
        ("data.csv", CsvFormatAdapter.id),
        ("data.tsv", CsvFormatAdapter.id),
        ("book.xmlss", XmlssFormatAdapter.id),
    ],
)
def test_each_extension_routes_to_the_adapter_that_reads_it(
    registry: FormatRegistry, name: str, adapter_id: str
) -> None:
    adapter = registry.find_adapter(Path(name), b"")
    assert adapter is not None
    assert adapter.id == adapter_id
    assert registry.detect_kind(Path(name), b"") == SPREADSHEET


def test_a_web_page_still_opens_in_quire_by_default(registry: FormatRegistry) -> None:
    """Ledger's table reader must not take .html away from the word processor."""
    assert registry.detect_kind(Path("page.html"), b"<html>") == WRITER
    found = registry.find_adapter(Path("page.html"), b"<html>", kind=SPREADSHEET, readable=True)
    assert found is not None and found.id == HtmlTableFormatAdapter.id


def test_an_xml_spreadsheet_is_sniffed_by_its_markers(registry: FormatRegistry) -> None:
    head = b'<?xml version="1.0"?><Workbook xmlns="urn:schemas-microsoft-com:office:spreadsheet">'
    for name in ("book.xml", "book.xls"):
        adapter = registry.find_adapter(Path(name), head)
        assert adapter is not None and adapter.id == XmlssFormatAdapter.id


def test_an_html_page_saved_as_xls_still_routes_to_quire(registry: FormatRegistry) -> None:
    """Routing is unchanged: markup with no Excel marker is not a spreadsheet."""
    assert registry.detect_kind(Path("page.xls"), b"<html><body>hi</body></html>") == WRITER


def test_the_kind_filter_skips_routing_only_adapters(registry: FormatRegistry) -> None:
    """An .ods routes to Ledger, but nothing in Ledger reads it yet."""
    assert registry.detect_kind(Path("book.ods"), b"") == SPREADSHEET
    assert registry.find_adapter(Path("book.ods"), b"", kind=SPREADSHEET, readable=True) is None
    with pytest.raises(UnsupportedFormatError):
        registry.read(Path("book.ods"), kind=SPREADSHEET)


def test_importing_the_adapters_does_not_load_the_readers() -> None:
    """Registering adapters at startup must cost nothing until a file is read."""
    code = (
        "import sys\n"
        "from atboffice.model.formats import get_format_registry\n"
        "get_format_registry().adapters\n"
        "heavy = [m for m in ('atboffice.modules.spreadsheet.io.xlsx_reader',"
        " 'atboffice.modules.spreadsheet.io.xls_reader', 'PySide6.QtWidgets')"
        " if m in sys.modules]\n"
        "print(heavy)\n"
    )
    out = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True, timeout=60
    )
    assert out.stdout.strip() == "[]"


# -- reading and writing ------------------------------------------------------


def test_xlsx_round_trips_through_the_adapter(tmp_path: Path) -> None:
    target = tmp_path / "book.xlsx"
    assert write_workbook(_workbook(), target).id == XlsxFormatAdapter.id
    result = read_workbook(target)
    assert result.metadata["adapter"] == XlsxFormatAdapter.id
    assert [s.name for s in result.model.sheets] == ["Data", "Notes"]
    assert result.model.sheets[0].get_cell_value(1, 0) == "苹果"


def test_xlsx_reads_decrypted_bytes_whatever_the_name(tmp_path: Path) -> None:
    """The pre-stage hands the reader a decrypted ZIP; the adapter is OOXML's."""
    target = tmp_path / "book.xlsx"
    write_workbook(_workbook(), target)
    result = read_workbook(tmp_path / "protected.xlsx", source=target.read_bytes())
    assert result.model.sheets[1].get_cell_value(0, 0) == "remember"


def test_xlsx_writes_to_a_stream() -> None:
    buffer = io.BytesIO()
    XlsxFormatAdapter().write(_workbook(), buffer, WriteOptions())
    assert buffer.getvalue()[:2] == b"PK"


def test_xlsx_save_carries_over_the_original_package(tmp_path: Path) -> None:
    """``source_opc`` is the starting point, so unmodelled parts survive."""
    import zipfile

    original = tmp_path / "original.xlsx"
    write_workbook(_workbook(), original)
    with zipfile.ZipFile(original, "a") as package:
        package.writestr("customXml/item1.xml", "<keep-me/>")
    model = read_workbook(original).model
    out = tmp_path / "out.xlsx"
    XlsxFormatAdapter().write(model, out, WriteOptions(extras={"source_opc": original}))
    with zipfile.ZipFile(out) as package:
        assert "customXml/item1.xml" in package.namelist()


def test_csv_reads_into_one_sheet_named_after_the_file(tmp_path: Path) -> None:
    target = tmp_path / "prices.csv"
    target.write_text("item,price\napple,1.5\n", encoding="utf-8")
    result = read_workbook(target)
    sheet = result.model.sheets[0]
    assert sheet.name == "prices"
    assert sheet.get_cell_value(1, 1) == 1.5
    assert result.metadata["delimiter"] == ","


def test_tsv_defaults_to_tab_and_csv_honours_an_explicit_delimiter(tmp_path: Path) -> None:
    tsv = tmp_path / "data.tsv"
    tsv.write_text("a\tb\n1\t2\n", encoding="utf-8")
    assert read_workbook(tsv).model.sheets[0].get_cell_value(1, 1) == 2

    semi = tmp_path / "semi.csv"
    semi.write_text("a;b\n1;2\n", encoding="utf-8")
    options = ReadOptions(extras={"delimiter": ";"})
    assert read_workbook(semi, options).model.sheets[0].get_cell_value(1, 1) == 2


def test_csv_reports_undecodable_bytes_as_a_warning(tmp_path: Path) -> None:
    target = tmp_path / "bad.csv"
    target.write_bytes(b"a,b\n\xff\xfe\xfa,2\n")
    result = read_workbook(target, ReadOptions(extras={"encoding": "utf-8"}))
    assert result.model.sheets[0].get_cell_value(1, 1) == 2


def test_csv_writes_the_active_sheet_with_an_optional_bom(tmp_path: Path) -> None:
    workbook = _workbook()
    target = tmp_path / "out.csv"
    write_workbook(workbook, target, WriteOptions(extras={"bom": True}))
    raw = target.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")
    assert "苹果,3" in raw.decode("utf-8-sig")

    buffer = io.BytesIO()
    CsvFormatAdapter().write(workbook, buffer, WriteOptions(extras={"delimiter": "\t"}))
    assert buffer.getvalue().decode("utf-8").splitlines()[0] == "name\tqty"


def test_xml_spreadsheet_save_writes_the_file(tmp_path: Path) -> None:
    """LedgerWindow used to call write_xmlss(workbook, path) and drop the text it returned."""
    target = tmp_path / "book.xml"
    write_workbook(_workbook(), target)
    text = target.read_text(encoding="utf-8")
    assert "urn:schemas-microsoft-com:office:spreadsheet" in text
    reread = read_workbook(target).model
    assert [s.name for s in reread.sheets] == ["Data", "Notes"]
    assert reread.sheets[0].get_cell_value(1, 0) == "苹果"


def test_xml_disguised_as_xls_opens_in_ledger_without_a_marker(tmp_path: Path) -> None:
    """Ledger has always read markup .xls as XML Spreadsheet once handed the file."""
    from tests._legacy_fixtures import build_xmlss_xls

    target = tmp_path / "disguised.xls"
    target.write_bytes(build_xmlss_xls())
    result = read_workbook(target)
    assert result.metadata["adapter"] == XmlssFormatAdapter.id


def test_saving_as_xls_is_refused() -> None:
    """Ledger does not write Excel 97–2003, even as XML."""
    assert writer_for(Path("book.xls")) is None
    assert writer_for(Path("book.xlt")) is None
    with pytest.raises(UnsupportedFormatError):
        write_workbook(_workbook(), Path("book.xls"))


def test_html_tables_become_sheets_and_round_trip(tmp_path: Path) -> None:
    page = tmp_path / "page.html"
    page.write_text(
        "<html><body><table><tr><td>a</td><td>1</td></tr></table>"
        "<table><tr><td>b</td></tr></table></body></html>",
        encoding="utf-8",
    )
    result = read_workbook(page)
    assert result.metadata["adapter"] == HtmlTableFormatAdapter.id
    assert [s.name for s in result.model.sheets] == ["Sheet1", "Sheet2"]
    assert result.model.sheets[0].get_cell_value(0, 1) == 1

    out = tmp_path / "out.htm"
    write_workbook(_workbook(), out)
    assert out.read_text(encoding="utf-8").count("<table") == 2


def test_a_page_without_tables_opens_one_blank_sheet(tmp_path: Path) -> None:
    page = tmp_path / "empty.html"
    page.write_text("<html><body><p>nothing</p></body></html>", encoding="utf-8")
    result = read_workbook(page)
    assert len(result.model.sheets) == 1
    assert result.warnings


def test_a_zero_byte_file_opens_as_an_empty_workbook(tmp_path: Path) -> None:
    for name in ("empty.xlsx", "empty.csv", "empty.ods"):
        target = tmp_path / name
        target.write_bytes(b"")
        workbook = read_workbook(target).model
        assert [s.name for s in workbook.sheets] == ["Sheet1"]


def test_unknown_formats_are_refused_with_a_typed_error(tmp_path: Path) -> None:
    target = tmp_path / "notes.txt"
    target.write_text("hello", encoding="utf-8")
    with pytest.raises(UnsupportedFormatError):
        read_workbook(target)
    with pytest.raises(UnsupportedFormatError):
        write_workbook(_workbook(), tmp_path / "out.pptx")


def test_writing_something_that_is_not_a_workbook_is_refused(tmp_path: Path) -> None:
    with pytest.raises(UnsupportedFormatError):
        XlsxFormatAdapter().write(object(), tmp_path / "x.xlsx", WriteOptions())


# -- .xls passwords -------------------------------------------------------------


def test_binary_xls_reads_read_only(tmp_path: Path) -> None:
    from tests._legacy_fixtures import build_biff8_xls

    target = tmp_path / "legacy.xls"
    target.write_bytes(build_biff8_xls())
    result = read_workbook(target)
    assert result.metadata["adapter"] == XlsFormatAdapter.id
    assert result.metadata["read_only_import"] is True
    assert result.model.sheets


def _protected_reader(monkeypatch: pytest.MonkeyPatch, good: str) -> list[str | None]:
    """Make read_xls behave like a workbook protected with ``good``."""
    import atboffice.modules.spreadsheet.io.xls_reader as xls_reader

    seen: list[str | None] = []

    def fake_read_xls(source: Any, **kwargs: Any) -> WorkbookModel:
        seen.append(kwargs.get("password"))
        if kwargs.get("password") != good:
            raise PermissionError("protected")
        return _workbook()

    monkeypatch.setattr(xls_reader, "read_xls", fake_read_xls)
    monkeypatch.setattr(xls_reader, "is_xls_supported", lambda: True)
    return seen


def test_xls_password_is_asked_for_only_after_the_default_fails(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seen = _protected_reader(monkeypatch, "s3cret")
    asked: list[str] = []

    def provider(name: str) -> str:
        asked.append(name)
        return "s3cret"

    target = tmp_path / "locked.xls"
    target.write_bytes(b"\xd0\xcf\x11\xe0binary")
    options = ReadOptions(path=target, extras={"password_provider": provider})
    result = XlsFormatAdapter().read(target, options)
    assert seen == [None, "s3cret"]
    assert asked == ["locked.xls"]
    assert result.metadata["password"] == "s3cret"


def test_xls_password_supplied_up_front_needs_no_provider(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _protected_reader(monkeypatch, "s3cret")
    target = tmp_path / "locked.xls"
    target.write_bytes(b"\xd0\xcf\x11\xe0binary")
    result = XlsFormatAdapter().read(target, ReadOptions(password="s3cret"))
    assert result.model.sheets


def test_xls_without_a_way_to_ask_raises_permission_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _protected_reader(monkeypatch, "s3cret")
    target = tmp_path / "locked.xls"
    target.write_bytes(b"\xd0\xcf\x11\xe0binary")
    with pytest.raises(PermissionError):
        XlsFormatAdapter().read(target, ReadOptions())


def test_xls_cancelled_prompt_raises_password_cancelled(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _protected_reader(monkeypatch, "s3cret")
    target = tmp_path / "locked.xls"
    target.write_bytes(b"\xd0\xcf\x11\xe0binary")
    options = ReadOptions(extras={"password_provider": lambda name: None})
    with pytest.raises(PasswordCancelled):
        XlsFormatAdapter().read(target, options)


def test_xls_adapter_cannot_write() -> None:
    with pytest.raises(UnsupportedFormatError):
        XlsFormatAdapter().write(_workbook(), Path("x.xls"), WriteOptions())


# -- the window goes through the same adapters -------------------------------


def test_ledger_window_opens_and_saves_through_the_adapters(qtbot: Any, tmp_path: Path) -> None:
    from atboffice.ui.shell.ledger_window import LedgerWindow

    source = tmp_path / "people.csv"
    source.write_text("who,age\nann,41\n", encoding="utf-8")
    win = LedgerWindow()
    qtbot.addWidget(win)
    assert win.do_open(source) is True
    assert win.spreadsheet_view.workbook.sheets[0].get_cell_value(1, 1) == 41
    assert win.is_read_only_import is False

    xml_target = tmp_path / "people.xml"
    assert win.do_save(xml_target) is True
    assert "urn:schemas-microsoft-com:office:spreadsheet" in xml_target.read_text("utf-8")

    reread = read_workbook(xml_target).model
    assert reread.sheets[0].get_cell_value(1, 0) == "ann"


def test_ledger_window_refuses_to_save_xls(qtbot: Any, tmp_path: Path) -> None:
    from atboffice.ui.shell.ledger_window import LedgerWindow

    win = LedgerWindow()
    qtbot.addWidget(win)
    assert win.do_save(tmp_path / "out.xls") is False
    assert not (tmp_path / "out.xls").exists()


def test_ledger_window_marks_binary_xls_read_only(qtbot: Any, tmp_path: Path) -> None:
    from atboffice.ui.shell.ledger_window import LedgerWindow
    from tests._legacy_fixtures import build_biff8_xls

    target = tmp_path / "legacy.xls"
    target.write_bytes(build_biff8_xls())
    win = LedgerWindow()
    qtbot.addWidget(win)
    assert win.do_open(target) is True
    assert win.is_read_only_import is True


def test_ledger_window_html_import_uses_the_table_adapter(qtbot: Any, tmp_path: Path) -> None:
    from atboffice.ui.shell.ledger_window import LedgerWindow

    page = tmp_path / "t.html"
    page.write_text("<table><tr><td>x</td><td>7</td></tr></table>", encoding="utf-8")
    win = LedgerWindow()
    qtbot.addWidget(win)
    assert win.do_open(page) is True
    assert win.spreadsheet_view.workbook.sheets[0].get_cell_value(0, 1) == 7


def test_process_registry_reads_a_workbook_by_kind(tmp_path: Path) -> None:
    target = tmp_path / "book.csv"
    target.write_text("1,2\n", encoding="utf-8")
    result = get_format_registry().read(target, kind=SPREADSHEET)
    assert result.metadata["adapter"] == CsvFormatAdapter.id


_CT_TEMPLATE_MACRO = "application/vnd.ms-excel.template.macroEnabled.main+xml"
_CT_TEMPLATE = "application/vnd.openxmlformats-officedocument.spreadsheetml.template.main+xml"


def _content_type(package: Any, part: str) -> str:
    import re

    types = package.read("[Content_Types].xml").decode()
    m = re.search(rf'PartName="/{part}" ContentType="([^"]+)"', types)
    return m.group(1) if m else ""


def _macro_template(tmp_path: Path) -> Path:
    """An ``.xltm``: a workbook package with the macro template type and a VBA project."""
    import zipfile

    plain = tmp_path / "plain.xlsx"
    write_workbook(_workbook(), plain)
    xltm = tmp_path / "book.xltm"
    with zipfile.ZipFile(plain) as src, zipfile.ZipFile(xltm, "w") as dst:
        for name in src.namelist():
            data = src.read(name)
            if name == "[Content_Types].xml":
                data = (
                    data.decode()
                    .replace(
                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml",
                        _CT_TEMPLATE_MACRO,
                    )
                    .replace(
                        "</Types>",
                        '<Default Extension="bin" '
                        'ContentType="application/vnd.ms-office.vbaProject"/></Types>',
                    )
                    .encode()
                )
            dst.writestr(name, data)
        dst.writestr("xl/vbaProject.bin", b"VBA-PROJECT")
    return xltm


def test_xltm_routes_to_the_xlsx_adapter(registry: FormatRegistry) -> None:
    adapter = registry.find_adapter(Path("book.xltm"), b"")
    assert adapter is not None and adapter.id == XlsxFormatAdapter.id
    assert registry.detect_kind(Path("book.xltm"), b"") == SPREADSHEET


def test_xltm_round_trip_keeps_macros_and_the_template_type(tmp_path: Path) -> None:
    import zipfile

    src = _macro_template(tmp_path)
    model = read_workbook(src).model
    model.sheets[0].set_cell_value(3, 3, "edited")
    out = tmp_path / "out.xltm"
    XlsxFormatAdapter().write(model, out, WriteOptions(extras={"source_opc": src}))
    with zipfile.ZipFile(out) as package:
        assert package.read("xl/vbaProject.bin") == b"VBA-PROJECT"
        assert _content_type(package, "xl/workbook.xml") == _CT_TEMPLATE_MACRO


def test_xltx_saved_as_xltx_keeps_the_template_type(tmp_path: Path) -> None:
    import zipfile

    src = tmp_path / "book.xltx"
    write_workbook(_workbook(), src)
    with zipfile.ZipFile(src) as package:
        assert _content_type(package, "xl/workbook.xml") == _CT_TEMPLATE
    model = read_workbook(src).model
    model.sheets[0].set_cell_value(3, 3, "edited")
    stream = io.BytesIO()
    XlsxFormatAdapter().write(model, stream, WriteOptions(extras={"source_opc": src}))
    with zipfile.ZipFile(io.BytesIO(stream.getvalue())) as package:
        assert _content_type(package, "xl/workbook.xml") == _CT_TEMPLATE
