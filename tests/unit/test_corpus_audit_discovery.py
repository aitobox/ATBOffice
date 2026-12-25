# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The corpus audit finds the files it is pointed at (#996)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from atboffice.deep.audit.core import EXT_TO_APP, audit_corpus_file, discover_office_files
from atboffice.model.formats import get_format_registry

_ROOT = Path(__file__).resolve().parents[2]
_SCRIPT = _ROOT / "scripts" / "run_corpus_audit.py"


def _touch(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x")
    return path


def test_corpus_audit_discovers_files_below_full_corpus(tmp_path: Path) -> None:
    corpus = tmp_path / "docs" / "full_corpus"
    expected = [_touch(corpus / "excel" / "b.xls"), _touch(corpus / "word" / "a.docx")]
    _touch(corpus / "manifest.json")
    _touch(corpus / "word" / ".hidden.docx")

    assert discover_office_files(corpus) == expected


def test_corpus_audit_of_the_parent_leaves_full_corpus_out(tmp_path: Path) -> None:
    kept = _touch(tmp_path / "docs" / "word" / "a.docx")
    _touch(tmp_path / "docs" / "full_corpus" / "word" / "b.docx")

    assert discover_office_files(tmp_path / "docs") == [kept]


def test_corpus_audit_extensions_match_the_format_registry(tmp_path: Path) -> None:
    kinds = {"word": "writer", "excel": "spreadsheet", "powerpoint": "presentation"}
    registry = get_format_registry()
    for ext, app in EXT_TO_APP.items():
        assert registry.detect_kind(tmp_path / f"file{ext}") == kinds[app]
    for ext in (".dotx", ".dotm", ".dot", ".xltx", ".xltm", ".xlt", ".potx", ".potm", ".ppsx"):
        assert ext in EXT_TO_APP


@pytest.mark.parametrize("ext", ["dotx", "docm"])
def test_corpus_audit_worker_reads_templates(tmp_path: Path, ext: str) -> None:
    source = next((_ROOT / "tests" / "docs" / "word" / "docx").glob("poi__*.docx"))
    target = tmp_path / f"file.{ext}"
    target.write_bytes(source.read_bytes())

    result = audit_corpus_file(target, execute_render=False)

    assert result["app"] == "word"
    assert result["stages"]["parse"] == "ok"


def test_corpus_audit_of_nothing_fails(tmp_path: Path) -> None:
    done = subprocess.run(
        [sys.executable, str(_SCRIPT), "--corpus-dir", str(tmp_path)],
        capture_output=True,
        text=True,
        cwd=_ROOT,
        timeout=60,
    )

    assert done.returncode != 0
    assert "Discovered 0 office files" in done.stdout
