# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Excel 97-2003 (.xls) binary workbook reader for ATBOffice Ledger.

Leverages Python's mature, pure-Python xlrd ecosystem to read multi-worksheet
binary BIFF8/BIFF7/BIFF5 workbooks with cells, data types, geometries,
merged ranges, and styling into WorkbookModel and SheetDataModel.
"""

from __future__ import annotations

import array
import logging
import math
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any, BinaryIO

from atboffice.modules.spreadsheet.calc.references import abs_range_name, cell_name, quote_sheet
from atboffice.modules.spreadsheet.models.sheet_model import (
    BorderStyle,
    CellData,
    SheetDataModel,
)
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel
from atboffice.utils.gc_pause import paused_gc

logger = logging.getLogger(__name__)

try:
    import xlrd

    HAS_XLRD = True
except ImportError:
    xlrd = None  # type: ignore[assignment]
    HAS_XLRD = False


#: Days from the first day Excel counts to the first one of workbooks from the old Macintosh
DAYS_1904 = 1462


def _whole(value: float) -> int | float:
    return int(value) if value.is_integer() else value


def _number(value: float) -> int | float | str:
    """A stored number, or the error Excel shows for one that is not a number."""
    return _whole(value) if math.isfinite(value) else "#NUM!"


def is_xls_supported() -> bool:
    """Return True if xlrd is installed and functional in the environment."""
    return HAS_XLRD


def _rgb_from_color_index(book: Any, color_index: int) -> str | None:
    """Convert an xlrd palette color index to a hexadecimal '#RRGGBB' string."""
    if not hasattr(book, "colour_map"):
        return None
    # 0x40 and above usually denote default/system color indices in BIFF
    if color_index is None or color_index >= 0x40 or color_index < 0:
        return None
    rgb = book.colour_map.get(color_index)
    if rgb and isinstance(rgb, (tuple, list)) and len(rgb) == 3:
        r, g, b = rgb
        if 0 <= r <= 255 and 0 <= g <= 255 and 0 <= b <= 255:
            return f"#{r:02x}{g:02x}{b:02x}"
    return None


def _map_hor_align(hor_align: int) -> str:
    """Map xlrd horizontal alignment integer to ATBOffice alignment name."""
    mapping = {
        0: "general",
        1: "left",
        2: "center",
        3: "right",
        4: "fill",
        5: "justify",
        6: "center",
        7: "distributed",
    }
    return mapping.get(hor_align, "general")


def _map_vert_align(vert_align: int) -> str:
    """Map xlrd vertical alignment integer to ATBOffice alignment name."""
    mapping = {
        0: "top",
        1: "center",
        2: "bottom",
        3: "justify",
        4: "distributed",
    }
    return mapping.get(vert_align, "bottom")


def _map_border_style(book: Any, line_style: int, color_index: int) -> BorderStyle | None:
    """Map xlrd border line style and color index to BorderStyle."""
    if not line_style or line_style == 0:
        return None
    style_names = {
        1: "thin",
        2: "medium",
        3: "dashed",
        4: "dotted",
        5: "thick",
        6: "double",
        7: "hair",
    }
    style = style_names.get(line_style, "thin")
    color = _rgb_from_color_index(book, color_index)
    return BorderStyle(style=style, color=color)


def _style_template(book: Any, xf_idx: int) -> CellData:
    """An empty cell with the formatting of the XF record ``xf_idx``."""
    cell_data = CellData()
    try:
        xf = book.xf_list[xf_idx]
        font = book.font_list[xf.font_index]

        # Number format
        fmt_obj = book.format_map.get(xf.format_key)
        if fmt_obj and fmt_obj.format_str:
            cell_data.format_code = fmt_obj.format_str

        # Font styles
        cell_data.bold = bool(getattr(font, "bold", 0))
        cell_data.italic = bool(getattr(font, "italic", 0))
        cell_data.underline = bool(getattr(font, "underlined", 0))
        cell_data.strike = bool(getattr(font, "struck_out", 0))
        if getattr(font, "name", None):
            cell_data.font_family = font.name
        if getattr(font, "height", None):
            cell_data.font_size = max(6, int(round(font.height / 20.0)))

        fg_color = _rgb_from_color_index(book, getattr(font, "colour_index", 0))
        if fg_color:
            cell_data.fg_color = fg_color

        # Background
        bg = getattr(xf, "background", None)
        if bg:
            bg_cidx = getattr(bg, "background_colour_index", 0)
            bg_color = _rgb_from_color_index(book, bg_cidx)
            if bg_color:
                cell_data.bg_color = bg_color

        protection = getattr(xf, "protection", None)
        if protection is not None:
            cell_data.locked = bool(protection.cell_locked)
            cell_data.hidden = bool(protection.formula_hidden)

        # Alignment
        align = getattr(xf, "alignment", None)
        if align:
            cell_data.align_h = _map_hor_align(getattr(align, "hor_align", 0))
            cell_data.align_v = _map_vert_align(getattr(align, "vert_align", 2))
            cell_data.wrap_text = bool(getattr(align, "text_wrapped", 0))
            cell_data.indent = int(getattr(align, "indent_level", 0))

        # Borders
        border = getattr(xf, "border", None)
        if border:
            cell_data.border_left = _map_border_style(
                book, border.left_line_style, border.left_colour_index
            )
            cell_data.border_right = _map_border_style(
                book, border.right_line_style, border.right_colour_index
            )
            cell_data.border_top = _map_border_style(
                book, border.top_line_style, border.top_colour_index
            )
            cell_data.border_bottom = _map_border_style(
                book, border.bottom_line_style, border.bottom_colour_index
            )
    except Exception:
        logger.debug("Could not read the cell format %s", xf_idx, exc_info=True)
    return cell_data


def _shows_a_day(format_code: str) -> bool:
    """Whether a date format shows a day, month or year, not only a time or a duration."""
    code = re.sub(r'"[^"]*"|\\.|_.|\*.|\[[^\]]*\]', "", format_code).lower()
    return "y" in code or "d" in code or "mmm" in code


def _extract_cell_data(
    book: Any,
    sheet: Any,
    r: int,
    c: int,
    ctype: int,
    raw_val: Any,
    has_formatting: bool,
    styles: dict[int, CellData],
) -> CellData | None:
    """Extract and style a single cell from raw xlrd row values."""
    if ctype == xlrd.XL_CELL_EMPTY:
        return None
    if ctype == xlrd.XL_CELL_BLANK and not has_formatting:
        return None

    value: Any = None
    format_code = "General"

    if ctype == xlrd.XL_CELL_TEXT:
        value = str(raw_val)
    elif ctype == xlrd.XL_CELL_NUMBER:
        try:
            value = _number(float(raw_val))
        except (ValueError, TypeError):
            value = raw_val
    elif ctype == xlrd.XL_CELL_BOOLEAN:
        value = bool(raw_val)
    elif ctype == xlrd.XL_CELL_DATE:
        # The serial number, as in an .xlsx, so that formulas can count with it (#1002).
        fval = float(raw_val)
        value = _number(fval)
        if not has_formatting:
            format_code = "YYYY-MM-DD" if fval.is_integer() else "YYYY-MM-DD HH:MM:SS"
    elif ctype == xlrd.XL_CELL_ERROR:
        value = xlrd.error_text_from_code.get(raw_val, "#ERROR!")
    elif ctype == xlrd.XL_CELL_BLANK:
        value = None
    else:
        value = raw_val

    if has_formatting:
        try:
            xf_idx = sheet.cell_xf_index(r, c)
        except Exception:
            logger.debug("Cell (%s, %s) has no format", r, c, exc_info=True)
            xf_idx = -1
        if xf_idx < 0:
            cell_data = CellData(value=value)
        else:
            # Many cells share few formats, so each one is worked out once (#1008).
            template = styles.get(xf_idx)
            if template is None:
                template = styles[xf_idx] = _style_template(book, xf_idx)
            cell_data = CellData.__new__(CellData)
            cell_data.__dict__ = template.__dict__.copy()
            cell_data.value = value
    else:
        cell_data = CellData(value=value, format_code=format_code)

    if (
        ctype == xlrd.XL_CELL_DATE
        and math.isfinite(fval)
        and book.datemode == 1
        and _shows_a_day(cell_data.format_code or "")
    ):
        # Ledger counts days from 1900 everywhere, typed dates included, so the days of a
        # workbook that counts from 1904 are converted; the dates stay what they were.
        cell_data.value = _whole(fval + DAYS_1904)

    if ctype == xlrd.XL_CELL_BLANK:
        has_custom_style = bool(
            cell_data.bg_color
            or cell_data.border_left
            or cell_data.border_right
            or cell_data.border_top
            or cell_data.border_bottom
            or cell_data.format_code != "General"
            or not cell_data.locked  # may be filled in on a protected sheet
        )
        if not has_custom_style:
            return None

    return cell_data


def _import_sheet_extras(sheet: Any, sheet_model: SheetDataModel) -> None:
    """Comments, hyperlinks and freeze panes, where xlrd exposes them."""
    for (r, c), note in (getattr(sheet, "cell_note_map", None) or {}).items():
        text = getattr(note, "text", "") or ""
        if text:
            sheet_model.set_comment(r, c, text, author=getattr(note, "author", "") or "")
    for (r, c), link in (getattr(sheet, "hyperlink_map", None) or {}).items():
        target = getattr(link, "url_or_path", None) or ""
        location = getattr(link, "textmark", None) or ""
        if not (target or location):
            continue
        sheet_model.links.append(
            {
                "r": r,
                "c": c,
                "ref": cell_name(r, c),
                "target": target,
                "location": location,
                "display": getattr(link, "desc", None) or "",
                "tooltip": getattr(link, "quicktip", None) or "",
            }
        )
    if getattr(sheet, "panes_are_frozen", 0):
        sheet_model.freeze_rows = int(getattr(sheet, "horz_split_pos", 0) or 0)
        sheet_model.freeze_cols = int(getattr(sheet, "vert_split_pos", 0) or 0)


def _import_names(book: Any, wb: WorkbookModel) -> None:
    """Defined names that refer to one cell range (built-in and hidden names are skipped)."""
    from atboffice.modules.spreadsheet.models import defined_names

    sheet_names = [s.name for s in wb.sheets]
    for nobj in getattr(book, "name_obj_list", None) or []:
        if getattr(nobj, "builtin", 0) or getattr(nobj, "hidden", 0):
            continue
        try:
            refs = nobj.result.value if nobj.result is not None else None
            ref3d = refs[0] if refs and len(refs) == 1 else None
            if ref3d is None:
                continue
            sh_lo, sh_hi, r_lo, r_hi, c_lo, c_hi = ref3d.coords
            if sh_hi - sh_lo != 1 or not 0 <= sh_lo < len(sheet_names):
                continue
            area = abs_range_name({"r1": r_lo, "c1": c_lo, "r2": r_hi - 1, "c2": c_hi - 1})
            target = f"{quote_sheet(sheet_names[sh_lo])}!{area}"
            scope = nobj.scope if getattr(nobj, "scope", -1) >= 0 else None
            defined_names.set_name(wb, nobj.name, target, scope)
        except (AttributeError, TypeError, ValueError, IndexError):
            logger.warning("Skipping .xls name %r that is not a cell range", nobj.name)


def _import_open_styles(book: Any, sheet: Any, model: SheetDataModel, styles: Any) -> None:
    """The formats of whole columns and rows that may be filled in on a protected sheet."""

    def style(xf_idx: int) -> CellData | None:
        if xf_idx not in styles:
            styles[xf_idx] = _style_template(book, xf_idx)
        return None if styles[xf_idx].locked else styles[xf_idx].clone()

    for col, info in (getattr(sheet, "colinfo_map", None) or {}).items():
        found = style(info.xf_index)
        if found is not None and col < 256:
            model.col_styles[col] = found
    for row, info in (getattr(sheet, "rowinfo_map", None) or {}).items():
        if getattr(info, "has_default_xf_index", 0):
            found = style(info.xf_index)
            if found is not None:
                model.row_styles[row] = found
            elif model.col_styles:  # a locked row crosses the open columns
                model.row_styles[row] = styles[info.xf_index].clone()


def _import_records(
    source: dict[str, Any],
    wb: WorkbookModel,
    xlrd_book: Any,
    cancel_check: Callable[[], bool] | None = None,
) -> bool:
    """What xlrd leaves in the record stream: formulas, names, rules, drawings (#1002, #1003).

    Returns False when there is nothing to read (a file older than Excel 97) or the names
    could not be read. The values are in place already, so an unreadable part costs only
    itself.
    """
    from atboffice.modules.spreadsheet.io import xls_rules, xls_sheet
    from atboffice.modules.spreadsheet.io.xls_drawings import import_chart_sheets, import_drawings
    from atboffice.modules.spreadsheet.io.xls_records import open_records

    try:
        content = source.get("file_contents")
        if content is None:
            content = Path(source["filename"]).read_bytes()
        records = open_records(content, xlrd_book.encoding)
    except Exception:
        logger.warning("Could not read the records of the .xls workbook", exc_info=True)
        return False
    if records is None or len(records.offsets) != len(wb.sheets):
        return False

    def colour(color_index: int) -> str | None:
        return _rgb_from_color_index(xlrd_book, color_index)

    def font(font_index: int) -> tuple[str, float, bool, bool, str | None] | None:
        fonts = getattr(xlrd_book, "font_list", None) or []
        if font_index >= len(fonts):
            return None
        found = fonts[font_index]
        look = (bool(found.bold), bool(found.italic), colour(found.colour_index))
        return (found.name, found.height / 20.0, *look)

    failed = 0
    for index, sheet in enumerate(wb.sheets):
        if cancel_check and cancel_check():
            raise InterruptedError("XLS read cancelled by user.")
        try:
            own = xls_sheet.own_records(records.sheet_records(index))
            failed += xls_sheet.import_formulas(records, own, sheet)
            xls_sheet.import_protection(own, sheet)
            xls_rules.import_conditional_formats(records, own, sheet, colour)
            xls_rules.import_validations(
                records, own, sheet, DAYS_1904 if xlrd_book.datemode == 1 else 0
            )
            xls_rules.import_auto_filter(records, own, index, sheet)
        except Exception:
            logger.warning("Could not read all of the sheet %r", sheet.name, exc_info=True)
    if failed:
        logger.warning("%d formulas of the .xls workbook are kept as values", failed)
    import_drawings(records, wb, colour, font)
    places = import_chart_sheets(records, wb)
    wb._active_sheet_index = 0
    try:
        xls_sheet.import_names(records, wb, places)
    except Exception:
        logger.warning("Could not read the names of the .xls workbook", exc_info=True)
        return False
    return True


@paused_gc()
def read_xls(
    source: str | Path | bytes | BinaryIO,
    workbook: WorkbookModel | None = None,
    cancel_check: Callable[[], bool] | None = None,
    progress_callback: Callable[[int, int], None] | None = None,
    password: str | None = None,
) -> WorkbookModel:
    """Read a binary Excel 97-2003 (.xls) workbook into a WorkbookModel.

    Encrypted workbooks are decrypted with msoffcrypto-tool first, using
    ``password`` or, when it is None, Excel's built-in default password.

    Args:
        source: File path, raw bytes, or binary stream of an .xls file.
        workbook: Existing WorkbookModel to populate. If None, a new instance is created.
        cancel_check: Optional callable returning True to abort loading mid-way.
        progress_callback: Optional callable receiving (current_sheet, total_sheets).

    Returns:
        WorkbookModel containing the imported worksheets and cell data.

    Raises:
        RuntimeError: If xlrd is not installed in the environment.
        PermissionError: If the workbook is encrypted and ``password`` (or the
            default password) does not open it.
        ValueError: If the file is not a valid BIFF workbook or is corrupted.
        InterruptedError: If cancel_check returns True during processing.
    """
    if not HAS_XLRD or xlrd is None:
        raise RuntimeError("xlrd is not installed in the current environment.")

    book_kwargs: dict[str, Any] = {}
    if isinstance(source, (str, Path)):
        p = Path(source)
        if not p.exists():
            raise FileNotFoundError(f"File not found: {p}")
        book_kwargs["filename"] = str(p.resolve())
    elif isinstance(source, bytes):
        book_kwargs["file_contents"] = source
    elif hasattr(source, "read"):
        content = source.read()
        book_kwargs["file_contents"] = content
    else:
        raise TypeError(f"Unsupported source type: {type(source)}")

    # Attempt opening with formatting_info=True first for full styles;
    # fall back to formatting_info=False on BIFF5/BIFF7 or NotImplementedError.
    book = None
    has_formatting = True
    try:
        book = xlrd.open_workbook(formatting_info=True, on_demand=False, **book_kwargs)
    except NotImplementedError:
        has_formatting = False
        book = xlrd.open_workbook(formatting_info=False, on_demand=False, **book_kwargs)
    except xlrd.biffh.XLRDError as err:
        err_msg = str(err).lower()
        if "encrypted" in err_msg or "password" in err_msg:
            from atboffice.vfs.crypto import InvalidPasswordError, decrypt_legacy_binary

            raw = (
                Path(book_kwargs["filename"]).read_bytes()
                if "filename" in book_kwargs
                else book_kwargs["file_contents"]
            )
            try:
                plain = decrypt_legacy_binary(raw, password)
            except InvalidPasswordError as pw_err:
                raise PermissionError(f"Workbook is encrypted: {err}") from pw_err
            except ValueError as dec_err:
                raise ValueError(f"Cannot decrypt XLS workbook: {dec_err}") from dec_err
            return read_xls(
                plain,
                workbook=workbook,
                cancel_check=cancel_check,
                progress_callback=progress_callback,
            )
        # Try without formatting info if error was formatting related
        try:
            has_formatting = False
            book = xlrd.open_workbook(formatting_info=False, on_demand=False, **book_kwargs)
        except Exception as retry_err:
            raise ValueError(f"Failed to parse XLS workbook: {retry_err}") from retry_err
    except Exception as err:
        try:
            has_formatting = False
            book = xlrd.open_workbook(formatting_info=False, on_demand=False, **book_kwargs)
        except Exception:
            raise ValueError(f"Failed to parse XLS workbook: {err}") from err

    if book is None:
        raise ValueError("Could not open XLS workbook.")

    wb = workbook if workbook is not None else WorkbookModel()

    # Clear default or existing sheets
    wb._sheets.clear()
    wb._active_sheet_index = 0

    # Process each worksheet
    num_sheets = book.nsheets
    if num_sheets == 0:
        # Guarantee at least one sheet exists
        wb.add_sheet("Sheet1")
        return wb

    styles: dict[int, CellData] = {}
    for sheet_idx in range(num_sheets):
        if cancel_check and cancel_check():
            raise InterruptedError("XLS read cancelled by user.")
        if progress_callback:
            progress_callback(sheet_idx, num_sheets)

        sheet = book.sheet_by_index(sheet_idx)
        sheet_name = sheet.name or f"Sheet{sheet_idx + 1}"
        sheet_model = SheetDataModel(name=sheet_name)

        # 1. Merged cells mapping: xlrd half-open [rlo, rhi), [clo, chi)
        # -> inclusive (rlo, clo, rhi-1, chi-1)
        merged_cells = getattr(sheet, "merged_cells", []) or []
        for rlo, rhi, clo, chi in merged_cells:
            if rhi > rlo and chi > clo:
                sheet_model.add_merge(rlo, clo, rhi - 1, chi - 1)

        # 2. Column widths & hidden columns
        colinfo_map = getattr(sheet, "colinfo_map", {}) or {}
        for col_idx, colinfo in colinfo_map.items():
            width_val = getattr(colinfo, "width", 0)
            if width_val > 0:
                # 256 units = 1 character width ~ 8 pixels standard at 96 DPI
                px = max(12, int(round((width_val / 256.0) * 8.0)))
                sheet_model.geometry.set_col_width(col_idx, px)
            if getattr(colinfo, "hidden", 0):
                sheet_model.geometry.hidden_cols.add(col_idx)

        # 3. Row heights & hidden rows
        rowinfo_map = getattr(sheet, "rowinfo_map", {}) or {}
        for row_idx, rowinfo in rowinfo_map.items():
            height_twips = getattr(rowinfo, "height", 0)
            has_default = getattr(rowinfo, "has_default_height", 0)
            if height_twips > 0 and not has_default:
                # 20 twips = 1 pt. At 96 DPI, 1 pt = 96/72 px = 1.333 px. px = twips / 15.0
                px = max(12, int(round(height_twips / 15.0)))
                sheet_model.geometry.set_row_height(row_idx, px)
            if getattr(rowinfo, "hidden", 0):
                sheet_model.geometry.hidden_rows.add(row_idx)

        # 4. Cell data extraction (high-speed sparse traversal)
        nrows = sheet.nrows
        ncols = sheet.ncols

        zero_bytes = b"\x00" * ncols if ncols > 0 else b""
        raw_cell_types = getattr(sheet, "_cell_types", None)
        raw_cell_values = getattr(sheet, "_cell_values", None)
        has_raw_arrays = (
            raw_cell_types is not None
            and raw_cell_values is not None
            and isinstance(raw_cell_types, list)
            and len(raw_cell_types) >= nrows
        )

        for r in range(nrows):
            if cancel_check and (r & 1023 == 0) and cancel_check():
                raise InterruptedError("XLS read cancelled by user.")

            if has_raw_arrays:
                row_types = raw_cell_types[r]
                # High-speed row emptiness test:
                # If row_types is array.array('B') of length ncols, tobytes() is
                # a single C memcmp against zero_bytes
                if isinstance(row_types, array.array) and len(row_types) == ncols:
                    if row_types.tobytes() == zero_bytes:
                        continue
                elif not any(row_types):
                    continue

                row_vals = raw_cell_values[r]
                for c, ctype in enumerate(row_types):
                    if ctype == xlrd.XL_CELL_EMPTY:
                        continue
                    if ctype == xlrd.XL_CELL_BLANK and not has_formatting:
                        continue
                    raw_val = row_vals[c] if c < len(row_vals) else None
                    cell_data = _extract_cell_data(
                        book, sheet, r, c, ctype, raw_val, has_formatting, styles
                    )
                    if cell_data is not None:
                        sheet_model.set_cell(r, c, cell_data)
            else:
                for c in range(ncols):
                    cell = sheet.cell(r, c)
                    ctype = cell.ctype
                    if ctype == xlrd.XL_CELL_EMPTY:
                        continue
                    if ctype == xlrd.XL_CELL_BLANK and not has_formatting:
                        continue
                    cell_data = _extract_cell_data(
                        book, sheet, r, c, ctype, cell.value, has_formatting, styles
                    )
                    if cell_data is not None:
                        sheet_model.set_cell(r, c, cell_data)

        _import_sheet_extras(sheet, sheet_model)
        if has_formatting:
            _import_open_styles(book, sheet, sheet_model, styles)
        wb.add_sheet(name=sheet_name, sheet=sheet_model)

    if not _import_records(book_kwargs, wb, book, cancel_check):
        _import_names(book, wb)

    if progress_callback:
        progress_callback(num_sheets, num_sheets)

    wb.adopt_stored_values()
    return wb
