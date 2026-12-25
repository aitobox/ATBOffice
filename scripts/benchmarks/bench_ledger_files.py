# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Time rules for whole columns and the reading of large workbooks (#1008).

Run with ``QT_QPA_PLATFORM=offscreen python scripts/benchmarks/bench_ledger_files.py``. The
workbooks of the full corpus are timed when ``scripts/fetch_corpora.py`` was run. Each case
prints the best of ``--repeat`` runs in milliseconds.

Reading takes time in proportion to the cells: 5 to 8 microseconds for each one
(LIBRE_OFFICE-116306-0.xlsx holds 663,000), nearly all of it spent on making one Python object
per cell.
"""

from __future__ import annotations

import argparse
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

_CORPUS = Path(__file__).resolve().parents[2] / "tests" / "docs" / "full_corpus" / "excel"
_WHOLE_COLUMN = 1_048_576


def _best(fn: Callable[[], Any], repeat: int) -> float:
    best = float("inf")
    for _ in range(repeat):
        start = time.perf_counter()
        fn()
        best = min(best, time.perf_counter() - start)
    return best * 1000.0


def _paint(workbook: Any) -> None:
    from atboffice.modules.spreadsheet.view import SpreadsheetView

    view = SpreadsheetView()
    view.workbook = workbook
    view.resize(800, 600)
    view.grab()
    view.close()


def _colour_scales(rows: int) -> Any:
    """``rows`` numbers in three columns, each column with a colour scale of its own."""
    from atboffice.modules.spreadsheet.models.conditional_format import (
        CFVO,
        CFRule,
        CFRuleType,
        ColorScaleRule,
        ConditionalFormat,
    )
    from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel

    workbook = WorkbookModel()
    sheet = workbook.sheets[0]
    for col in range(3):
        for row in range(rows):
            sheet.set_cell_value(row, col, float(row * 7 % 101))
        scale = ColorScaleRule(
            cfvos=[CFVO("min"), CFVO("percentile", 50), CFVO("max")],
            colors=["#F8696B", "#FFEB84", "#63BE7B"],
        )
        rule = CFRule(type=CFRuleType.COLOR_SCALE.value, color_scale=scale, priority=col + 1)
        area = (0, col, _WHOLE_COLUMN - 1, col)
        sheet.add_conditional_format(ConditionalFormat(ranges=[area], rules=[rule]))
    return workbook


def bench_rules(repeat: int) -> dict[str, float]:
    small, large = _colour_scales(7), _colour_scales(20_000)
    return {
        "Paint 21 cells with 3 whole-column colour scales": _best(lambda: _paint(small), repeat),
        "Paint 60,000 cells with the same rules": _best(lambda: _paint(large), repeat),
    }


def bench_corpus(repeat: int) -> dict[str, float]:
    from atboffice.modules.spreadsheet.io.adapters import read_workbook

    out: dict[str, float] = {}
    for name in ("tdf169379.xlsx", "LIBRE_OFFICE-116306-0.xlsx", "ex45698-22488.xls"):
        path = next(_CORPUS.glob(f"*__{name}"), None) if _CORPUS.is_dir() else None
        if path is not None:
            out[f"Read {name}"] = _best(lambda p=path: read_workbook(p), repeat)
            if name.startswith("tdf"):
                model = read_workbook(path).model
                out[f"Paint {name}"] = _best(lambda m=model: _paint(m), repeat)
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeat", type=int, default=3)
    args = parser.parse_args()

    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    for bench in (bench_rules, bench_corpus):
        for label, millis in bench(max(1, args.repeat)).items():
            print(f"{millis:10.1f} ms  {label}", flush=True)
    del app
    return 0


if __name__ == "__main__":
    sys.exit(main())
