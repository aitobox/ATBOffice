# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Lectern's Format > Font: the dialog Quire has, for the text of slides."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from PySide6.QtWidgets import QDialog

from atboffice.core.i18n import safe_tr
from atboffice.modules.presentation.models.designs import resolve_color
from atboffice.modules.presentation.models.text import TextRun
from atboffice.modules.writer.dialogs.font_dialog import FontDialog
from atboffice.modules.writer.models.properties import RunProperties
from atboffice.modules.writer.views import doc_actions

if TYPE_CHECKING:
    from atboffice.ui.shell.lectern_window import LecternWindow

#: Settings of the dialog that slide text cannot hold.
WITHOUT = ("dstrike", "vanish", "w_scale", "position", "kern")

#: Quire's underline name -> a:rPr u style; "" is a plain single line.
_UNDERLINES = {"double": "dbl", "dotted": "dotted", "dashed": "dash", "wave": "wavy"}
_UNDERLINE_NAMES = {style: name for name, style in _UNDERLINES.items()}

_SUPERSCRIPT, _SUBSCRIPT = 30000, -25000


def props_of(run: TextRun) -> RunProperties:
    """How the dialog shows ``run``."""
    props = RunProperties()
    props.font, props.font_ea = run.font or "Tahoma", run.font_ea or run.font or "Tahoma"
    props.sz = float(run.size or 18.0)
    props.b, props.i, props.strike = bool(run.bold), bool(run.italic), bool(run.strike)
    if run.underline:
        props.u = _UNDERLINE_NAMES.get(run.u_style, "single")
    if run.color:
        props.color = resolve_color(run.color).lstrip("#").upper()
    if run.baseline:
        props.vert = "superscript" if run.baseline > 0 else "subscript"
    props.caps, props.small_caps = run.cap == "all", run.cap == "small"
    props.spacing = float(run.spc or 0.0)
    return props


def run_values(fields: list[str], new: RunProperties) -> dict[str, Any]:
    """The ``TextRun`` fields that the changed dialog ``fields`` set."""
    values: dict[str, Any] = {}
    for field, name in (
        ("font", "font"),
        ("font_ea", "font_ea"),
        ("sz", "size"),
        ("b", "bold"),
        ("i", "italic"),
        ("strike", "strike"),
        ("spacing", "spc"),
    ):
        if field in fields:
            values[name] = getattr(new, field)
    if "u" in fields:
        values["underline"] = new.u != "none"
        values["u_style"], values["u_cmpd"] = _UNDERLINES.get(new.u, ""), ""
    if "color" in fields and new.color != "auto":
        values["color"], values["grad"], values["alpha"] = f"#{new.color}", None, 1.0
    if "vert" in fields:
        raised = {"superscript": _SUPERSCRIPT, "subscript": _SUBSCRIPT}
        values["baseline"] = raised.get(new.vert, 0)
    if "caps" in fields or "small_caps" in fields:
        values["cap"] = "all" if new.caps else "small" if new.small_caps else "none"
    return values


def open_font_dialog(window: LecternWindow) -> FontDialog | None:
    """Format > Font for the text being edited, or all text of the selected shapes."""
    editor = window.lectern_commands.active_editor()
    items = [] if editor is not None else window.lectern_commands.selected_items()
    bodies = [(item, body) for item in items for body in window._selected_text_bodies(item)]
    if editor is None and not bodies:
        window.show_status_message(safe_tr("请先选择文字"), 3000)
        return None
    if editor is not None:
        runs = editor.selected_runs()
    else:
        for _item, body in bodies:
            window._ensure_body_run(body)
        runs = [run for _item, body in bodies for para in body.paragraphs for run in para.runs]
    shown = [props_of(run) for run in runs]
    mixed = doc_actions.mixed_font_fields(shown)
    dialog = FontDialog(shown[0], window, mixed, without=WITHOUT)
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return dialog
    new = dialog.get_properties()
    # Only what the person changed, so mixed formatting in the selection survives.
    values = run_values(doc_actions.changed_font_fields(dialog.initial_properties, new), new)
    if not values:
        return dialog
    if editor is not None:
        editor.set_run_values(values)
    for run in runs if editor is None else ():
        for name, value in values.items():
            setattr(run, name, value)
    for item, _body in bodies:
        item.update()
    window._finish_text_format(True)
    return dialog
