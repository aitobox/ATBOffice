#!/usr/bin/env python3
# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial
# ruff: noqa: E402, E501
"""Introspect ATBOffice Ribbon, Classic toolbars, menus, ActionRegistry, chrome, and screenshots."""

from __future__ import annotations

import argparse
import ast
import functools
import inspect
import json
import os
import re
import sys
import textwrap
from collections.abc import Callable
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
SRC_ROOT = REPO_ROOT / "src"
if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QAction, QShortcut
from PySide6.QtWidgets import QApplication, QComboBox, QMenu, QToolButton, QWidget

from atboffice.core.i18n import source_to_english
from atboffice.ui.components.color_picker import ColorPickerButton
from atboffice.ui.components.toolbar import DottedGrip, OfficeToolBarSeparator
from atboffice.ui.components.toolbar_buttons import OfficeDropDownButton, OfficeSplitButton
from atboffice.ui.shell.lectern_ribbon import build_lectern_ribbon_spec
from atboffice.ui.shell.lectern_window import LecternWindow
from atboffice.ui.shell.ledger_ribbon import build_ledger_ribbon_spec
from atboffice.ui.shell.ledger_window import LedgerWindow
from atboffice.ui.shell.quire_ribbon import build_quire_ribbon_spec
from atboffice.ui.shell.quire_window import QuireWindow

_FALLBACK_KEYWORDS = (
    "暂不支持",
    "未实现",
    "敬请期待",
    "尚未实现",
    "not implemented",
    "coming soon",
    "not supported yet",
)

_KEY_PATTERN = re.compile(r"(?:Qt\.Key|K)\.Key_[A-Za-z0-9_]+|QKeySequence\([\"']([^\"']+)[\"']\)")


def _resolve_handler(
    registry: Any,
    canonical_id: str | None,
    command_registry: Any | None = None,
) -> Callable[..., Any] | None:
    if not canonical_id or registry is None:
        return None
    h = registry._handlers.get(canonical_id)
    if h is not None:
        return h
    spec = registry._specs.get(canonical_id)
    if spec is None:
        return None
    handler = getattr(spec, "handler", None)
    if handler is not None:
        return handler
    cmd_name = getattr(spec, "command", None)
    if cmd_name:
        try:
            if command_registry is None:
                from atboffice.control.commands import get_command_registry

                command_registry = get_command_registry()
            cmd_spec = command_registry.get(cmd_name)
            if cmd_spec is not None:
                return getattr(cmd_spec, "run", None)
        except Exception:
            return None
    return None


def _clean_text(text: str | None) -> str:
    if not text:
        return ""
    cleaned = re.sub(r"\s*\(&[A-Za-z0-9]\)", "", text)
    cleaned = re.sub(r"(?<!&)&(?!&)", "", cleaned).replace("&&", "&")
    return cleaned.strip()


def _en_text(text: str | None) -> str:
    cleaned = _clean_text(text)
    if not cleaned:
        return ""
    return source_to_english(cleaned) or source_to_english(text or "") or ""


def inspect_handler_ast(handler: Callable[..., Any] | None) -> dict[str, Any]:
    """Inspect a bound ActionRegistry handler via AST to detect stubs or fallback-toast handlers."""
    if handler is None:
        return {"present": False, "is_stub": True, "stub_reason": "missing_handler", "source": ""}

    target: Any = handler
    seen: set[int] = set()
    while id(target) not in seen:
        seen.add(id(target))
        if isinstance(target, functools.partial):
            target = target.func
            continue
        if hasattr(target, "__wrapped__"):
            target = target.__wrapped__
            continue
        break

    qualname = getattr(target, "__qualname__", getattr(target, "__name__", repr(target)))
    try:
        src = inspect.getsource(target)
        src = textwrap.dedent(src)
    except Exception:
        return {
            "present": True,
            "qualname": qualname,
            "is_stub": False,
            "stub_reason": "",
            "source_unavailable": True,
        }

    is_stub = False
    stub_reason = ""
    try:
        tree = ast.parse(src)
        func_nodes = [
            n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
        ]
        if func_nodes:
            body = list(func_nodes[0].body)
            if (
                body
                and isinstance(body[0], ast.Expr)
                and isinstance(body[0].value, ast.Constant)
                and isinstance(body[0].value.value, str)
            ):
                body = body[1:]
            if not body:
                is_stub = True
                stub_reason = "empty_body"
            elif len(body) == 1:
                stmt = body[0]
                if isinstance(stmt, ast.Pass):
                    is_stub = True
                    stub_reason = "pass_only"
                elif (
                    isinstance(stmt, ast.Expr)
                    and isinstance(stmt.value, ast.Constant)
                    and stmt.value.value is Ellipsis
                ):
                    is_stub = True
                    stub_reason = "ellipsis_only"
                elif isinstance(stmt, ast.Raise):
                    is_stub = True
                    stub_reason = "raise_only"
                elif isinstance(stmt, ast.Return) and (
                    stmt.value is None
                    or (isinstance(stmt.value, ast.Constant) and stmt.value.value is None)
                ):
                    is_stub = True
                    stub_reason = "return_none_only"
        lowered = src.lower()
        if not is_stub:
            for kw in _FALLBACK_KEYWORDS:
                if kw.lower() in lowered:
                    # Only treat as stub if the entire function is short (toast/messagebox stub)
                    non_doc_lines = [ln for ln in src.splitlines() if ln.strip()]
                    if len(non_doc_lines) <= 12:
                        is_stub = True
                        stub_reason = f"fallback_message:{kw}"
                        break
    except Exception:
        pass

    return {
        "present": True,
        "qualname": qualname,
        "is_stub": is_stub,
        "stub_reason": stub_reason,
    }


def _extract_qmenu(menu: QMenu | None, registry: Any, depth: int = 0) -> list[dict[str, Any]]:
    if menu is None or depth > 3:
        return []
    out: list[dict[str, Any]] = []
    for act in menu.actions():
        if act.isSeparator():
            continue
        sub = act.menu()
        item_id = _find_action_id(act, registry)
        entry: dict[str, Any] = {
            "text": _clean_text(act.text()),
            "text_en": _en_text(act.text()),
            "action_id": item_id,
            "shortcut": act.shortcut().toString(),
            "enabled": act.isEnabled(),
            "visible": act.isVisible(),
            "checkable": act.isCheckable(),
        }
        if sub is not None:
            entry["submenu"] = _extract_qmenu(sub, registry, depth + 1)
        out.append(entry)
    return out


def _find_action_id(act: QAction, registry: Any) -> str | None:
    if registry is None:
        return None
    for aid, reg_act in registry._actions.items():
        if reg_act is act:
            return str(aid)
    return None


def _extract_ribbon_item(raw: Any, registry: Any, spec_icons: dict[str, str]) -> dict[str, Any]:
    if raw == "|":
        return {"kind": "separator"}
    if isinstance(raw, str):
        cmd = raw
        act = registry.get_action(cmd)
        canonical = registry.resolve_id(cmd)
        handler = _resolve_handler(registry, canonical)
        label = act.text() if act else cmd
        return {
            "kind": "command",
            "cmd": cmd,
            "canonical_id": canonical,
            "size": "medium",
            "label": _clean_text(label),
            "label_en": _en_text(label),
            "tip": _clean_text(act.toolTip() if act else ""),
            "shortcut": act.shortcut().toString() if act else "",
            "has_action": act is not None,
            "has_handler": handler is not None,
            "visible": act.isVisible() if act is not None else False,
            "has_icon": (act is not None and not act.icon().isNull()) or (cmd in spec_icons),
            "ast": inspect_handler_ast(handler),
        }

    if getattr(raw, "row", None) is not None:
        return {
            "kind": "row",
            "items": [_extract_ribbon_item(sub, registry, spec_icons) for sub in raw.row],
        }

    cmd = getattr(raw, "cmd", None)
    act = registry.get_action(cmd) if cmd else None
    canonical = registry.resolve_id(cmd) if cmd else None
    handler = _resolve_handler(registry, canonical) if canonical else None
    widget_factory = getattr(raw, "widget_factory", None)
    widget_label = ""
    if widget_factory is not None:
        try:
            tmp_w = widget_factory(None)
            widget_label = (
                tmp_w.toolTip()
                or getattr(tmp_w, "text", lambda: "")()
                or tmp_w.accessibleName()
                or tmp_w.objectName()
            )
            tmp_w.deleteLater()
        except Exception:
            widget_label = ""
    raw_label = getattr(raw, "label", None) or widget_label or (act.text() if act else cmd or "")
    menu_items: list[dict[str, Any]] = []
    menu_builder = getattr(raw, "menu_builder", None)
    if callable(menu_builder):
        try:
            menu_items = _extract_qmenu(menu_builder(), registry)
        except Exception:
            menu_items = []
    elif act is not None and act.menu() is not None:
        menu_items = _extract_qmenu(act.menu(), registry)

    return {
        "kind": "widget" if widget_factory is not None else "command",
        "cmd": cmd,
        "canonical_id": canonical,
        "size": getattr(raw, "size", "medium"),
        "split": bool(getattr(raw, "split", False)),
        "drop": bool(getattr(raw, "drop", False)),
        "has_menu_builder": callable(menu_builder),
        "label": _clean_text(raw_label),
        "label_en": _en_text(raw_label),
        "tip": _clean_text(act.toolTip() if act else ""),
        "shortcut": act.shortcut().toString() if act else "",
        "has_action": act is not None,
        "has_handler": handler is not None,
        "visible": act.isVisible() if act is not None else (cmd is None),
        "has_icon": (act is not None and not act.icon().isNull())
        or bool(getattr(raw, "icon", None))
        or (cmd in spec_icons if cmd else False),
        "menu_items": menu_items,
        "ast": inspect_handler_ast(handler) if cmd else {"present": False, "is_stub": False},
    }


def extract_ribbon_tree(window: Any, spec: Any) -> dict[str, Any]:
    """Extract QAT, File menu actions, standard tabs, and contextual tabs from a RibbonSpec."""
    reg = window.action_registry
    icons = getattr(spec, "icons", {})

    def _dump_tab(tab: Any) -> dict[str, Any]:
        groups_out: list[dict[str, Any]] = []
        for grp in tab.groups:
            launcher = getattr(grp, "launcher", None)
            launcher_canon = reg.resolve_id(launcher) if launcher else None
            launcher_handler = _resolve_handler(reg, launcher_canon) if launcher_canon else None
            groups_out.append(
                {
                    "label": _clean_text(grp.label),
                    "label_en": _en_text(grp.label),
                    "launcher": launcher,
                    "launcher_has_handler": launcher_handler is not None,
                    "items": [_extract_ribbon_item(it, reg, icons) for it in grp.items],
                }
            )
        return {
            "tab_id": tab.tab_id,
            "label": _clean_text(tab.label),
            "label_en": _en_text(tab.label),
            "groups": groups_out,
        }

    file_actions_out: list[dict[str, Any]] = []
    for aid in getattr(spec, "file_actions", ()):
        if aid == "-":
            continue
        act = reg.get_action(aid)
        canon = reg.resolve_id(aid)
        handler = _resolve_handler(reg, canon)
        file_actions_out.append(
            {
                "cmd": aid,
                "canonical_id": canon,
                "label": _clean_text(act.text() if act else aid),
                "label_en": _en_text(act.text() if act else aid),
                "shortcut": act.shortcut().toString() if act else "",
                "visible": act.isVisible() if act else False,
                "has_handler": handler is not None,
                "ast": inspect_handler_ast(handler),
            }
        )

    contextual_out: list[dict[str, Any]] = []
    for ctx in getattr(spec, "contextual", ()):
        contextual_out.append(
            {
                "set_id": ctx.set_id,
                "set_label": _clean_text(ctx.set_label),
                "set_label_en": _en_text(ctx.set_label),
                "accent": ctx.accent,
                "tabs": [_dump_tab(t) for t in ctx.tabs],
            }
        )

    return {
        "app_id": spec.app_id,
        "qat": [_extract_ribbon_item(q, reg, icons) for q in getattr(spec, "qat", ())],
        "file_actions": file_actions_out,
        "tabs": [_dump_tab(t) for t in getattr(spec, "tabs", ())],
        "contextual": contextual_out,
    }


def extract_classic_toolbars(window: Any) -> list[dict[str, Any]]:
    """Extract all Classic Office 2003 toolbars and their widget/action bindings."""
    reg = window.action_registry
    toolbars_out: list[dict[str, Any]] = []
    for tb_name, tb in getattr(window, "toolbars", {}).items():
        items: list[dict[str, Any]] = []
        for act in tb.actions():
            w = tb.widgetForAction(act)
            if isinstance(w, DottedGrip):
                continue
            if act.isSeparator() or isinstance(w, OfficeToolBarSeparator):
                items.append({"kind": "separator"})
                continue
            if isinstance(w, (OfficeSplitButton, OfficeDropDownButton)):
                def_act = w.defaultAction() if isinstance(w, OfficeSplitButton) else None
                aid = _find_action_id(def_act, reg) if def_act else None
                label = w.text() or (def_act.text() if def_act else "") or w.toolTip()
                items.append(
                    {
                        "kind": "split" if isinstance(w, OfficeSplitButton) else "dropdown",
                        "action_id": aid,
                        "label": _clean_text(label),
                        "label_en": _en_text(label),
                        "tip": _clean_text(w.toolTip()),
                        "menu_items": _extract_qmenu(w.menu(), reg),
                    }
                )
            elif isinstance(w, ColorPickerButton):
                items.append(
                    {
                        "kind": "color_picker",
                        "label": _clean_text(w.toolTip() or w.objectName()),
                        "label_en": _en_text(w.toolTip()),
                    }
                )
            elif isinstance(w, QComboBox):
                items.append(
                    {
                        "kind": "combobox",
                        "object_name": w.objectName(),
                        "label": _clean_text(w.toolTip() or w.accessibleName() or w.objectName()),
                        "label_en": _en_text(w.toolTip() or w.accessibleName()),
                        "count": w.count(),
                    }
                )
            elif isinstance(w, QToolButton) and act is not None:
                aid = _find_action_id(act, reg)
                items.append(
                    {
                        "kind": "action",
                        "action_id": aid,
                        "label": _clean_text(act.text()),
                        "label_en": _en_text(act.text()),
                        "tip": _clean_text(act.toolTip()),
                        "shortcut": act.shortcut().toString(),
                        "visible": act.isVisible(),
                        "enabled": act.isEnabled(),
                    }
                )
            elif isinstance(w, QWidget):
                items.append(
                    {
                        "kind": "widget",
                        "class": type(w).__name__,
                        "object_name": w.objectName(),
                        "label": _clean_text(w.toolTip() or w.objectName()),
                    }
                )
        toolbars_out.append(
            {
                "name": tb_name,
                "title": _clean_text(tb.windowTitle()),
                "visible_default": tb.isVisible(),
                "items": items,
            }
        )
    return toolbars_out


def extract_menubar(window: Any) -> list[dict[str, Any]]:
    """Extract top-level menus and submenus from the main window menu bar."""
    reg = window.action_registry
    menu_bar = getattr(window, "menu_bar", None) or window.menuBar()
    menus_out: list[dict[str, Any]] = []
    for act in menu_bar.actions():
        sub = act.menu()
        if sub is None:
            continue
        menus_out.append(
            {
                "title": _clean_text(act.text()),
                "title_en": _en_text(act.text()),
                "visible": act.isVisible(),
                "items": _extract_qmenu(sub, reg),
            }
        )
    return menus_out


def extract_action_registry(window: Any) -> dict[str, Any]:
    """Dump all ActionRegistry actions, aliases, visibility, shortcuts, and AST stub flags."""
    reg = window.action_registry
    reverse_aliases: dict[str, list[str]] = {}
    for alias, canon in reg._aliases.items():
        reverse_aliases.setdefault(canon, []).append(alias)

    actions_out: dict[str, Any] = {}
    for aid, act in reg._actions.items():
        canon = reg.resolve_id(aid)
        handler = _resolve_handler(reg, canon)
        spec = reg._specs.get(canon)
        actions_out[aid] = {
            "canonical_id": canon,
            "aliases": sorted(reverse_aliases.get(canon, [])),
            "label": _clean_text(act.text()),
            "label_en": _en_text(act.text()),
            "tip": _clean_text(act.toolTip()),
            "shortcut": act.shortcut().toString(),
            "checkable": act.isCheckable(),
            "enabled": act.isEnabled(),
            "visible": act.isVisible() and not bool(act.property("atbHiddenUnhandled")),
            "has_icon": not act.icon().isNull(),
            "has_handler": handler is not None,
            "is_whitelisted": reg.is_whitelisted_action(canon),
            "disabled_reason": getattr(spec, "disabled_reason", "") if spec else "",
            "ast": inspect_handler_ast(handler),
        }
    return {
        "total_actions": len(reg._actions),
        "total_handlers": len(reg._handlers),
        "total_aliases": len(reg._aliases),
        "actions": actions_out,
    }


def _scan_key_bindings_in_files(paths: list[Path]) -> list[str]:
    found: set[str] = set()
    for p in paths:
        if not p.is_file():
            continue
        txt = p.read_text(encoding="utf-8", errors="ignore")
        for m in _KEY_PATTERN.finditer(txt):
            found.add(m.group(1) or m.group(0))
    return sorted(found)


def _scan_context_menu_actions_in_files(paths: list[Path]) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    act_re = re.compile(
        r"""(?:addAction|add_action|_add_act)\(\s*(?:safe_tr\(\s*)?["']([^"']+)["']"""
    )
    reg_re = re.compile(r"""get_action\(\s*["']([^"']+)["']""")
    for p in paths:
        if not p.is_file():
            continue
        txt = p.read_text(encoding="utf-8", errors="ignore")
        labels = sorted(set(act_re.findall(txt)))
        reg_ids = sorted(set(reg_re.findall(txt)))
        results.append(
            {
                "file": str(p.relative_to(REPO_ROOT)).replace("\\", "/"),
                "menu_labels": labels,
                "registry_action_ids": reg_ids,
            }
        )
    return results


def extract_chrome_and_shortcuts(window: Any, app_key: str) -> dict[str, Any]:
    """Extract status bar, key chrome widgets, QShortcuts, keyPress bindings, and context menus."""
    sb = window.statusBar()
    sb_fields: list[dict[str, str]] = []
    if sb is not None and hasattr(sb, "_fields"):
        for key, lbl in sb._fields.items():
            sb_fields.append({"key": str(key), "text": _clean_text(lbl.text())})
    if sb is not None:
        existing_keys = {f["key"] for f in sb_fields}
        for attr in ("lbl_mode", "lbl_circular", "lbl_calc", "lbl_caps", "lbl_num", "lbl_scrl"):
            if attr in existing_keys:
                continue
            w = getattr(sb, attr, None)
            if w is not None and hasattr(w, "text"):
                sb_fields.append({"key": attr, "text": _clean_text(w.text())})

    sb_buttons = []
    if sb is not None:
        for btn in sb.findChildren(QToolButton):
            sb_buttons.append(
                {
                    "object_name": btn.objectName(),
                    "tip": _clean_text(btn.toolTip()),
                    "text": _clean_text(btn.text()),
                }
            )

    shortcuts_qshortcut = []
    for sc in window.findChildren(QShortcut):
        seq = sc.key().toString()
        if seq:
            shortcuts_qshortcut.append(seq)

    chrome: dict[str, Any] = {
        "has_command_search": any(
            type(w).__name__ == "CommandSearchBox" for w in window.findChildren(QWidget)
        ),
        "has_task_pane_dock": getattr(window, "task_pane_dock", None) is not None,
        "status_bar": {
            "class": type(sb).__name__ if sb else None,
            "fields": sb_fields,
            "buttons": sb_buttons,
            "has_zoom_slider": any(
                "slider" in type(c).__name__.lower()
                for c in (sb.findChildren(QWidget) if sb else [])
            ),
        },
    }

    if app_key == "quire":
        wv = window.writer_view
        cv = wv.canvas_view
        chrome.update(
            {
                "has_h_ruler": hasattr(wv, "h_ruler") or hasattr(cv, "h_ruler"),
                "has_v_ruler": hasattr(wv, "v_ruler") or hasattr(cv, "v_ruler"),
                "has_nav_dock": getattr(window, "nav_dock", None) is not None,
                "has_review_pane": hasattr(wv, "review_pane") or hasattr(window, "review_pane"),
            }
        )
        key_files = [
            SRC_ROOT / "atboffice/ui/shell/quire_shortcuts.py",
            SRC_ROOT / "atboffice/modules/writer/views/canvas_input.py",
            SRC_ROOT / "atboffice/modules/writer/views/canvas_view.py",
        ]
        ctx_files = [SRC_ROOT / "atboffice/modules/writer/views/canvas_input.py"]
    elif app_key == "ledger":
        sv = window.spreadsheet_view
        chrome.update(
            {
                "has_formula_bar": getattr(sv, "formula_bar", None) is not None,
                "has_name_box": getattr(getattr(sv, "formula_bar", None), "name_box", None)
                is not None,
                "has_sheet_tab_bar": getattr(sv, "sheet_tab_bar", None) is not None,
                "has_outline_gutter": hasattr(
                    getattr(sv, "grid", None), "_relayout_outline_gutter"
                ),
            }
        )
        key_files = [
            SRC_ROOT / "atboffice/modules/spreadsheet/views/grid_viewport.py",
            SRC_ROOT / "atboffice/modules/spreadsheet/views/grid_navigation.py",
            SRC_ROOT / "atboffice/modules/spreadsheet/views/editor_controller.py",
            SRC_ROOT / "atboffice/modules/spreadsheet/views/formula_bar.py",
            SRC_ROOT / "atboffice/ui/shell/ledger_window.py",
        ]
        ctx_files = [
            SRC_ROOT / "atboffice/modules/spreadsheet/views/grid_menus.py",
            SRC_ROOT / "atboffice/modules/spreadsheet/views/sheet_tab_bar.py",
            SRC_ROOT / "atboffice/modules/spreadsheet/views/object_layer.py",
        ]
    else:
        pv = window.presentation_view
        ws = getattr(pv, "workspace", None)
        chrome.update(
            {
                "has_slide_thumbnails": getattr(ws, "thumbnail_list", None) is not None
                or hasattr(pv, "thumbnail_pane"),
                "has_outline_tab": hasattr(ws, "outline_tree") or hasattr(ws, "left_tabs"),
                "has_notes_editor": getattr(ws, "notes_edit", None) is not None
                or hasattr(ws, "notes_pane"),
                "has_rulers": hasattr(getattr(ws, "canvas_view", None), "show_rulers"),
                "status_view_buttons": len(sb_buttons),
            }
        )
        key_files = [
            SRC_ROOT / "atboffice/modules/presentation/views/slide_canvas.py",
            SRC_ROOT / "atboffice/modules/presentation/views/text_editor.py",
            SRC_ROOT / "atboffice/modules/presentation/views/slideshow_view.py",
            SRC_ROOT / "atboffice/modules/presentation/views/workspace.py",
            SRC_ROOT / "atboffice/ui/shell/lectern_window.py",
        ]
        ctx_files = [
            SRC_ROOT / "atboffice/modules/presentation/views/slide_canvas.py",
            SRC_ROOT / "atboffice/modules/presentation/views/text_editor.py",
            SRC_ROOT / "atboffice/modules/presentation/views/sorter_view.py",
        ]

    return {
        "chrome": chrome,
        "qshortcuts": sorted(set(shortcuts_qshortcut)),
        "code_key_bindings": _scan_key_bindings_in_files(key_files),
        "context_menus": _scan_context_menu_actions_in_files(ctx_files),
    }


def capture_atboffice_screenshots(window: Any, app_key: str, out_dir: Path) -> list[str]:
    """Capture 1280x800 Classic mode and every Ribbon tab screenshot offscreen."""
    out_dir.mkdir(parents=True, exist_ok=True)
    captured: list[str] = []

    window.resize(1280, 800)
    window.set_theme(window.current_theme, "classic")
    window.show()
    QApplication.processEvents()
    classic_path = out_dir / f"{app_key}_classic_default_1280x800.png"
    window.grab().save(str(classic_path), "PNG")
    captured.append(classic_path.name)

    window.set_theme(window.current_theme, "ribbon")
    QApplication.processEvents()
    rb = window.ribbon_bar
    if rb is not None:
        for tab in rb.spec.tabs:
            rb.select_tab(tab.tab_id)
            QApplication.processEvents()
            tab_path = out_dir / f"{app_key}_ribbon_{tab.tab_id}_1280x800.png"
            window.grab().save(str(tab_path), "PNG")
            captured.append(tab_path.name)
    return captured


def extract_app(
    app_key: str,
    win_cls: type[Any],
    spec_fn: Callable[[Any], Any],
    out_dir: Path,
    screenshots_dir: Path,
) -> Path:
    """Instantiate window offscreen, extract UI & action metadata, and save JSON."""
    win = win_cls()
    try:
        spec = spec_fn(win)
        data = {
            "app": app_key,
            "window_class": win_cls.__name__,
            "default_theme": getattr(win, "current_theme", ""),
            "default_style": getattr(win, "current_style", ""),
            "ribbon": extract_ribbon_tree(win, spec),
            "classic_toolbars": extract_classic_toolbars(win),
            "menubar": extract_menubar(win),
            "action_registry": extract_action_registry(win),
            "chrome_and_shortcuts": extract_chrome_and_shortcuts(win, app_key),
            "screenshots": capture_atboffice_screenshots(win, app_key, screenshots_dir),
        }
        out_path = out_dir / f"atboffice_{app_key}.json"
        out_path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        return out_path
    finally:
        try:
            win.set_modified(False)
        except Exception:
            pass
        win.close()
        win.deleteLater()
        QApplication.processEvents()


def main() -> int:
    parser = argparse.ArgumentParser(description="Introspect ATBOffice UI and ActionRegistry")
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=REPO_ROOT / "docs" / "clone" / "evidence" / "msoffice2010_ui",
    )
    parser.add_argument(
        "--screenshots-dir",
        type=Path,
        default=REPO_ROOT / "screenshots" / "msoffice2010_ui" / "atboffice",
    )
    parser.add_argument(
        "--apps",
        nargs="+",
        choices=("quire", "ledger", "lectern"),
        default=["quire", "ledger", "lectern"],
    )
    args = parser.parse_args()
    args.out_dir.mkdir(parents=True, exist_ok=True)
    args.screenshots_dir.mkdir(parents=True, exist_ok=True)

    _app = QApplication.instance() or QApplication(sys.argv)
    targets = [
        ("quire", QuireWindow, build_quire_ribbon_spec),
        ("ledger", LedgerWindow, build_ledger_ribbon_spec),
        ("lectern", LecternWindow, build_lectern_ribbon_spec),
    ]
    selected = set(args.apps)
    for app_key, cls, spec_fn in targets:
        if app_key not in selected:
            continue
        out_path = extract_app(app_key, cls, spec_fn, args.out_dir, args.screenshots_dir)
        print(f"Wrote {out_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
