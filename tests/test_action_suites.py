# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Regression tests executing the full DOCX, XLSX, and PPTX editing action suites."""

from __future__ import annotations

import importlib
import sys
from pathlib import Path
from typing import Any

_SCRIPTS_DIR = str(Path(__file__).resolve().parent.parent / "scripts")
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)


def _assert_suite_clean(report: Any) -> None:
    failed_steps = [s for s in report.steps if s.status != "PASS"]
    failed_rt = [r for r in report.roundtrip_checks if r.status != "PASS"]
    assert not failed_steps, f"Failed steps: {failed_steps}"
    assert not failed_rt, f"Failed round-trip checks: {failed_rt}"
    assert not report.fallback_toasts, f"Fallback toasts: {report.fallback_toasts}"
    assert not report.exceptions, f"Exceptions: {report.exceptions}"
    assert not report.unexpected_dialogs, f"Unexpected dialogs: {report.unexpected_dialogs}"
    assert report.ok


def test_docx_action_suite(qapp: Any, tmp_path: Path) -> None:
    mod = importlib.import_module("edit_actions_docx")
    report = mod.run_suite(tmp_path / "docx", keep_files=False)
    _assert_suite_clean(report)
    assert len(report.covered_actions) >= 180


def test_xlsx_action_suite(qapp: Any, tmp_path: Path) -> None:
    mod = importlib.import_module("edit_actions_xlsx")
    report = mod.run_suite(tmp_path / "xlsx", keep_files=False)
    _assert_suite_clean(report)
    assert len(report.covered_actions) >= 120


def test_pptx_action_suite(qapp: Any, tmp_path: Path) -> None:
    mod = importlib.import_module("edit_actions_pptx")
    report = mod.run_suite(tmp_path / "pptx", keep_files=False)
    _assert_suite_clean(report)
    assert len(report.covered_actions) >= 150
