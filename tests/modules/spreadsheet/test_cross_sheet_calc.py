# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Tests for cross-sheet formula evaluation, SheetReference AST, and DAG cycle detection."""

import pytest

from atboffice.modules.spreadsheet.calc.context import EvalContext
from atboffice.modules.spreadsheet.calc.dag import CellAddress, DependencyGraph
from atboffice.modules.spreadsheet.calc.errors import CYCLE, REF
from atboffice.modules.spreadsheet.calc.evaluator import evaluate
from atboffice.modules.spreadsheet.calc.parser import parse_sheet_reference
from atboffice.modules.spreadsheet.calc.tokens import AreaRefNode, CellRefNode, SheetReference
from atboffice.modules.spreadsheet.models.sheet_model import CellData
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel


class TestSheetReferenceAST:
    """Tests for SheetReference AST node parsing and properties."""

    def test_parse_sheet_reference_simple(self):
        ref = parse_sheet_reference("Sheet2!A1")
        assert ref is not None
        assert isinstance(ref, SheetReference)
        assert ref.sheet_name == "Sheet2"
        assert ref.cell_range == "A1"
        assert ref.r == 0
        assert ref.c == 0
        assert ref.is_range is False

    def test_parse_sheet_reference_quoted_spaces(self):
        ref = parse_sheet_reference("'Q1 Summary'!B5")
        assert ref is not None
        assert ref.sheet_name == "Q1 Summary"
        assert ref.cell_range == "B5"
        assert ref.r == 4
        assert ref.c == 1
        assert ref.is_range is False

    def test_parse_sheet_reference_escaped_quote(self):
        ref = parse_sheet_reference("'O''Reilly'!C3:D10")
        assert ref is not None
        assert ref.sheet_name == "O'Reilly"
        assert ref.cell_range == "C3:D10"
        assert ref.is_range is True
        assert ref.r1 == 2
        assert ref.c1 == 2
        assert ref.r2 == 9
        assert ref.c2 == 3

    def test_parse_sheet_reference_invalid(self):
        assert parse_sheet_reference("A1") is None
        assert parse_sheet_reference("NoExclamationMark") is None
        assert parse_sheet_reference("!A1") is None
        assert parse_sheet_reference("Sheet1!") is None

    def test_cell_node_sheet_reference_property(self):
        node = CellRefNode(r=2, c=3, sheet="Data")
        sheet_ref = node.sheet_reference
        assert sheet_ref is not None
        assert sheet_ref.sheet_name == "Data"
        assert sheet_ref.cell_range == "D3"
        assert sheet_ref.r == 2
        assert sheet_ref.c == 3

        area_node = AreaRefNode(r1=0, c1=0, r2=4, c2=1, sheet="Summary")
        area_ref = area_node.sheet_reference
        assert area_ref is not None
        assert area_ref.sheet_name == "Summary"
        assert area_ref.cell_range == "A1:B5"
        assert area_ref.is_range is True


class TestCrossSheetEvaluation:
    """Tests for cross-sheet formula evaluation with WorkbookModel."""

    @pytest.fixture
    def workbook(self) -> WorkbookModel:
        wb = WorkbookModel()
        s2 = wb.add_sheet("Sheet2")
        s3 = wb.add_sheet("Q1 Summary")
        s4 = wb.add_sheet("O'Reilly")

        # Set values
        s2.set_cell_value(0, 0, 42)  # Sheet2!A1 = 42
        s2.set_cell_value(1, 0, 8)  # Sheet2!A2 = 8
        s2.set_cell_value(2, 0, 10)  # Sheet2!A3 = 10

        s3.set_cell_value(4, 1, 25)  # 'Q1 Summary'!B5 = 25
        s4.set_cell_value(2, 2, 99)  # 'O''Reilly'!C3 = 99

        return wb

    def test_cross_sheet_cell_addition(self, workbook: WorkbookModel):
        res = evaluate("=Sheet2!A1 + 10", workbook=workbook)
        assert res == 52.0

    def test_cross_sheet_quoted_name_multiplication(self, workbook: WorkbookModel):
        res = evaluate("='Q1 Summary'!B5 * 2", workbook=workbook)
        assert res == 50.0

    def test_cross_sheet_escaped_quote_formula(self, workbook: WorkbookModel):
        res = evaluate("='O''Reilly'!C3 + 1", workbook=workbook)
        assert res == 100.0

    def test_cross_sheet_range_aggregation(self, workbook: WorkbookModel):
        res_sum = evaluate("=SUM(Sheet2!A1:A3)", workbook=workbook)
        assert res_sum == 60.0

        res_avg = evaluate("=AVERAGE(Sheet2!A1:A3)", workbook=workbook)
        assert res_avg == 20.0

    def test_nonexistent_sheet_returns_ref_error(self, workbook: WorkbookModel):
        res_cell = evaluate("=NoSuchSheet!A1 + 5", workbook=workbook)
        assert res_cell == REF
        assert str(res_cell) == "#REF!"

        res_range = evaluate("=SUM('Missing Sheet'!A1:B10)", workbook=workbook)
        assert res_range == REF


class TestCycleDetectionAndRecalculation:
    """Tests for circular reference detection, stack overflow prevention, and DAG recalc."""

    def test_direct_two_sheet_cycle_prevention(self):
        # Sheet1!A1 = Sheet2!A1, Sheet2!A1 = Sheet1!A1
        ctx = EvalContext()
        ctx.workbook_data["Sheet1"] = {(0, 0): "=Sheet2!A1"}
        ctx.workbook_data["Sheet2"] = {(0, 0): "=Sheet1!A1"}

        # Must not raise RecursionError and must return CYCLE error
        res1 = evaluate("=Sheet1!A1", ctx)
        assert res1 == CYCLE
        assert str(res1) == "#CYCLE!"

        res2 = evaluate("=Sheet2!A1", ctx)
        assert res2 == CYCLE
        assert str(res2) == "#CYCLE!"

    def test_self_cycle_detection(self):
        ctx = EvalContext()
        ctx.current_sheet = "Sheet1"
        ctx.visiting.add(("sheet1", 0, 0))
        res = evaluate("=A1 + 1", ctx)
        assert res == CYCLE

    def test_multi_hop_cycle_detection(self):
        # Sheet1!A1 -> Sheet2!B2 -> Sheet3!C3 -> Sheet1!A1
        ctx = EvalContext()
        ctx.workbook_data["Sheet1"] = {(0, 0): "=Sheet2!B2"}
        ctx.workbook_data["Sheet2"] = {(1, 1): "=Sheet3!C3"}
        ctx.workbook_data["Sheet3"] = {(2, 2): "=Sheet1!A1"}

        res = evaluate("=Sheet1!A1", ctx)
        assert res == CYCLE

    def test_dag_cycle_report(self):
        graph = DependencyGraph()
        graph.set_cell_formula("Sheet1", 0, 0, "=Sheet2!A1")
        graph.set_cell_formula("Sheet2", 0, 0, "=Sheet1!A1")

        report = graph.detect_cycles()
        assert report.has_cycle is True
        assert CellAddress("Sheet1", 0, 0) in report.circular_cells
        assert CellAddress("Sheet2", 0, 0) in report.circular_cells

    def test_workbook_recalculate_multi_sheet_cascade(self):
        # Sheet1!A1 = 10
        # Sheet2!A1 = =Sheet1!A1 * 2  (20)
        # Sheet3!A1 = =Sheet2!A1 + 5  (25)
        wb = WorkbookModel()
        s1 = wb.active_sheet
        s2 = wb.add_sheet("Sheet2")
        s3 = wb.add_sheet("Sheet3")

        s1.set_cell_value(0, 0, 10)
        s2.set_cell(0, 0, CellData(formula="=Sheet1!A1 * 2"))
        s3.set_cell(0, 0, CellData(formula="=Sheet2!A1 + 5"))

        report = wb.recalculate()
        assert report.has_cycle is False

        assert s2.get_cell_value(0, 0) == 20.0
        assert s3.get_cell_value(0, 0) == 25.0

    def test_workbook_recalculate_with_cycles_sets_cycle_error(self):
        # Sheet1!A1 = =Sheet2!A1
        # Sheet2!A1 = =Sheet1!A1
        # Sheet3!A1 = 100
        wb = WorkbookModel()
        s1 = wb.active_sheet
        s2 = wb.add_sheet("Sheet2")
        s3 = wb.add_sheet("Sheet3")

        s1.set_cell(0, 0, CellData(formula="=Sheet2!A1"))
        s2.set_cell(0, 0, CellData(formula="=Sheet1!A1"))
        s3.set_cell(0, 0, CellData(formula="=50 * 2"))

        report = wb.recalculate()
        assert report.has_cycle is True

        # Excel shows 0 in a circular reference and the window warns (issue 604).
        assert s1.get_cell_value(0, 0) == 0
        assert s2.get_cell_value(0, 0) == 0
        assert s3.get_cell_value(0, 0) == 100.0

    def test_incremental_recalculate_cell(self):
        wb = WorkbookModel()
        s1 = wb.active_sheet
        s2 = wb.add_sheet("Sheet2")

        s1.set_cell_value(0, 0, 5)
        s2.set_cell(0, 0, CellData(formula="=Sheet1!A1 * 10"))

        graph = DependencyGraph()
        graph.recalculate(wb)
        assert s2.get_cell_value(0, 0) == 50.0

        # Now change Sheet1!A1 to 7 and recalculate cell
        s1.set_cell_value(0, 0, 7)
        plan = graph.recalculate_cell("Sheet1", 0, 0, wb)
        assert CellAddress("Sheet2", 0, 0) in plan.eval_order
        assert s2.get_cell_value(0, 0) == 70.0


# ---------------------------------------------------------------------------
# Unquoted non-ASCII sheet names, IF({1,0}, …) lookups (issue #748)
# ---------------------------------------------------------------------------
def _social_security_book() -> WorkbookModel:
    from atboffice.modules.spreadsheet.models.sheet_model import SheetDataModel

    calc = SheetDataModel("社保计算")
    data = SheetDataModel("数据更新")
    for r, (city, key) in enumerate(
        [("深圳", "广东深圳"), ("广州", "广东广州"), ("杭州", "浙江杭州")]
    ):
        data.set_cell_value(r, 0, city)
        data.set_cell_value(r, 1, key)
        data.set_cell_value(r, 2, key)
        data.set_cell_value(r, 3, 0.08 + r / 100)
    # A tax table whose first column has a text header over ascending thresholds.
    for r, (step, rate) in enumerate([("所得额阶梯", "税率"), (0, 0.03), (1500, 0.1), (4500, 0.2)]):
        data.set_cell_value(r, 20, step)
        data.set_cell_value(r, 21, rate)
    calc.set_cell_value(5, 3, "广东")
    calc.set_cell_value(5, 5, "深圳")
    calc.set_cell_value(5, 6, "广东深圳")
    return WorkbookModel(sheets=[calc, data])


@pytest.mark.parametrize(
    ("formula", "expected"),
    [
        ("VLOOKUP(D6&F6,数据更新!C:D,2,0)", 0.08),
        ('IF(VLOOKUP(G6,IF({1,0},数据更新!B:B,数据更新!A:A),2,0)="深圳","ok","错误省市！")', "ok"),
        ("VLOOKUP(5025,数据更新!$U$1:$V$4,2,1)", 0.2),
        ('HLOOKUP(2,{"head",1,3;"x",10,30},2,TRUE)', 10),
        ('IF({TRUE},"y","n")', "y"),
        ("SUM(IF({1,0,1},1,2))", 4),
    ],
)
def test_unquoted_cjk_sheet_names_and_array_if(formula: str, expected: object) -> None:
    wb = _social_security_book()
    calc = wb.sheets[0]
    calc.set_cell(10, 0, CellData(formula=formula))
    DependencyGraph().recalculate(wb)
    value = calc.get_cell(10, 0).value
    if isinstance(expected, str):
        assert value == expected
    else:
        assert value == pytest.approx(expected)


def test_array_if_cuts_whole_columns_to_the_used_rows() -> None:
    wb = _social_security_book()
    calc = wb.sheets[0]
    calc.set_cell(10, 0, CellData(formula="ROWS(IF({1,0},数据更新!B:B,数据更新!A:A))"))
    calc.set_cell(11, 0, CellData(formula="COLUMNS(IF({1,0},数据更新!B:B,数据更新!A:A))"))
    DependencyGraph().recalculate(wb)
    assert calc.get_cell(10, 0).value == 3  # columns A and B hold three rows
    assert calc.get_cell(11, 0).value == 2
