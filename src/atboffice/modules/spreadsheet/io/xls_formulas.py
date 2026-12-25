# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Formula text from the parsed expressions of ``.xls`` files (#1002).

Excel 97-2003 stores a formula as tokens in reverse Polish order, [MS-XLS] 2.5.198. Brackets
are tokens of their own, so putting the operators back between their operands gives the
formula as it was typed. What cannot be written in A1 text, such as a reference to another
workbook, raises :class:`FormulaTokenError`; the cell then keeps its value.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass

from atboffice.modules.spreadsheet.calc.references import MAXC, MAXR, col_name, quote_sheet
from atboffice.modules.spreadsheet.io.xls_records import XlsRecords

_ROWS, _COLS = 65536, 256

_BINARY = dict(zip(range(0x03, 0x12), "+ - * / ^ & < <= = >= > <> _ , :".split()))
_BINARY[0x0F] = " "
_ERRORS = {
    0x00: "#NULL!",
    0x07: "#DIV/0!",
    0x0F: "#VALUE!",
    0x17: "#REF!",
    0x1D: "#NAME?",
    0x24: "#NUM!",
    0x2A: "#N/A",
}
# Sizes of the tokens that only prepare the ones after them.
_SKIPPED = {0x26: 6, 0x27: 6, 0x28: 6, 0x29: 2}
_USER_FUNCTION = 255


class FormulaTokenError(ValueError):
    """The expression holds something that has no formula text."""


@dataclass(frozen=True)
class Base:
    """The cell relative references of a shared formula, name or rule count from.

    ``signed`` keeps an offset up or left of A1 as Excel 2007 and later write it: from the
    end of their larger sheet.
    """

    row: int = 0
    col: int = 0
    signed: bool = False


def _number(value: float) -> str:
    if value == int(value) and abs(value) < 1e15:
        return str(int(value))
    return f"{value:.15g}".upper()  # Excel shows 15 digits


def _text(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


class _Decoder:
    def __init__(self, book: XlsRecords, tokens: bytes, extra: bytes, base: Base) -> None:
        self.book = book
        self.data = tokens
        self.extra = extra
        self.base = base
        self.pos = 0
        self.stack: list[str] = []
        self._rows = 16384 if book.biff5 else _ROWS

    # -- operands -------------------------------------------------------------

    def _take(self, fmt: str) -> tuple:
        values = struct.unpack_from(fmt, self.data, self.pos)
        self.pos += struct.calcsize(fmt)
        return values

    def _pop(self, count: int) -> list[str]:
        if len(self.stack) < count:
            raise FormulaTokenError("operand missing")
        if not count:
            return []
        args = self.stack[-count:]
        del self.stack[-count:]
        return args

    def _cell(self, row: int, col: int, offsets: bool) -> tuple[int, int, bool, bool]:
        """Row, column and whether each is relative."""
        rel_row, rel_col = bool(col & 0x8000), bool(col & 0x4000)
        col &= 0xFF
        if offsets and rel_row:
            row = self._from_base(row, self.base.row, self._rows, MAXR)
        if offsets and rel_col:
            col = self._from_base(col, self.base.col, _COLS, MAXC)
        return row, col, rel_row, rel_col

    def _from_base(self, offset: int, base: int, limit: int, new_limit: int) -> int:
        if self.base.signed and offset >= limit // 2:
            return (base + offset - limit) % new_limit
        return (base + offset) % limit

    def _corners(self, count: int) -> list[tuple[int, int]]:
        """``count`` rows and their columns, the flags for relative ones with the column."""
        if not self.book.biff5:
            values = self._take(f"<{2 * count}H")
            return list(zip(values[:count], values[count:]))
        values = self._take(f"<{count}H{count}B")
        # Excel 5 has the flags with the row.
        return [(r & 0x3FFF, c | r & 0xC000) for r, c in zip(values[:count], values[count:])]

    def _ref(self, offsets: bool = False) -> str:
        row, col, rel_row, rel_col = self._cell(*self._corners(1)[0], offsets)
        return f"{'' if rel_col else '$'}{col_name(col)}{'' if rel_row else '$'}{row + 1}"

    def _area(self, offsets: bool = False) -> str:
        first, last = (self._cell(*corner, offsets) for corner in self._corners(2))
        all_rows = first[0] == 0 and last[0] == self._rows - 1
        all_cols = first[1] == 0 and last[1] == _COLS - 1
        if all_rows and all_cols:  # the whole sheet, which has more rows now
            return f"$1:${MAXR}"
        if all_rows:
            ends = [f"{'' if e[3] else '$'}{col_name(e[1])}" for e in (first, last)]
        elif all_cols:
            ends = [f"{'' if e[2] else '$'}{e[0] + 1}" for e in (first, last)]
        else:
            ends = [
                f"{'' if e[3] else '$'}{col_name(e[1])}{'' if e[2] else '$'}{e[0] + 1}"
                for e in (first, last)
            ]
        return ":".join(ends)

    def _sheet(self, index: int) -> str | None:
        """``Sheet1!`` for an EXTERNSHEET entry, None when the sheet was deleted."""
        if not 0 <= index < len(self.book.extern_sheets):
            raise FormulaTokenError("unknown sheet")
        source, first, last = self.book.extern_sheets[index]
        if source >= len(self.book.supbooks) or self.book.supbooks[source].kind != "internal":
            raise FormulaTokenError("reference to another workbook")
        return self._sheets(first, last)

    def _sheet5(self) -> str | None:
        """The sheets a BIFF5 reference names itself, as :meth:`_sheet`."""
        source, first, last = self._take("<h8xhh")
        if source >= 0:
            raise FormulaTokenError("reference to another workbook")
        return self._sheets(first, last)

    def _sheets(self, first: int, last: int) -> str | None:
        if first < 0 or last < 0:
            return None
        if max(first, last) >= len(self.book.sheet_index):
            raise FormulaTokenError("unknown sheet")
        ends = [self.book.sheet_index[i] for i in (first, last)]
        if ends[0] is None or ends[1] is None:
            raise FormulaTokenError("reference to a sheet without cells")
        names = [self.book.sheet_names[i] for i in ends if i is not None]
        if names[0] == names[1]:
            return quote_sheet(names[0]) + "!"
        quoted = [quote_sheet(n) for n in names]
        if quoted == names:
            return f"{names[0]}:{names[1]}!"
        both = f"{names[0]}:{names[1]}".replace("'", "''")
        return f"'{both}'!"

    def _name(self, index: int) -> str:
        if not 0 < index <= len(self.book.names):
            raise FormulaTokenError("unknown name")
        record = self.book.names[index - 1]
        if not record.name:
            raise FormulaTokenError("damaged name")
        return f"_xlnm.{record.name}" if record.builtin else record.name

    def _outer_name(self, sheet: int, index: int) -> str:
        if not 0 <= sheet < len(self.book.extern_sheets):
            raise FormulaTokenError("unknown name")
        source = self.book.supbooks[self.book.extern_sheets[sheet][0]]
        if source.kind == "internal":
            name = self._name(index)
            first = self.book.extern_sheets[sheet][1]
            return name if first < 0 else f"{self._sheet(sheet) or ''}{name}"
        if source.kind == "addin" and 0 < index <= len(source.names):
            return source.names[index - 1]
        raise FormulaTokenError("name of another workbook")

    def _array(self) -> str:
        """An array constant; its values follow the expression."""
        try:
            cols, rows = struct.unpack_from("<BH", self.extra)
            pos = 3
            values = []
            for _ in range((cols + 1) * (rows + 1)):
                kind = self.extra[pos]
                if kind == 1:
                    values.append(_number(struct.unpack_from("<d", self.extra, pos + 1)[0]))
                elif kind == 2:
                    (count,) = struct.unpack_from("<H", self.extra, pos + 1)
                    text, end = self.book.string(self.extra, pos + 3, count)
                    values.append(_text(text))
                    pos = end
                    continue
                elif kind == 4:
                    values.append("TRUE" if self.extra[pos + 1] else "FALSE")
                elif kind == 16:
                    values.append(_ERRORS.get(self.extra[pos + 1], "#N/A"))
                else:
                    values.append('""')
                pos += 9
        except (struct.error, IndexError) as err:
            raise FormulaTokenError("array constant cut short") from err
        self.extra = self.extra[pos:]
        width = cols + 1
        lines = [",".join(values[i : i + width]) for i in range(0, len(values), width)]
        return "{" + ";".join(lines) + "}"

    # -- functions ------------------------------------------------------------

    def _function(self, index: int, count: int | None) -> str:
        from xlrd.formula import func_defs

        if index == _USER_FUNCTION and count:
            name, *args = self._pop(count)
            return f"{name}({','.join(args)})"
        known = func_defs.get(index)
        if known is None:
            raise FormulaTokenError(f"unknown function {index}")
        args = self._pop(known[1] if count is None else count)
        return f"{known[0]}({','.join(args)})"

    def _attribute(self) -> None:
        kind, size = self._take("<BH")
        if kind & 0x04:  # jump table of CHOOSE
            self.pos += 2 * (size + 1)
        elif kind & 0x10:
            self.stack.append(f"SUM({self._pop(1)[0]})")

    # -- the expression -------------------------------------------------------

    def _operand(self, token: int) -> str:
        if token == 0x16:
            return ""
        if token == 0x17:
            (count,) = self._take("<B")
            text, self.pos = self.book.string(self.data, self.pos, count)
            return _text(text)
        if token == 0x1C:
            return _ERRORS.get(self._take("<B")[0], "#N/A")
        if token == 0x1D:
            return "TRUE" if self._take("<B")[0] else "FALSE"
        if token == 0x1E:
            return str(self._take("<H")[0])
        if token == 0x1F:
            return _number(self._take("<d")[0])
        if token == 0x20:
            self.pos += 7
            return self._array()
        if token == 0x21:
            return self._function(self._take("<H")[0], None)
        if token == 0x22:
            count, index = self._take("<BH")
            return self._function(index & 0x7FFF, count & 0x7F)
        if token == 0x23:
            return self._name(self._take("<H12x" if self.book.biff5 else "<HH")[0])
        if token in (0x24, 0x2C):
            return self._ref(token == 0x2C)
        if token in (0x25, 0x2D):
            return self._area(token == 0x2D)
        if token in (0x2A, 0x2B):
            self._corners(1 if token == 0x2A else 2)
            return "#REF!"
        if token == 0x39 and self.book.biff5:
            source, index = self._take("<h8xH12x")
            if source >= 0:
                raise FormulaTokenError("name of another workbook")
            return self._name(index)
        if token == 0x39:
            sheet, index, _ = self._take("<HHH")
            return self._outer_name(sheet, index)
        if token in (0x3A, 0x3B):
            sheet = self._sheet5() if self.book.biff5 else self._sheet(self._take("<H")[0])
            # In a name, relative parts count from the cell that uses it.
            ref = (self._ref if token == 0x3A else self._area)(self.base.signed)
            return "#REF!" if sheet is None else sheet + ref
        if token in (0x3C, 0x3D):
            self._take("<14x" if self.book.biff5 else "<2x")
            self._corners(1 if token == 0x3C else 2)
            return "#REF!"
        raise FormulaTokenError(f"unknown token {token:#x}")

    def decode(self) -> str:
        while self.pos < len(self.data):
            token = self.data[self.pos]
            self.pos += 1
            if token >= 0x40:  # the class of an operand does not show in the text
                token = token & 0x1F | 0x20
            if token in _BINARY:
                left, right = self._pop(2)
                self.stack.append(f"{left}{_BINARY[token]}{right}")
            elif token in (0x12, 0x13):
                self.stack.append("+-"[token - 0x12] + self._pop(1)[0])
            elif token == 0x14:
                self.stack.append(self._pop(1)[0] + "%")
            elif token == 0x15:
                self.stack.append(f"({self._pop(1)[0]})")
            elif token == 0x19:
                self._attribute()
            elif token in _SKIPPED:
                self.pos += _SKIPPED[token]
            else:
                self.stack.append(self._operand(token))
        if len(self.stack) != 1:
            raise FormulaTokenError("unbalanced expression")
        return self.stack[0]


def decode_formula(
    book: XlsRecords, tokens: bytes, extra: bytes = b"", base: Base | None = None
) -> str:
    """The formula of ``tokens``, without the leading ``=``.

    ``extra`` is what follows the expression in its record: the values of array constants.

    Raises:
        FormulaTokenError: The expression has no A1 text.
    """
    if not tokens:
        raise FormulaTokenError("empty expression")
    try:
        return _Decoder(book, tokens, extra, base or Base()).decode()
    except (struct.error, IndexError) as err:
        raise FormulaTokenError("expression cut short") from err
    except (ValueError, OverflowError) as err:  # such as a number that is infinite
        if isinstance(err, FormulaTokenError):
            raise
        raise FormulaTokenError("damaged expression") from err
