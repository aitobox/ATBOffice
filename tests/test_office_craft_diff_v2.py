# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1171: the interactive PowerPoint checks of ``scripts/office_diff``, run on Lectern."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QStyle, QStyleOptionGraphicsItem

from atboffice.modules.presentation.io.pptx_writer import write_pptx
from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.models.slide import Slide
from atboffice.modules.presentation.models.text import TextBody
from atboffice.modules.presentation.views.shape_item import ShapeGraphicsItem
from atboffice.modules.presentation.views.text_editor import ShapeTextEditorItem
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models.sheet_model import SheetDataModel
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel
from scripts.office_diff.interactive_crud import load_crud_scenarios

REPO_ROOT = Path(__file__).resolve().parents[1]
WORKER = REPO_ROOT / "scripts/office_diff/crud_atb_worker.py"


def _deck(path: Path, slides: int) -> Path:
    pres = Presentation()
    pres.slides[:] = [
        Slide(
            id=f"s{n}",
            layout="blank",
            shapes=[
                Shape(
                    id=f"box{n}",
                    name=f"Box {n}",
                    type="text",
                    x=100,
                    y=120,
                    w=400,
                    h=120,
                    text=TextBody.from_text(f"Original {n}"),
                )
            ],
        )
        for n in range(1, slides + 1)
    ]
    write_pptx(pres, path)
    return path


def _run(
    tmp_path: Path, deck: Path, steps: list[dict[str, Any]], app: str = "powerpoint"
) -> list[dict[str, Any]]:
    spec = {
        "work_copy": str(deck),
        "saves_dir": str(tmp_path / "saves"),
        "shots_dir": str(tmp_path / "shots"),
        "steps": steps,
    }
    (tmp_path / "spec.json").write_text(json.dumps(spec), encoding="utf-8")
    out = tmp_path / "out.json"
    done = subprocess.run(
        [sys.executable, str(WORKER), "--app", app]
        + ["--spec", str(tmp_path / "spec.json"), "--out", str(out)],
        cwd=REPO_ROOT,
        env={**os.environ, "QT_QPA_PLATFORM": "offscreen"},
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert out.is_file(), done.stderr[-2000:]
    found: list[dict[str, Any]] = json.loads(out.read_text(encoding="utf-8"))["steps"]
    return found


def _slide_texts(saved: Path) -> list[str]:
    with zipfile.ZipFile(saved) as zf:
        parts = [n for n in zf.namelist() if n.startswith("ppt/slides/slide")]
        return [zf.read(n).decode("utf-8") for n in sorted(parts)]


def test_the_slide_scenario_works_on_the_slide_it_adds(tmp_path: Path) -> None:
    (scenario,) = load_crud_scenarios("powerpoint", scenario_id="ppt-crud-03-slide-crud")
    steps = scenario["steps"]
    records = _run(tmp_path, _deck(tmp_path / "work.pptx", 3), steps)
    assert [r["ok"] for r in records] == [True] * len(steps)

    boxed, deleted, undone = (
        _slide_texts(tmp_path / "saves" / f"step_{k:02d}_atb.pptx") for k in (2, 3, 4)
    )
    assert (len(boxed), len(deleted), len(undone)) == (4, 3, 4)
    (new,) = [xml for xml in boxed if "New Slide Box" in xml]
    assert "Original" not in new
    # The slides that were there stay.
    for saved in (boxed, deleted, undone):
        for n in (1, 2, 3):
            assert sum(f"Original {n}" in xml for xml in saved) == 1
    assert not any("New Slide Box" in xml for xml in deleted)


def test_the_steps_name_the_slide_after_the_one_they_add() -> None:
    (scenario,) = load_crud_scenarios("powerpoint", scenario_id="ppt-crud-03-slide-crud")
    add, box, delete = scenario["steps"][:3]
    assert box["slide"] == delete["slide"] == add["after_slide"] + 1


def _changed(tmp_path: Path) -> tuple[QImage, list[tuple[int, int]]]:
    idle, active = (
        QImage(str(tmp_path / "shots" / f"step_01_edit_crop_{kind}.png"))
        for kind in ("idle", "active")
    )
    assert not idle.isNull() and idle.size() == active.size()
    return idle, [
        (x, y)
        for y in range(idle.height())
        for x in range(idle.width())
        if abs(idle.pixelColor(x, y).lightness() - active.pixelColor(x, y).lightness()) > 8
    ]


def test_an_edited_shape_differs_only_at_its_text(tmp_path: Path) -> None:
    step = {"step_id": "e", "op": "click_edit_shape", "slide": 0}
    step["locator"] = {"shape_name": "Box 1"}
    (record,) = _run(tmp_path, _deck(tmp_path / "work.pptx", 1), [step])
    assert record["ok"] and record["edit_mode_entered"]
    idle, changed = _changed(tmp_path)
    # No frame crosses the crop: what changes is the caret and the edges of the letters.
    assert len(changed) < 0.02 * idle.width() * idle.height()
    assert max(x for x, _y in changed) < 0.5 * idle.width()
    assert max(y for _x, y in changed) < 0.5 * idle.height()


@pytest.mark.parametrize("state", ["State_HasFocus", "State_Selected"])
def test_the_editor_has_no_focus_rectangle(qapp, state: str) -> None:
    shape = Shape(id="b", type="text", x=0, y=0, w=200, h=60, text=TextBody.from_text("Text"))
    editor = ShapeTextEditorItem(ShapeGraphicsItem(shape))
    images = []
    for flag in (QStyle.StateFlag.State_None, getattr(QStyle.StateFlag, state)):
        image = QImage(220, 80, QImage.Format.Format_ARGB32)
        image.fill(QColor("white"))
        option = QStyleOptionGraphicsItem()
        option.exposedRect = QRectF(0, 0, 220, 80)  # type: ignore[assignment]
        option.state |= flag
        painter = QPainter(image)
        editor.paint(painter, option)
        painter.end()
        assert bool(option.state & flag) == (flag != QStyle.StateFlag.State_None)
        images.append(image)
    assert images[0] == images[1]


def _tall_book(path: Path) -> Path:
    """The cells of the Ledger scenarios: A24 is a number at the bottom of a tall row."""
    wb = WorkbookModel(sheets=[SheetDataModel(name=n) for n in ("Munka1", "Present planner")])
    sheet = wb.sheets[0]
    sheet.set_cell_value(23, 0, 1)
    sheet.set_cell_value(1, 0, "Second")
    sheet.set_cell_value(2, 0, "Third")
    sheet.geometry.set_row_height(23, 38)
    path.write_bytes(write_xlsx(wb))
    return path


@pytest.mark.parametrize(
    "scenario_id",
    [
        "xl-crud-01-cell-edit-mode-and-formula",
        "xl-crud-02-row-insert-delete",
        "xl-crud-03-comment-and-sheet",
    ],
)
def test_every_step_of_the_ledger_scenarios_works(tmp_path: Path, scenario_id: str) -> None:
    (scenario,) = load_crud_scenarios("excel", scenario_id=scenario_id)
    steps = scenario["steps"]
    records = _run(tmp_path, _tall_book(tmp_path / "work.xlsx"), steps, app="excel")
    assert [(r["ok"], r["error"]) for r in records] == [(True, "")] * len(steps)

    def saved(k: int) -> WorkbookModel:
        return read_xlsx(tmp_path / "saves" / f"step_{k:02d}_atb.xlsx")

    if scenario_id.startswith("xl-crud-01"):
        assert saved(3).sheets[0].get_cell_value(0, 26) == 84
        assert [saved(k).sheets[0].get_cell_value(0, 25) for k in (5, 6, 7)] == [None, 42, None]
    elif scenario_id.startswith("xl-crud-02"):
        column = [[saved(k).sheets[0].get_cell_value(r, 0) for r in (1, 2)] for k in (2, 3, 4, 5)]
        assert column == [
            [None, "Second"],
            ["InsertedRow", "Second"],
            ["Second", "Third"],
            ["InsertedRow", "Second"],
        ]
    else:
        comments = saved(1).get_sheet_by_name("Present planner").comments
        assert comments[(0, 25)].text == "CRUD comment"
        assert [len(saved(k).sheets) for k in (1, 2, 3)] == [2, 3, 2]


def test_an_edited_cell_differs_only_at_its_caret(tmp_path: Path) -> None:
    step = {"step_id": "e", "op": "click_edit_cell", "locator": {"sheet": "Munka1", "cell": "A24"}}
    (record,) = _run(tmp_path, _tall_book(tmp_path / "work.xlsx"), [step], app="excel")
    assert record["ok"] and record["edit_mode_entered"]
    idle, changed = _changed(tmp_path)
    # Neither the focus frame nor the number is among what changes: the caret is behind it.
    assert len(changed) < 0.03 * idle.width() * idle.height()
    assert all(x > 0.8 * idle.width() for x, _y in changed)
    assert all(y > 0.3 * idle.height() for _x, y in changed)
