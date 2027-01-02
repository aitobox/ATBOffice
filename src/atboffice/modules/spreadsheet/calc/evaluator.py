# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""AST expression evaluator and formula execution engine."""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Any

from atboffice.modules.spreadsheet.calc.coercion import (
    compare_excel_values,
    round_15,
    to_bool,
    to_num,
    to_str,
)
from atboffice.modules.spreadsheet.calc.context import Arr, EvalContext, Ref
from atboffice.modules.spreadsheet.calc.errors import (
    CALC,
    CYCLE,
    DIV0,
    NA,
    NAME,
    NULL,
    NUM,
    REF,
    VALUE,
    ExcelError,
    is_error,
    to_error,
)
from atboffice.modules.spreadsheet.calc.functions import call_function
from atboffice.modules.spreadsheet.calc.name_offsets import has_offsets, name_ast
from atboffice.modules.spreadsheet.calc.parser import parse_cached
from atboffice.modules.spreadsheet.calc.tokens import (
    AreaRefNode,
    ArrayNode,
    ASTNode,
    BinaryOpNode,
    CellRefNode,
    FunctionCallNode,
    InvokeNode,
    LiteralNode,
    NameNode,
    ParenNode,
    PercentNode,
    SheetReference,
    StructuredRefNode,
    UnaryOpNode,
)


def _used_array(ref: Ref) -> Arr:
    """The values of ``ref`` as an array, a whole-column or whole-row reference cut
    to the cells the sheet holds (the rest are empty) so it stays small."""
    if ref.rows * ref.cols <= 65536:
        return ref.to_array()
    offsets = ref.present_offsets()
    if offsets is None:
        return ref.to_array()
    rows, cols = ref.rows, ref.cols
    if rows >= cols:  # whole columns: stop after the last row in use
        rows = max((dr for dr, _dc in offsets), default=0) + 1
    else:  # whole rows: stop after the last column in use
        cols = max((dc for _dr, dc in offsets), default=0) + 1
    cut = Ref(ref.sheet, ref.r1, ref.c1, ref.r1 + rows - 1, ref.c1 + cols - 1, ref.getter)
    return cut.to_array()


def _array_if(node: FunctionCallNode, cond: Arr, ctx: EvalContext) -> Any:
    """IF with an array condition, e.g. ``IF({1,0},B:B,A:A)``: element by element, the
    condition, value_if_true and value_if_false broadcast to one array (Excel)."""
    parts: list[Any] = [cond]
    for i, default in ((1, True), (2, False)):
        val = evaluate_ast(node.args[i], ctx) if len(node.args) > i else default
        if isinstance(val, Ref):
            val = val.cell_value(val.r1, val.c1) if val.single else _used_array(val)
        parts.append(val)
    shapes = [(p.rows, p.cols) if isinstance(p, Arr) else (1, 1) for p in parts]
    rows = max(r for r, _c in shapes)
    cols = max(c for _r, c in shapes)

    def at(part: Any, r: int, c: int) -> Any:
        if not isinstance(part, Arr):
            return part
        rr = 0 if part.rows == 1 else r
        cc = 0 if part.cols == 1 else c
        return part.get(rr, cc)  # past a cut whole-column reference: an empty cell

    out: list[list[Any]] = []
    for r in range(rows):
        row: list[Any] = []
        for c in range(cols):
            test = at(parts[0], r, c)
            b = test if is_error(test) else to_bool(test)
            if is_error(b):
                row.append(b)
            else:
                row.append(at(parts[1] if b else parts[2], r, c))
        out.append(row)
    return Arr(out)


def _operand_number(val: Any, ctx: EvalContext | None) -> Any:
    """An arithmetic operand as a number: an empty cell is 0, but empty text is #VALUE!."""
    if isinstance(val, str) and val == "":
        return VALUE
    return to_num(val, ctx)


def _eval_sign(op: str, val: Any, ctx: EvalContext | None) -> Any:
    """Unary minus or plus on one value; plus leaves the value alone (Excel)."""
    if is_error(val):
        return val
    if op == "+":
        return 0 if val is None else val
    n = _operand_number(val, ctx)
    return n if is_error(n) else -n


def _map_operand(fn: Callable[[Any], Any], val: Any) -> Any:
    """Apply a one-operand operator to a value, or to each element of an array or range."""
    if is_error(val):
        return val
    if isinstance(val, Ref):
        val = val.cell_value(val.r1, val.c1) if val.single else _used_array(val)
    if isinstance(val, Arr):
        return Arr([[fn(v) for v in row] for row in val.data])
    return fn(val)


def _intersection(left: Ref, right: Ref) -> Ref | ExcelError:
    """The cells two ranges share, ``B:B 3:3``; #NULL! when there are none."""
    r1, c1 = max(left.r1, right.r1), max(left.c1, right.c1)
    r2, c2 = min(left.r2, right.r2), min(left.c2, right.c2)
    if left.sheet.lower() != right.sheet.lower() or r1 > r2 or c1 > c2:
        return NULL
    return Ref(left.sheet, r1, c1, r2, c2, left.getter)


def _eval_binary_scalar(op: str, left_val: Any, right_val: Any, ctx: EvalContext | None) -> Any:
    # String concatenation
    if op == "&":
        return to_str(left_val) + to_str(right_val)

    # Comparison operators
    if op in ("=", "<>", "<", ">", "<=", ">="):
        cmp = compare_excel_values(left_val, right_val)
        if op == "=":
            return cmp == 0
        if op == "<>":
            return cmp != 0
        if op == "<":
            return cmp < 0
        if op == ">":
            return cmp > 0
        if op == "<=":
            return cmp <= 0
        if op == ">=":
            return cmp >= 0

    # Arithmetic operators
    nl = _operand_number(left_val, ctx)
    if is_error(nl):
        return nl
    nr = _operand_number(right_val, ctx)
    if is_error(nr):
        return nr

    if op == "+":
        return round_15(nl + nr)  # type: ignore
    if op == "-":
        return round_15(nl - nr)  # type: ignore
    if op == "*":
        return round_15(nl * nr)  # type: ignore
    if op == "/":
        if nr == 0:
            return DIV0
        return round_15(nl / nr)  # type: ignore
    if op == "^":
        try:
            res = math.pow(nl, nr)  # type: ignore
            if math.isnan(res) or math.isinf(res):
                return NUM
            return round_15(res)
        except (ValueError, OverflowError):
            return NUM

    return VALUE


def _eval_defined_name(node: NameNode, ctx: EvalContext) -> Any:
    """Value of a workbook defined name (sheet scope first), or #NAME?."""
    wb = ctx.workbook
    if wb is None or not getattr(wb, "extra", None):
        return NAME
    from atboffice.modules.spreadsheet.models import defined_names

    dn = defined_names.lookup(wb, node.name, node.sheet or ctx.current_sheet)
    if dn is None or not dn.ref.strip():
        return NAME
    guard: tuple[Any, ...] = ("\0name", dn.name.lower(), dn.local_sheet_id or -1)
    try:
        if has_offsets(dn.ref):
            # Another cell may use the same name on the way: it means other cells there.
            guard += (ctx.current_sheet, ctx.current_row, ctx.current_col)
        ast = name_ast(dn.ref, ctx.current_row, ctx.current_col)
    except Exception:
        return NAME
    if guard in ctx.visiting:
        return CYCLE
    ctx.visiting.add(guard)  # type: ignore[arg-type]
    try:
        return evaluate_ast(ast, ctx)
    finally:
        ctx.visiting.discard(guard)  # type: ignore[arg-type]


def evaluate_ast(node: ASTNode, ctx: EvalContext | None = None) -> Any:
    """Recursively evaluate a formula AST against an evaluation context."""
    if ctx is None:
        ctx = EvalContext()

    if isinstance(node, LiteralNode):
        if node.t == "err" and isinstance(node.v, str):
            err = to_error(node.v)
            return err if err is not None else ExcelError(node.v)
        return node.v

    if isinstance(node, ParenNode):
        target = node.operand if node.operand is not None else getattr(node, "a", None)
        return evaluate_ast(target, ctx) if target is not None else None

    if isinstance(node, NameNode):
        name_key = node.name.upper()
        if ctx.vars and name_key in ctx.vars:
            return ctx.vars[name_key]
        return _eval_defined_name(node, ctx)

    if isinstance(node, InvokeNode):
        fn_val = evaluate_ast(node.fn, ctx)
        if callable(fn_val):
            eval_args = [evaluate_ast(a, ctx) for a in node.args]
            return fn_val(*eval_args, ctx=ctx)
        if is_error(fn_val):
            return fn_val
        return CALC

    if isinstance(node, SheetReference):
        sheet = node.sheet_name or ctx.current_sheet
        if ctx.workbook is not None and hasattr(ctx.workbook, "get_sheet_by_name"):
            if ctx.workbook.get_sheet_by_name(sheet) is None:
                return REF

        if node.is_range:
            return ctx.create_ref(sheet, node.r1, node.c1, node.r2, node.c2)

        key = (sheet.lower(), node.r, node.c)
        if key in ctx.visiting:
            return CYCLE

        val = ctx.get_cell_value(sheet, node.r, node.c)
        if isinstance(val, str) and val.startswith("="):
            ctx.visiting.add(key)
            try:
                nested_ast = parse_cached(val[1:])
                return evaluate_ast(nested_ast, ctx)
            finally:
                ctx.visiting.discard(key)
        return val

    if isinstance(node, CellRefNode):
        sheet = node.sheet or ctx.current_sheet
        if ctx.workbook is not None and hasattr(ctx.workbook, "get_sheet_by_name"):
            if ctx.workbook.get_sheet_by_name(sheet) is None:
                return REF

        key = (sheet.lower(), node.r, node.c)
        if key in ctx.visiting:
            return CYCLE

        val = ctx.get_cell_value(sheet, node.r, node.c)
        if isinstance(val, str) and val.startswith("="):
            ctx.visiting.add(key)
            try:
                nested_ast = parse_cached(val[1:])
                return evaluate_ast(nested_ast, ctx)
            finally:
                ctx.visiting.discard(key)
        return val

    if isinstance(node, AreaRefNode):
        sheet = node.sheet or ctx.current_sheet
        if ctx.workbook is not None and hasattr(ctx.workbook, "get_sheet_by_name"):
            if ctx.workbook.get_sheet_by_name(sheet) is None:
                return REF
        return ctx.create_ref(sheet, node.r1, node.c1, node.r2, node.c2)

    if isinstance(node, ArrayNode):
        matrix: list[list[Any]] = []
        for row in node.rows:
            matrix.append([evaluate_ast(item, ctx) for item in row])
        return Arr(matrix)

    if isinstance(node, StructuredRefNode):
        from atboffice.modules.spreadsheet.calc.structured_refs import resolve

        return resolve(node, ctx)

    if isinstance(node, UnaryOpNode):
        if node.operand is None:
            return 0
        val = evaluate_ast(node.operand, ctx)
        if node.op == "@":
            from atboffice.modules.spreadsheet.calc.structured_refs import (
                implicit_intersection,
            )

            return implicit_intersection(val, ctx)
        if is_error(val):
            return val
        return _map_operand(lambda v: _eval_sign(node.op, v, ctx), val)

    if isinstance(node, PercentNode):
        if node.a is None:
            return 0
        return _map_operand(
            lambda v: _eval_binary_scalar("/", v, 100, ctx), evaluate_ast(node.a, ctx)
        )

    if isinstance(node, BinaryOpNode):
        op = node.op
        left_val = evaluate_ast(node.left, ctx)
        if is_error(left_val):
            return left_val
        right_val = evaluate_ast(node.right, ctx)
        if is_error(right_val):
            return right_val
        if op == " " and isinstance(left_val, Ref) and isinstance(right_val, Ref):
            return _intersection(left_val, right_val)

        # Unbox single cell Ref if needed, or convert to Arr
        if isinstance(left_val, Ref):
            left_val = (
                left_val.cell_value(left_val.r1, left_val.c1)
                if left_val.single
                else left_val.to_array()
            )
        if isinstance(right_val, Ref):
            right_val = (
                right_val.cell_value(right_val.r1, right_val.c1)
                if right_val.single
                else right_val.to_array()
            )

        if isinstance(left_val, Arr) or isinstance(right_val, Arr):
            l_rows = left_val.rows if isinstance(left_val, Arr) else 1
            r_rows = right_val.rows if isinstance(right_val, Arr) else 1
            l_cols = left_val.cols if isinstance(left_val, Arr) else 1
            r_cols = right_val.cols if isinstance(right_val, Arr) else 1
            r_max = max(l_rows, r_rows)
            c_max = max(l_cols, r_cols)
            out_matrix: list[list[Any]] = []
            for r in range(r_max):
                row_items: list[Any] = []
                for c in range(c_max):
                    if isinstance(left_val, Arr):
                        lv = left_val.get(r if l_rows > 1 else 0, c if l_cols > 1 else 0)
                    else:
                        lv = left_val
                    if isinstance(right_val, Arr):
                        rv = right_val.get(r if r_rows > 1 else 0, c if r_cols > 1 else 0)
                    else:
                        rv = right_val
                    row_items.append(_eval_binary_scalar(op, lv, rv, ctx))
                out_matrix.append(row_items)
            return Arr(out_matrix)

        return _eval_binary_scalar(op, left_val, right_val, ctx)

    if isinstance(node, FunctionCallNode):
        fn_name = node.name.upper()

        # Special short-circuiting / lazy evaluation for control flow functions
        if fn_name == "IF":
            if not node.args:
                return VALUE
            cond_val = evaluate_ast(node.args[0], ctx)
            if is_error(cond_val):
                return cond_val
            if isinstance(cond_val, Ref) and not cond_val.single:
                cond_val = _used_array(cond_val)
            if isinstance(cond_val, Arr):
                if cond_val.rows * cond_val.cols > 1:
                    return _array_if(node, cond_val, ctx)
                cond_val = cond_val.get(0, 0)
                if is_error(cond_val):
                    return cond_val
            b = to_bool(cond_val)
            if is_error(b):
                return b
            if b:
                return evaluate_ast(node.args[1], ctx) if len(node.args) > 1 else True
            else:
                return evaluate_ast(node.args[2], ctx) if len(node.args) > 2 else False

        if fn_name == "IFERROR":
            if len(node.args) != 2:
                return VALUE
            val = evaluate_ast(node.args[0], ctx)
            if is_error(val):
                return evaluate_ast(node.args[1], ctx)
            return val

        if fn_name == "IFNA":
            if len(node.args) != 2:
                return VALUE
            val = evaluate_ast(node.args[0], ctx)
            if val == NA or (isinstance(val, str) and val.upper() == "#N/A"):
                return evaluate_ast(node.args[1], ctx)
            return val

        if fn_name == "CHOOSE":
            if len(node.args) < 2:
                return VALUE
            idx_val = evaluate_ast(node.args[0], ctx)
            if is_error(idx_val):
                return idx_val
            n = to_num(idx_val, ctx)
            if is_error(n):
                return n
            k = math.trunc(n)  # type: ignore
            if k < 1 or k >= len(node.args):
                return VALUE
            return evaluate_ast(node.args[k], ctx)

        if fn_name == "LET":
            if len(node.args) < 3 or len(node.args) % 2 == 0:
                return VALUE
            cur_ctx = ctx
            for i in range(0, len(node.args) - 1, 2):
                arg_name = node.args[i]
                if isinstance(arg_name, NameNode):
                    var_name = arg_name.name.upper()
                elif isinstance(arg_name, LiteralNode) and isinstance(arg_name.v, str):
                    var_name = arg_name.v.upper()
                else:
                    return VALUE
                val = evaluate_ast(node.args[i + 1], cur_ctx)
                if is_error(val):
                    return val
                cur_ctx = cur_ctx.with_vars({var_name: val})
            return evaluate_ast(node.args[-1], cur_ctx)

        if fn_name == "LAMBDA":
            if not node.args:
                return VALUE
            param_names: list[str] = []
            for arg_n in node.args[:-1]:
                if isinstance(arg_n, NameNode):
                    param_names.append(arg_n.name.upper())
                elif isinstance(arg_n, LiteralNode) and isinstance(arg_n.v, str):
                    param_names.append(arg_n.v.upper())
                else:
                    return VALUE
            body_ast = node.args[-1]
            closure_vars = dict(ctx.vars)

            class LambdaCallable:
                def __init__(self, p_names: list[str], b_ast: ASTNode, c_vars: dict[str, Any]):
                    self.param_names = p_names
                    self.body_ast = b_ast
                    self.closure_vars = c_vars
                    self.lambda_fn = True

                def __call__(self, *call_args: Any, ctx: EvalContext | None = None) -> Any:
                    if len(call_args) != len(self.param_names):
                        return VALUE
                    active_ctx = ctx if ctx is not None else EvalContext()
                    merged = dict(self.closure_vars)
                    for p, a in zip(self.param_names, call_args):
                        merged[p] = a
                    call_ctx = active_ctx.with_vars(merged)
                    return evaluate_ast(self.body_ast, call_ctx)

            return LambdaCallable(param_names, body_ast, closure_vars)

        # Standard eager evaluation for all other functions
        evaluated_args: list[Any] = []
        for arg_node in node.args:
            evaluated_args.append(evaluate_ast(arg_node, ctx))
        return call_function(fn_name, evaluated_args, ctx)

    return VALUE


def evaluate(formula: str, ctx: EvalContext | None = None, workbook: Any | None = None) -> Any:
    """Parse and evaluate an Excel formula expression (with or without leading '=')."""
    if ctx is None:
        ctx = EvalContext(workbook=workbook)
    elif workbook is not None and ctx.workbook is None:
        ctx.workbook = workbook

    clean_formula = formula.strip()
    if clean_formula.startswith("="):
        clean_formula = clean_formula[1:].strip()
    ast = parse_cached(clean_formula)
    return evaluate_ast(ast, ctx)
