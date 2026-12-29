# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The CRUD worker triggers actions Quire has, and says so when one is missing (#1203)."""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.models.document import (
    Cell,
    Document,
    Paragraph,
    Row,
    Table,
    TextItem,
    reindex,
)
from atboffice.ui.shell.quire_window import QuireWindow
from scripts.office_diff.crud_atb_worker import WORD_TABLE_ROW_ACTIONS

WORKER = Path(__file__).resolve().parents[2] / "scripts/office_diff/crud_atb_worker.py"


def _word_action_ids() -> set[str]:
    """Every action id the Word steps of the worker name."""
    tree = ast.parse(WORKER.read_text(encoding="utf-8"))
    step = next(
        n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "_run_wd_step"
    )
    named = {
        call.args[1].value
        for call in ast.walk(step)
        if isinstance(call, ast.Call)
        and getattr(call.func, "id", "") == "_trigger_action"
        and isinstance(call.args[1], ast.Constant)
    }
    return named | set(WORD_TABLE_ROW_ACTIONS.values()) | {"undo", "redo", "bold"}


def test_quire_has_every_action_of_the_word_steps(qtbot: Any) -> None:
    window = QuireWindow()
    qtbot.addWidget(window)
    ids = _word_action_ids()
    assert "insert_comment" in ids
    assert {i for i in ids if not window.action_registry.has_action(i)} == set()


def _run(tmp_path: Path, steps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    doc = Document()
    row = Row(cells=[Cell(blocks=[Paragraph(runs=[TextItem("a")])]) for _ in range(2)])
    doc.main.blocks = [Table(rows=[row]), Paragraph(runs=[TextItem("end")])]
    reindex(doc)
    work = tmp_path / "work.docx"
    write_docx(doc, str(work))
    folders = {f"{name}_dir": str(tmp_path / name) for name in ("saves", "shots")}
    spec = {"work_copy": str(work), "steps": steps, **folders}
    (tmp_path / "spec.json").write_text(json.dumps(spec), encoding="utf-8")
    out = tmp_path / "out.json"
    done = subprocess.run(
        [sys.executable, str(WORKER), "--app", "word"]
        + ["--spec", str(tmp_path / "spec.json"), "--out", str(out)],
        env={**os.environ, "QT_QPA_PLATFORM": "offscreen"},
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert out.is_file(), done.stderr[-2000:]
    found: list[dict[str, Any]] = json.loads(out.read_text(encoding="utf-8"))["steps"]
    return found


def test_rows_are_inserted_and_deleted(tmp_path: Path) -> None:
    at = {"table_index": 0, "row": 0, "col": 0}
    records = _run(
        tmp_path,
        [{"op": "table_insert_row", "locator": at}, {"op": "table_delete_row", "locator": at}],
    )
    assert [(r["ok"], r["error"]) for r in records] == [(True, ""), (True, "")]


def test_an_unknown_action_is_an_error(tmp_path: Path) -> None:
    (record,) = _run(
        tmp_path, [{"op": "format_text", "format": "no_such_action", "locator": {"text": "end"}}]
    )
    assert not record["ok"]
    assert "unknown_action:no_such_action" in record["error"]


@pytest.mark.parametrize("op", ["table_insert_row", "table_delete_row"])
def test_row_steps_do_not_use_the_names_of_the_steps(op: str) -> None:
    assert WORD_TABLE_ROW_ACTIONS[op] != op
