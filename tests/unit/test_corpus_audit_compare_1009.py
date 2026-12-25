# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The LibreOffice comparison of the corpus audit (#1009), with a stand-in for soffice."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from atboffice.deep.audit import compare
from atboffice.deep.audit.signals import is_lost, package_signals
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel
from atboffice.modules.writer.io import write_docx
from atboffice.modules.writer.models.document import Document, Paragraph, TextItem
from atboffice.modules.writer.models.properties import RunProperties
from tests._legacy_fixtures import build_biff8_xls

_ROOT = Path(__file__).resolve().parents[2]

pytestmark = pytest.mark.skipif(os.name == "nt", reason="the stand-in is a shell command")


def _document(*texts: str, **look: object) -> bytes:
    doc = Document()
    runs = [TextItem(text, RunProperties(**look)) for text in texts]
    doc.main.blocks = [Paragraph(runs=runs)]
    return write_docx(doc)


def _workbook() -> bytes:
    workbook = WorkbookModel()
    sheet = workbook.sheets[0]
    for row in range(5):
        sheet.set_cell_value(row, 0, row)
    sheet.cells[(4, 0)].formula = "A1+1"
    return write_xlsx(workbook)


def _stand_in(folder: Path, body: str) -> str:
    """A command that is called as soffice is; ``body`` sees kind, out and the files."""
    script = folder / "soffice.py"
    script.write_text(
        "import pathlib, shutil, sys, time\n"
        "args = sys.argv[1:]\n"
        "kind = args[args.index('--convert-to') + 1]\n"
        "out = pathlib.Path(args[args.index('--outdir') + 1])\n"
        "files = [pathlib.Path(a) for a in args[args.index('--outdir') + 2:]]\n" + body
    )
    command = folder / "soffice"
    command.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n')
    command.chmod(0o755)
    return str(command)


def test_signals_count_covered_characters_not_runs() -> None:
    one = package_signals("word", _document("ab cd", kern=14.0))
    two = package_signals("word", _document("ab ", "cd", kern=14.0))
    assert one["text characters"] == two["text characters"] == 4
    assert one["characters with kerning (w:kern)"] == 5
    assert two["characters with kerning (w:kern)"] == 5


def test_signals_of_a_workbook() -> None:
    found = package_signals("excel", _workbook())
    assert (found["cells with a value"], found["cells with a formula"]) == (5, 1)


@pytest.mark.parametrize(
    ("name", "original", "ours", "theirs", "want"),
    [
        ("tables", 3, 1, 3, True),
        ("tables", 3, 1, 1, False),  # both lose it
        ("tables", 3, 3, 4, False),  # LibreOffice adds one
        ("cells with a formula", None, 0, 9, True),  # an .xls has no counts of its own
        ("“Bookmark not defined” errors", 0, 2, 0, True),
        ("“Bookmark not defined” errors", 2, 2, 2, False),
    ],
)
def test_only_what_libreoffice_keeps_counts(name, original, ours, theirs, want) -> None:
    assert is_lost(name, original, ours, theirs) is want


def test_comparison_reports_each_file(tmp_path: Path) -> None:
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    (corpus / "same.docx").write_bytes(_document("hello"))
    (corpus / "same.docm").write_bytes(b"PK not a package")
    (corpus / "book.xls").write_bytes(build_biff8_xls())
    richer = tmp_path / "richer.xlsx"
    richer.write_bytes(_workbook())
    command = _stand_in(
        tmp_path,
        "for f in files:\n"
        "    if f.suffix == '.docm': continue\n"
        f"    source = {str(richer)!r} if kind == 'xlsx' else f\n"
        "    shutil.copyfile(source, out / (f.stem + '.' + kind))\n",
    )
    files = sorted(corpus.iterdir())
    seen: list[str] = []
    entries = compare.compare_files(
        files, command, workers=1, timeout=60, report=lambda e: seen.append(e["file"])
    )
    found = {e["file"]: e for e in entries}
    assert sorted(seen) == sorted(found) == [f.name for f in files]
    assert (found["same.docx"]["atb_status"], found["same.docx"]["lo_status"]) == ("ok", "ok")
    assert found["same.docx"]["lost"] == []
    assert found["same.docx"]["metrics"]["text characters"] == {"orig": 5, "atb": 5, "lo": 5}
    assert found["same.docm"]["atb_status"].startswith("rejected")
    assert found["same.docm"]["lo_status"] == "rejected"
    book = found["book.xls"]
    assert book["metrics"]["cells with a formula"] == {"orig": None, "atb": 0, "lo": 1}
    assert "cells with a formula" in book["lost"]

    table = compare.summary_table(entries)
    assert "| word | 2 | 1 | 1 | 0 |" in table
    assert "| excel | cells with a formula | 1 | book.xls (1) |" in table


def test_a_hanging_libreoffice_is_stopped(tmp_path: Path) -> None:
    command = _stand_in(tmp_path, "time.sleep(60)\n")
    start = time.monotonic()
    ended = compare._soffice(command, tmp_path / "p", "docx", tmp_path, [tmp_path / "a.doc"], 1.0)
    assert not ended
    assert time.monotonic() - start < 20


def test_the_script_skips_without_libreoffice(tmp_path: Path) -> None:
    (tmp_path / "a.docx").write_bytes(_document("a"))
    script = str(_ROOT / "scripts" / "run_corpus_audit.py")
    done = subprocess.run(
        [sys.executable, script, "--corpus-dir", str(tmp_path), "--compare-libreoffice"],
        capture_output=True,
        text=True,
        cwd=_ROOT,
        env={**os.environ, "PATH": str(tmp_path)},
        timeout=120,
    )
    assert done.returncode == 0
    assert "skipped" in done.stdout


def test_the_report_is_written(tmp_path: Path, monkeypatch, capsys) -> None:
    source = tmp_path / "a.docx"
    source.write_bytes(_document("a"))
    command = _stand_in(
        tmp_path, "for f in files: shutil.copyfile(f, out / (f.stem + '.' + kind))\n"
    )
    monkeypatch.setattr(compare, "find_soffice", lambda: command)
    output = tmp_path / "report.jsonl"
    assert compare.run_comparison([source], workers=1, timeout=60, output=output) == 0
    (line,) = output.read_text(encoding="utf-8").splitlines()
    assert json.loads(line)["file"] == "a.docx"
    assert "ATBOffice opens" in output.with_suffix(".md").read_text(encoding="utf-8")
    assert "nothing" in capsys.readouterr().out
