# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Time ATBOffice's hot paths on generated large inputs.

Run with ``QT_QPA_PLATFORM=offscreen python scripts/benchmarks/bench_hot_paths.py``.
Each case prints the best of ``--repeat`` runs in milliseconds.
"""

from __future__ import annotations

import argparse
import gc
import sys
import time
from collections.abc import Callable
from typing import Any

ROWS = 20_000


def _best(fn: Callable[[], Any], repeat: int) -> float:
    best = float("inf")
    for _ in range(repeat):
        gc.collect()
        t0 = time.perf_counter()
        fn()
        best = min(best, time.perf_counter() - t0)
    return best * 1000.0


def _workbook(rows: int = ROWS, chain: bool = False) -> Any:
    from atboffice.modules.spreadsheet.models.sheet_model import CellData
    from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel

    wb = WorkbookModel()
    sh = wb.sheets[0]
    for r in range(rows):
        sh.cells[(r, 0)] = CellData(value=float(r % 97))
        sh.cells[(r, 1)] = CellData(value=float(r % 13) + 0.5)
        # Row formulas: arithmetic, IF, and a running total chain.
        sh.cells[(r, 2)] = CellData(formula=f"=A{r + 1}*B{r + 1}+1")
        sh.cells[(r, 3)] = CellData(formula=f'=IF(C{r + 1}>50,"big","small")')
        if not chain:
            sh.cells[(r, 4)] = CellData(formula=f"=ROUND(C{r + 1}/7,2)")
        elif r == 0:
            sh.cells[(r, 4)] = CellData(formula="=C1")
        else:
            sh.cells[(r, 4)] = CellData(formula=f"=E{r}+C{r + 1}")
    # Aggregates over whole columns of the block.
    sh.cells[(0, 6)] = CellData(formula=f"=SUM(A1:A{rows})")
    sh.cells[(1, 6)] = CellData(formula=f"=AVERAGE(C1:C{rows})")
    sh.cells[(2, 6)] = CellData(formula=f'=COUNTIF(D1:D{rows},"big")')
    sh.cells[(3, 6)] = CellData(formula=f"=SUMPRODUCT(A1:A{rows},B1:B{rows})")
    sh.cells[(4, 6)] = CellData(formula=f"=VLOOKUP(42,A1:C{rows},3,FALSE)")
    return wb


def _clear_calc_caches() -> None:
    """Forget parsed formulas, so a recalculation is timed as the first after opening."""
    from atboffice.modules.spreadsheet.calc import dag, parser

    for cached in (
        getattr(parser, "_parse_body_cached", None),
        getattr(dag, "_body_precedents", None),
    ):
        if cached is not None:
            cached.cache_clear()


def bench_calc(repeat: int) -> dict[str, float]:
    out: dict[str, float] = {}
    wb = _workbook()

    def first_recalc() -> None:
        _clear_calc_caches()
        wb.recalculate(force=True)

    out[f"Ledger: first full recalc, {ROWS * 3 + 5:,} formulas"] = _best(first_recalc, repeat)
    out[f"Ledger: full recalc again (F9), {ROWS * 3 + 5:,} formulas"] = _best(
        lambda: wb.recalculate(force=True), repeat
    )
    expect = wb.sheets[0].cells[(ROWS - 1, 4)].value
    wb.recalculate(force=True)

    def edit_one() -> None:
        sh = wb.sheets[0]
        sh.cells[(ROWS // 2, 0)].value = 1.0
        wb.recalculate_cells(sh.name, [(ROWS // 2, 0)])

    out["Ledger: edit one input cell, recalc dependents"] = _best(edit_one, repeat)
    assert expect is not None

    chain = _workbook(chain=True)
    label = f"Ledger: full recalc with a {ROWS:,}-row running total"
    try:
        out[label] = _best(lambda: chain.recalculate(force=True), repeat)
    except RecursionError:
        out[label] = float("nan")  # the recalculation crashes
    return out


def bench_xlsx(repeat: int) -> dict[str, float]:
    import io

    from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
    from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx

    wb = _workbook()
    wb.recalculate(force=True)
    data = write_xlsx(wb, io.BytesIO())
    out = {
        "Ledger: save xlsx (100k cells)": _best(lambda: write_xlsx(wb, io.BytesIO()), repeat),
        "Ledger: open xlsx (100k cells)": _best(lambda: read_xlsx(data), repeat),
    }
    return out


def bench_whole_columns(repeat: int) -> dict[str, float]:
    from atboffice.modules.spreadsheet.models.sheet_model import CellData
    from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel

    wb = WorkbookModel()
    sh = wb.sheets[0]
    n = 1000
    for r in range(n):
        sh.cells[(r, 0)] = CellData(value=f"k{r % 50}")
        sh.cells[(r, 1)] = CellData(value=float(r))
    # A lookup table of 50 keys summarised with whole-column criteria functions.
    for k in range(50):
        sh.cells[(k, 3)] = CellData(value=f"k{k}")
        sh.cells[(k, 4)] = CellData(formula=f"=SUMIF(A:A,D{k + 1},B:B)")
        sh.cells[(k, 5)] = CellData(formula=f"=COUNTIF(A:A,D{k + 1})")
    label = "Ledger: recalc 100 SUMIF/COUNTIF over whole columns"
    return {label: _best(lambda: wb.recalculate(force=True), repeat)}


def _document(paras: int = 2000) -> Any:
    from atboffice.modules.writer.models.document import Document, Paragraph, TextItem, reindex
    from atboffice.modules.writer.models.properties import (
        ParagraphProperties,
        RunProperties,
        SpacingProperties,
    )

    doc = Document()
    doc.main.blocks = [
        Paragraph(
            runs=[
                TextItem(
                    text=f"Paragraph {i}: " + ("The quick brown fox jumps over the lazy dog. " * 6),
                    r_pr=RunProperties(sz=11.0),
                )
            ],
            p_pr=ParagraphProperties(sp=SpacingProperties(after=6.0)),
        )
        for i in range(paras)
    ]
    reindex(doc)
    return doc


def bench_quire(repeat: int) -> dict[str, float]:
    import io

    from atboffice.modules.writer.io.docx_reader import read_docx
    from atboffice.modules.writer.io.docx_writer import write_docx
    from atboffice.modules.writer.layout.pagination import paginate_document

    doc = _document()
    data = write_docx(doc, io.BytesIO())
    return {
        "Quire: save docx (2,000 paragraphs)": _best(lambda: write_docx(doc, io.BytesIO()), repeat),
        "Quire: open docx (2,000 paragraphs)": _best(lambda: read_docx(data), repeat),
        "Quire: paginate (2,000 paragraphs)": _best(
            lambda: paginate_document(read_docx(data)), repeat
        ),
    }


def bench_lectern(repeat: int) -> dict[str, float]:
    import copy
    import io
    from pathlib import Path

    from atboffice.modules.presentation.io.pptx_reader import read_pptx
    from atboffice.modules.presentation.io.pptx_writer import write_pptx

    src = Path(__file__).resolve().parents[2] / "tests/docs/powerpoint/pptx/poi__56812.pptx"
    pres = read_pptx(src)
    base = list(pres.slides)
    slides = []
    for i in range(200):
        sl = copy.deepcopy(base[i % len(base)])
        sl.id = f"bench{i}"
        slides.append(sl)
    pres.slides = slides
    data = write_pptx(pres, io.BytesIO())
    return {
        "Lectern: save pptx (200 slides)": _best(lambda: write_pptx(pres, io.BytesIO()), repeat),
        "Lectern: open pptx (200 slides)": _best(lambda: read_pptx(data), repeat),
    }


def bench_startup(repeat: int) -> dict[str, float]:
    import os
    import subprocess

    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    out: dict[str, float] = {}
    for label, code in (
        ("Startup: import the app", "import atboffice.__main__"),
        (
            "Startup: open an empty Ledger window",
            "from atboffice.core.app import create_application;"
            "app = create_application(['x']);"
            "from atboffice.ui.shell.ledger_window import LedgerWindow;"
            "w = LedgerWindow(); w.show(); app.processEvents()",
        ),
    ):
        out[label] = _best(
            lambda code=code: subprocess.run(
                [sys.executable, "-c", code], env=env, check=True, capture_output=True
            ),
            repeat,
        )
    return out


CASES: dict[str, Callable[[int], dict[str, float]]] = {
    "calc": bench_calc,
    "columns": bench_whole_columns,
    "xlsx": bench_xlsx,
    "quire": bench_quire,
    "lectern": bench_lectern,
    "startup": bench_startup,
}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cases", nargs="*", default=list(CASES))
    ap.add_argument("--repeat", type=int, default=3)
    args = ap.parse_args(argv)
    sys.setrecursionlimit(max(sys.getrecursionlimit(), 1000))
    for name in args.cases:
        for label, ms in CASES[name](args.repeat).items():
            print(f"{label:<55} {ms:10.1f} ms", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
