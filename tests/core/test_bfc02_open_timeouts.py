# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Regression tests for TASK-BFC-02: eliminate hangs/timeouts on valid and protected files."""

from __future__ import annotations

import io
import time
import zipfile
from pathlib import Path

import pytest
from PySide6.QtWidgets import QMessageBox

from atboffice.core.i18n import safe_tr
from atboffice.core.window_manager import WindowManager
from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.spreadsheet.calc.references import translate
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.ui.shell.ledger_window import LedgerWindow
from atboffice.ui.shell.quire_window import QuireWindow
from atboffice.vfs.crypto import EXCEL_DEFAULT_PASSWORD, encrypt_package

_REPO_ROOT = Path(__file__).resolve().parents[2]
_FALLBACK_DOCS = Path(r"D:\work\aitobox\ATBOffice\tests\docs")


def _find_corpus_doc(rel_path: str) -> Path | None:
    """Locate a big_files/full_corpus fixture in the checkout or primary repo."""
    for base in (_REPO_ROOT / "tests" / "docs", _FALLBACK_DOCS):
        cand = base / rel_path
        if cand.exists():
            return cand
    return None


def _build_xlsx_bytes(
    sheets: list[dict[str, str]],
    styles_xml: str | None = None,
) -> bytes:
    """Build a minimal valid in-memory XLSX package."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        sheet_ct = "application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"
        wb_ct = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"
        styles_ct = "application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"
        rels_ct = "application/vnd.openxmlformats-package.relationships+xml"

        sheet_types = "".join(
            f'<Override PartName="/xl/worksheets/sheet{i + 1}.xml" ContentType="{sheet_ct}"/>'
            for i in range(len(sheets))
        )
        z.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            f'<Default Extension="rels" ContentType="{rels_ct}"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            f'<Override PartName="/xl/workbook.xml" ContentType="{wb_ct}"/>'
            f"{sheet_types}"
            f'<Override PartName="/xl/styles.xml" ContentType="{styles_ct}"/>'
            "</Types>",
        )
        z.writestr(
            "_rels/.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/'
            'officeDocument/2006/relationships/officeDocument" '
            'Target="xl/workbook.xml"/>'
            "</Relationships>",
        )
        ws_rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet"
        st_rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles"
        wb_rels = [
            f'<Relationship Id="rId{i + 1}" Type="{ws_rel}" Target="worksheets/sheet{i + 1}.xml"/>'
            for i in range(len(sheets))
        ]
        wb_rels.append(
            f'<Relationship Id="rId{len(sheets) + 1}" Type="{st_rel}" Target="styles.xml"/>'
        )
        z.writestr(
            "xl/_rels/workbook.xml.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f"{''.join(wb_rels)}"
            "</Relationships>",
        )
        sheets_xml = "".join(
            f'<sheet name="{s["name"]}" sheetId="{i + 1}" r:id="rId{i + 1}"/>'
            for i, s in enumerate(sheets)
        )
        z.writestr(
            "xl/workbook.xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            f"<sheets>{sheets_xml}</sheets>"
            "</workbook>",
        )
        default_styles = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            '<fonts count="1"><font><name val="Calibri"/><sz val="11"/></font></fonts>'
            '<fills count="2"><fill><patternFill patternType="none"/></fill>'
            '<fill><patternFill patternType="gray125"/></fill></fills>'
            '<borders count="1"><border><left/><right/><top/><bottom/>'
            "<diagonal/></border></borders>"
            '<cellXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" '
            'borderId="0" xfId="0"/></cellXfs>'
            "</styleSheet>"
        )
        z.writestr("xl/styles.xml", styles_xml or default_styles)
        for i, s in enumerate(sheets):
            z.writestr(f"xl/worksheets/sheet{i + 1}.xml", s["xml"])
    return buf.getvalue()


@pytest.fixture(autouse=True)
def _reset_wm() -> None:
    WindowManager.reset_instance()
    yield
    wm = WindowManager.get_instance()
    wm._is_quitting = True
    for w in list(wm.active_windows):
        w.set_modified(False)
        w.close()
    WindowManager.reset_instance()


def test_read_xlsx_shared_formulas_and_many_merges_fast() -> None:
    """Thousands of shared formulas and merge cells load quickly and accurately."""
    rows_xml: list[str] = []
    merges_xml: list[str] = []
    for r in range(1, 1001):
        cells = [
            f'<c r="A{r}"><v>{r}</v></c>',
            f'<c r="B{r}"><v>{r * 2}</v></c>',
        ]
        if r == 1:
            cells.append('<c r="C1"><f t="shared" ref="C1:C1000" si="0">A1+B1</f><v>3</v></c>')
            cells.append(
                '<c r="D1"><f t="shared" ref="D1:D1000" si="1">SUM($A$1:B1)</f><v>3</v></c>'
            )
        else:
            cells.append(f'<c r="C{r}"><f t="shared" si="0"/><v>{r * 3}</v></c>')
            cells.append(f'<c r="D{r}"><f t="shared" si="1"/><v>{r}</v></c>')
        rows_xml.append(f'<row r="{r}">{"".join(cells)}</row>')
        for idx, c1 in enumerate(("E", "G", "I", "K", "M", "O")):
            c2 = chr(ord(c1) + 1)
            merges_xml.append(f'<mergeCell ref="{c1}{r}:{c2}{r}"/>')

    ws_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f"<sheetData>{''.join(rows_xml)}</sheetData>"
        f'<mergeCells count="{len(merges_xml)}">{"".join(merges_xml)}</mergeCells>'
        "</worksheet>"
    )
    data = _build_xlsx_bytes([{"name": "Sheet1", "xml": ws_xml}])

    t0 = time.perf_counter()
    wb = read_xlsx(data)
    elapsed = time.perf_counter() - t0

    assert elapsed < 3.0
    sheet = wb[0]
    assert len(sheet.merges) == 6000
    assert sheet.get_cell(999, 2).formula == translate("A1+B1", 999, 0)
    assert sheet.get_cell(999, 3).formula == translate("SUM($A$1:B1)", 999, 0)


def test_read_xlsx_strips_massive_empty_undecorated_cells_preserving_decor() -> None:
    """Multi-MB sheets full of empty undecorated <c> tags skip bloat without losing fills."""
    styles_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<fonts count="1"><font><name val="Calibri"/><sz val="11"/></font></fonts>'
        '<fills count="3"><fill><patternFill patternType="none"/></fill>'
        '<fill><patternFill patternType="gray125"/></fill>'
        '<fill><patternFill patternType="solid">'
        '<fgColor rgb="FFFFFF00"/></patternFill></fill></fills>'
        '<borders count="1"><border><left/><right/><top/><bottom/>'
        "<diagonal/></border></borders>"
        '<cellXfs count="3">'
        '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
        '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0" applyAlignment="1">'
        '<alignment horizontal="center"/></xf>'
        '<xf numFmtId="0" fontId="0" fillId="2" borderId="0" xfId="0" applyFill="1"/>'
        "</cellXfs></styleSheet>"
    )

    rows_xml: list[str] = []
    for r in range(1, 501):
        parts = [
            f'<c r="A{r}" s="1"><v>{r}</v></c>',
            f'<c r="B{r}" s="2"/>',
        ]
        # 120 empty undecorated cells per row -> >1.4 MB XML
        for c_idx in range(3, 123):
            col_name = (
                chr(64 + c_idx)
                if c_idx <= 26
                else chr(64 + (c_idx - 1) // 26) + chr(65 + (c_idx - 1) % 26)
            )
            parts.append(f'<c r="{col_name}{r}" s="1"/>')
        rows_xml.append(f'<row r="{r}">{"".join(parts)}</row>')

    ws_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f"<sheetData>{''.join(rows_xml)}</sheetData>"
        "</worksheet>"
    )
    assert len(ws_xml.encode("utf-8")) > 1_000_000
    data = _build_xlsx_bytes([{"name": "Big", "xml": ws_xml}], styles_xml=styles_xml)

    t0 = time.perf_counter()
    wb = read_xlsx(data)
    elapsed = time.perf_counter() - t0

    assert elapsed < 3.0
    sheet = wb[0]
    assert sheet.get_cell_value(0, 0) == 1
    assert sheet.get_cell_value(499, 0) == 500
    decor_cell = sheet.get_cell(0, 1)
    assert decor_cell is not None and decor_cell.bg_color == "#FFFF00"
    assert sheet.get_cell(0, 10) is None


def test_read_xlsx_skipped_empty_cell_preserves_implicit_next_column() -> None:
    """An omitted-r cell after a skipped empty <c r="D1"/> must land in column E (index 4)."""
    ws_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        "<sheetData>"
        '<row r="1">'
        '<c r="D1"/>'
        "<c><v>99</v></c>"
        "</row>"
        "</sheetData>"
        "</worksheet>"
    )
    wb = read_xlsx(_build_xlsx_bytes([{"name": "S1", "xml": ws_xml}]))
    sheet = wb[0]
    assert sheet.get_cell_value(0, 4) == 99
    assert sheet.get_cell(0, 0) is None


def test_ledger_auto_decrypts_excel_default_password_without_prompt(qapp, tmp_path: Path) -> None:
    """Workbooks encrypted with VelvetSweatshop open in Ledger without a password prompt."""
    plain = _build_xlsx_bytes(
        [
            {
                "name": "Sheet1",
                "xml": (
                    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                    '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                    '<sheetData><row r="1"><c r="A1"><v>42</v></c></row></sheetData>'
                    "</worksheet>"
                ),
            }
        ]
    )
    enc_path = tmp_path / "velvet.xlsx"
    enc_path.write_bytes(encrypt_package(plain, passcode=EXCEL_DEFAULT_PASSWORD))

    win = LedgerWindow()
    try:
        t0 = time.perf_counter()
        assert win.open_file(enc_path) is True
        assert time.perf_counter() - t0 < 5.0
        assert win.spreadsheet_view.workbook[0].get_cell_value(0, 0) == 42
    finally:
        win.set_modified(False)
        win.close()
        qapp.processEvents()


def test_offscreen_encrypted_and_corrupt_packages_fail_fast_with_localized_error(
    qapp, monkeypatch, tmp_path: Path
) -> None:
    """Password-protected and corrupt encrypted files fail fast offscreen with safe_tr() errors."""
    dialogs: list[tuple[str, str, str]] = []
    for level in ("warning", "critical"):
        monkeypatch.setattr(
            QMessageBox,
            level,
            lambda _parent, title, text, *_a, _lvl=level, **_k: (
                dialogs.append((_lvl, str(title), str(text))) or QMessageBox.StandardButton.Ok
            ),
        )

    # 1. Valid Agile-encrypted XLSX with non-default password -> fails fast offscreen with warning
    plain_xlsx = _build_xlsx_bytes(
        [
            {
                "name": "Sheet1",
                "xml": (
                    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                    '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                    "<sheetData/></worksheet>"
                ),
            }
        ]
    )
    protected_xlsx = tmp_path / "protected.xlsx"
    protected_xlsx.write_bytes(encrypt_package(plain_xlsx, passcode="custom-secret"))

    # 2. Valid Agile-encrypted DOCX with VelvetSweatshop -> must NOT auto-unlock in Quire
    protected_docx = tmp_path / "protected.docx"
    protected_docx.write_bytes(encrypt_package(b"PK\x03\x04dummy", passcode=EXCEL_DEFAULT_PASSWORD))

    # 3. Corrupt CFB encrypted container (invalid AES keyBits in EncryptionInfo XML)
    corrupt_enc_xlsx = tmp_path / "corrupt_enc.xlsx"
    raw_enc = encrypt_package(plain_xlsx, passcode="custom-secret")
    assert b'keyBits="256"' in raw_enc
    corrupt_enc_xlsx.write_bytes(raw_enc.replace(b'keyBits="256"', b'keyBits="160"'))

    ledger = LedgerWindow()
    quire = QuireWindow()
    try:
        dialogs.clear()
        t0 = time.perf_counter()
        assert ledger.open_file(protected_xlsx) is False
        assert time.perf_counter() - t0 < 5.0
        assert any(
            lvl == "warning"
            and title == safe_tr("打开失败")
            and text == safe_tr("此文档受密码保护，需要输入密码才能打开。")
            for lvl, title, text in dialogs
        )

        dialogs.clear()
        t0 = time.perf_counter()
        assert quire.open_file(protected_docx) is False
        assert time.perf_counter() - t0 < 5.0
        assert any(
            lvl == "warning"
            and title == safe_tr("打开失败")
            and text == safe_tr("此文档受密码保护，需要输入密码才能打开。")
            for lvl, title, text in dialogs
        )

        dialogs.clear()
        t0 = time.perf_counter()
        assert ledger.open_file(corrupt_enc_xlsx) is False
        assert time.perf_counter() - t0 < 5.0
        assert any(
            lvl == "critical" and title == safe_tr("打开失败") and corrupt_enc_xlsx.name in text
            for lvl, title, text in dialogs
        )
    finally:
        for w in (ledger, quire):
            w.set_modified(False)
            w.close()
        qapp.processEvents()


@pytest.mark.parametrize(
    ("rel_path", "reader_kind"),
    [
        ("big_files/excel/5ba20cb53b837.xlsx", "xlsx"),
        ("big_files/excel/5c39c40f04b5a.xlsx", "xlsx"),
        ("big_files/powerpoint/蓝色唯美创意中秋节主题活动策划PPT模板.pptx", "pptx"),
    ],
)
def test_corpus_big_files_parse_within_budget(rel_path: str, reader_kind: str) -> None:
    """Large valid corpus workbooks and presentations parse cleanly in <15s."""
    doc = _find_corpus_doc(rel_path)
    if doc is None:
        pytest.skip(f"Corpus fixture unavailable: {rel_path}")

    t0 = time.perf_counter()
    if reader_kind == "xlsx":
        wb = read_xlsx(doc)
        assert len(wb.sheets) >= 1
    else:
        pres = read_pptx(doc)
        assert len(pres.slides) >= 1
    assert time.perf_counter() - t0 < 15.0


@pytest.mark.parametrize(
    "rel_path",
    [
        "big_files/excel/5c39c40f04b5a.xlsx",
        "full_corpus/excel/poi__0ef0aa7c0ed8__58616.xlsx",
        "full_corpus/excel/poi__dd219306ec93__protect.xlsx",
    ],
)
def test_corpus_valid_workbooks_open_via_window_manager_under_15s(qapp, rel_path: str) -> None:
    """Valid workbooks (including VelvetSweatshop-encrypted ones) open in Ledger in <15s."""
    doc = _find_corpus_doc(rel_path)
    if doc is None:
        pytest.skip(f"Corpus fixture unavailable: {rel_path}")

    wm = WindowManager.get_instance()
    t0 = time.perf_counter()
    win = wm.open_ledger(str(doc))
    elapsed = time.perf_counter() - t0
    assert win is not None
    assert elapsed < 15.0


@pytest.mark.parametrize(
    ("app_name", "rel_path"),
    [
        ("word", "full_corpus/word/poi__be0c66dbdbce__bug53475-password-is-pass.docx"),
        (
            "excel",
            "full_corpus/excel/poi__82a1f79637d2__crash-9bf3cd4bd6f50a8a9339d363c2c7af14b536865c.xlsx",
        ),
        ("excel", "full_corpus/excel/poi__a8d80ce13737__60320-protected.xlsx"),
    ],
)
def test_corpus_protected_and_corrupt_files_reject_fast_with_localized_error(
    qapp, monkeypatch, app_name: str, rel_path: str
) -> None:
    """Protected/fuzz corpus files reject cleanly in <5s with localized error dialogs."""
    doc = _find_corpus_doc(rel_path)
    if doc is None:
        pytest.skip(f"Corpus fixture unavailable: {rel_path}")

    dialogs: list[tuple[str, str, str]] = []
    for level in ("warning", "critical"):
        monkeypatch.setattr(
            QMessageBox,
            level,
            lambda _parent, title, text, *_a, _lvl=level, **_k: (
                dialogs.append((_lvl, str(title), str(text))) or QMessageBox.StandardButton.Ok
            ),
        )

    wm = WindowManager.get_instance()
    t0 = time.perf_counter()
    win = wm.open_quire(str(doc)) if app_name == "word" else wm.open_ledger(str(doc))
    elapsed = time.perf_counter() - t0

    assert win is None
    assert elapsed < 5.0
    assert any(title == safe_tr("打开失败") for _, title, _ in dialogs)


def test_offscreen_password_message_is_translated_in_every_locale() -> None:
    """G-01: the offscreen message says a password is needed, in every shipped locale."""
    import json

    import atboffice.resources as resources

    locale_dir = Path(resources.__file__).parent / "locale"
    source = json.loads((locale_dir / "source" / "zh-CN_to_en.json").read_text(encoding="utf-8"))
    english = source["此文档受密码保护，需要输入密码才能打开。"]
    assert "password" in english.lower() and "incorrect" not in english.lower()
    for name in ("de", "es", "fr", "ja", "ko", "ru", "zh-CN", "zh-Hant"):
        table = json.loads((locale_dir / f"{name}.json").read_text(encoding="utf-8"))
        assert table.get(english), name
