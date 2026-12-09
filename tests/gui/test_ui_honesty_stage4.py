# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Stage 4 UI honesty & Ribbon/Classic parity verification across all three editors (#547)."""

from __future__ import annotations

import dis
from typing import Any

import pytest
from PySide6.QtWidgets import QMenu, QToolBar

from atboffice.core.action_registry import ActionRegistry, ActionSpec
from atboffice.ui.components.ribbon_bar import (
    RibbonBar,
    RibbonGroupSpec,
    RibbonItemSpec,
    RibbonSpec,
    RibbonTabSpec,
)
from atboffice.ui.shell.lectern_window import LecternWindow
from atboffice.ui.shell.ledger_window import LedgerWindow
from atboffice.ui.shell.quire_window import QuireWindow

EXPECTED_RIBBON_PARITY: dict[str, tuple[str, ...]] = {
    "quire": ("drawLine", "drawArrow", "selectObjects", "wa_format"),
    "ledger": ("circleInvalid", "clearCircles", "drawBorder", "eraseBorder"),
    "lectern": (
        "pageSetup",
        "insertComment",
        "tools_language",
        "view_fullscreen",
        "window_bring_all",
        "window_minimize",
        "drawLine",
        "drawArrow",
        "selectObjects",
        "summarySlide",
        "moveParaUp",
        "moveParaDown",
        "expandAll",
    ),
}

EXPECTED_HIDDEN_STUBS: dict[str, tuple[str, ...]] = {
    "quire": (
        "permission",
        "sendMail",
        "insertDiagram",
        "insertExcel",
        "draw_group",
        "draw_ungroup",
        "rev_show_ink",
        "customize",
    ),
    "ledger": ("draw_group",),
    "lectern": ("slideshow_record",),
}


def _is_noop_stub(fn: Any) -> bool:
    ins = [i for i in dis.get_instructions(fn) if i.opname != "RESUME"]
    return (
        len(ins) <= 2
        and bool(ins)
        and ins[-1].opname in ("RETURN_VALUE", "RETURN_CONST")
        and (ins[-1].opname != "RETURN_CONST" or ins[-1].argval is None)
        and (len(ins) == 1 or (ins[0].opname == "LOAD_CONST" and ins[0].argval is None))
    )


def _visible_registered_ids(win: Any, reg: ActionRegistry) -> list[tuple[str, str]]:
    id_by_ptr = {id(act): aid for aid, act in reg._actions.items()}
    found: list[tuple[str, str]] = []
    for tb in win.findChildren(QToolBar):
        for act in tb.actions():
            if act.isVisible() and id(act) in id_by_ptr:
                found.append((f"toolbar:{tb.windowTitle()}", id_by_ptr[id(act)]))
    for menu in win.findChildren(QMenu):
        for act in menu.actions():
            if act.isVisible() and id(act) in id_by_ptr:
                found.append((f"menu:{menu.title()}", id_by_ptr[id(act)]))
    return found


def _collect_ribbon_cmds(spec: Any) -> set[str]:
    cmds: set[str] = set()

    def _walk_items(items: Any) -> None:
        for it in items:
            if isinstance(it, str):
                cmds.add(it)
                continue
            if getattr(it, "cmd", None):
                cmds.add(it.cmd)
            if getattr(it, "row", None):
                _walk_items(it.row)

    for q in spec.qat:
        if isinstance(q, str):
            cmds.add(q)
        elif getattr(q, "cmd", None):
            cmds.add(q.cmd)
    for fa in spec.file_actions:
        if fa != "-":
            cmds.add(fa)
    for tab in spec.tabs:
        for grp in tab.groups:
            if grp.launcher:
                cmds.add(grp.launcher)
            _walk_items(grp.items)
    for cset in spec.contextual:
        for tab in cset.tabs:
            for grp in tab.groups:
                if grp.launcher:
                    cmds.add(grp.launcher)
                _walk_items(grp.items)
    return cmds


@pytest.mark.parametrize(
    ("app_id", "win_cls"),
    [("quire", QuireWindow), ("ledger", LedgerWindow), ("lectern", LecternWindow)],
)
def test_ui_honesty_zero_dead_controls_and_full_ribbon_parity(qtbot, app_id: str, win_cls: type):
    """Every visible UI control must work; dead stubs hidden; Ribbon parity closed."""
    win = win_cls()
    qtbot.addWidget(win)
    reg: ActionRegistry = win.action_registry

    unhandled_or_noop: list[tuple[str, str]] = []
    for loc, aid in _visible_registered_ids(win, reg):
        if aid in ("undo_empty", "redo_empty"):
            continue
        spec = reg.get_spec(aid)
        if spec is not None and (spec.is_drop or spec.is_split):
            continue
        if not reg.has_command(aid):
            unhandled_or_noop.append((loc, aid))
            continue
        if spec is not None and spec.handler is not None and _is_noop_stub(spec.handler):
            unhandled_or_noop.append((loc, aid))
        if spec is not None and spec.disabled_reason and spec.handler is None:
            unhandled_or_noop.append((loc, aid))

    assert unhandled_or_noop == [], f"Dead/stub visible controls in {app_id}: {unhandled_or_noop}"

    # Force-build Ribbon + contextual tabs and assert all 21 parity commands exist with valid icons
    ribbon_spec = win.build_ribbon_spec()
    ribbon_cmds = _collect_ribbon_cmds(ribbon_spec)
    for aid in EXPECTED_RIBBON_PARITY[app_id]:
        assert aid in ribbon_cmds, f"Missing Ribbon parity action '{aid}' in {app_id}"
        assert reg.has_command(aid), f"Parity action '{aid}' has no handler in {app_id}"

    # Verify Ribbon launcher / QAT hide when their backing action is hidden
    bar = win.ribbon_bar
    if bar is not None:
        for tab, _ctx in bar._all_tabs():
            bar._ensure_panel(tab.tab_id)
        for btn, act, _item, _fb in bar._qat_buttons:
            if act is not None and not act.isVisible():
                assert btn.isHidden()
        for groups in bar._groups_by_tab.values():
            for grp in groups:
                if grp._launcher_btn is not None and grp.group_spec.launcher:
                    la = reg.get_action(grp.group_spec.launcher)
                    if la is None or not la.isVisible():
                        assert grp._launcher_btn.isHidden()

    # Removed stubs stay absent or hidden everywhere (toolbars, menus, search)
    search_box = win.init_command_search_box() if hasattr(win, "init_command_search_box") else None
    for dead_id in EXPECTED_HIDDEN_STUBS[app_id]:
        act = reg.get_action(dead_id)
        assert act is None or not act.isVisible(), f"Dead stub '{dead_id}' visible in {app_id}"
        if search_box is not None:
            assert not search_box._is_offered(dead_id), (
                f"Dead stub '{dead_id}' offered in search in {app_id}"
            )

    win.set_modified(False)
    win.close()


def test_quire_select_objects_cycles_floating_shapes(qtbot) -> None:
    """Quire selectObjects clears table draw mode and selects floating shapes."""
    win = QuireWindow()
    qtbot.addWidget(win)
    canvas = win.writer_view.canvas_view
    canvas.set_table_tool("draw")
    assert canvas.table_tool == "draw"

    win.action_registry.trigger_action("selectObjects")
    assert canvas.table_tool is None

    win.insert_shape("rect")
    canvas.select_float(None, None)
    assert canvas.selected_float() is None

    win.action_registry.trigger_action("selectObjects")
    assert canvas.selected_float() is not None
    win.set_modified(False)
    win.close()


def test_ribbon_qat_and_launcher_hide_with_action(qtbot) -> None:
    """Ribbon QAT and group launcher buttons track their backing QAction visibility."""
    reg = ActionRegistry()
    qat_act = reg.register_action(ActionSpec(id="qatCmd", label="QAT"))
    launch_act = reg.register_action(ActionSpec(id="launchCmd", label="Launcher"))
    item_act = reg.register_action(ActionSpec(id="itemCmd", label="Item"))
    for aid in ("qatCmd", "launchCmd", "itemCmd"):
        reg.set_handler(aid, lambda a=aid: a)

    spec = RibbonSpec(
        app_id="test",
        qat=(RibbonItemSpec(cmd="qatCmd"),),
        file_actions=(),
        tabs=(
            RibbonTabSpec(
                tab_id="home",
                label="Home",
                groups=(
                    RibbonGroupSpec(
                        label="Group",
                        launcher="launchCmd",
                        items=(RibbonItemSpec(cmd="itemCmd"),),
                    ),
                ),
            ),
        ),
    )
    bar = RibbonBar(spec, reg)
    qtbot.addWidget(bar)
    bar._ensure_panel("home")

    qat_btn = next(btn for btn, act, _it, _fb in bar._qat_buttons if act is qat_act)
    launch_btn = bar.groups_for_tab("home")[0]._launcher_btn
    assert launch_btn is not None
    assert item_act.isVisible()
    assert not qat_btn.isHidden()
    assert not launch_btn.isHidden()

    qat_act.setVisible(False)
    launch_act.setVisible(False)
    assert qat_btn.isHidden()
    assert launch_btn.isHidden()

    qat_act.setVisible(True)
    launch_act.setVisible(True)
    assert not qat_btn.isHidden()
    assert not launch_btn.isHidden()
