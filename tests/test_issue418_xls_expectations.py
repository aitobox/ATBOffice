# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Regression tests for Issue #418: XLS corpus expectations reflect real import results.

23 of the 25 checked-in .xls fixtures import (22 BIFF8 read-only, 1 SpreadsheetML XML
disguised as .xls); two malformed files are rejected with a corrupt error. The manifest
classification and the stage audit must agree with that observed behaviour.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtWidgets import QMessageBox

from atboffice.deep.audit.core import AuditSession, CorpusExpectations, audit_corpus_file
from atboffice.ui.shell.ledger_window import LedgerWindow

MANIFEST = Path("tests/docs/expectations.json")


@pytest.fixture(scope="module")
def manifest() -> CorpusExpectations:
    return CorpusExpectations(MANIFEST)


def test_xls_manifest_has_no_stale_deleted_entries(manifest: CorpusExpectations) -> None:
    assert [it for it in manifest.items if it["format"] == "xls"] == []
    assert manifest.verify_on_disk_hashes() == []


def test_successful_xls_stage_audit_reports_imported(tmp_path: Path) -> None:
    from tests._legacy_fixtures import build_biff8_xls, build_xmlss_xls

    biff_xls = tmp_path / "sample.xls"
    biff_xls.write_bytes(build_biff8_xls())
    xmlss_xls = tmp_path / "xmlss.xls"
    xmlss_xls.write_bytes(build_xmlss_xls())

    for sample in (biff_xls, xmlss_xls):
        res = audit_corpus_file(sample, timeout=20.0)
        assert res["status"] == "imported", res
        assert res["stages"] == {
            "parse": "ok",
            "model": "ok",
            "render": "ok",
            "roundtrip": "skip",
        }


def test_corrupt_xls_stage_audit_reports_corrupt(tmp_path: Path) -> None:
    from tests._legacy_fixtures import build_corrupt_xls

    for variant in (0, 1):
        bad = tmp_path / f"corrupt_{variant}.xls"
        bad.write_bytes(build_corrupt_xls(variant))
        res = audit_corpus_file(bad, timeout=20.0)
        assert res["status"] == "corrupt", res
        assert res["stages"]["parse"] == "rejected_corrupt"
        assert res["stages"]["render"] == "skip"


def test_audit_session_counts_imported_results() -> None:
    session = AuditSession()
    session.record_result({"file": "a.xls", "status": "imported", "expected_match": True})
    summary = session.summary()
    assert summary["imported"] == 1
    assert session.is_passing() is True


def test_successful_xls_open_binds_loaded_path_and_real_data(qtbot, tmp_path: Path) -> None:
    """An empty fallback workbook must not count as a successful XLS import."""
    from tests._legacy_fixtures import build_biff8_xls

    sample = (tmp_path / "AutoFilter.xls").resolve()
    sample.write_bytes(build_biff8_xls())
    win = LedgerWindow()
    qtbot.addWidget(win)
    win.maybe_save_prompt = lambda: True

    assert win.open_file(sample) is True
    assert Path(win.current_file_path).resolve() == sample
    assert win.is_read_only_import is True
    wb = win.spreadsheet_view.workbook
    assert len(wb.sheets) == 3
    assert any(sheet.cells for sheet in wb.sheets)


def test_corrupt_xls_open_is_handled_without_binding_path(
    qtbot, monkeypatch, tmp_path: Path
) -> None:
    from tests._legacy_fixtures import build_corrupt_xls

    dialogs: list[str] = []
    monkeypatch.setattr(
        QMessageBox, "critical", lambda parent, title, text, *a, **kw: dialogs.append(text)
    )
    monkeypatch.setattr(
        QMessageBox, "warning", lambda parent, title, text, *a, **kw: dialogs.append(text)
    )
    win = LedgerWindow()
    qtbot.addWidget(win)
    win.maybe_save_prompt = lambda: True

    sample = (tmp_path / "crash.xls").resolve()
    sample.write_bytes(build_corrupt_xls(0))
    assert win.open_file(sample) is False
    assert win.current_file_path is None
    assert len(dialogs) == 1
