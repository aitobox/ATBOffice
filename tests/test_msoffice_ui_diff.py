# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Unit tests for MS Office 2010 vs. ATBOffice UI, action, and shortcut diff scoring."""

from __future__ import annotations

import json
from pathlib import Path

from scripts.office_diff.diff_msoffice_ui import (
    audit_shortcuts,
    compute_scorecard,
    match_control,
    normalize_control_label,
    run_diff,
)


def _sample_atb_data() -> dict:
    return {
        "app": "quire",
        "ribbon": {
            "qat": [{"cmd": "save", "label": "保存", "label_en": "Save"}],
            "file_actions": [
                {
                    "cmd": "open",
                    "canonical_id": "open",
                    "label": "打开",
                    "label_en": "Open",
                    "visible": True,
                    "has_handler": True,
                    "ast": {"is_stub": False},
                }
            ],
            "tabs": [
                {
                    "tab_id": "home",
                    "label": "开始",
                    "label_en": "Home",
                    "groups": [
                        {
                            "label": "字体",
                            "label_en": "Font",
                            "items": [
                                {
                                    "kind": "command",
                                    "cmd": "bold",
                                    "canonical_id": "bold",
                                    "label": "加粗",
                                    "label_en": "Bold",
                                    "has_handler": True,
                                    "visible": True,
                                    "ast": {"is_stub": False},
                                },
                                {
                                    "kind": "command",
                                    "cmd": "brokenStub",
                                    "canonical_id": "brokenStub",
                                    "label": "文本效果",
                                    "label_en": "Text Effects",
                                    "has_handler": True,
                                    "visible": True,
                                    "ast": {"is_stub": True, "stub_reason": "pass_only"},
                                },
                            ],
                        }
                    ],
                }
            ],
            "contextual": [],
        },
        "classic_toolbars": [
            {
                "name": "tables",
                "items": [
                    {
                        "kind": "action",
                        "action_id": "drawTable",
                        "label": "绘制表格",
                        "label_en": "Draw Table",
                    }
                ],
            }
        ],
        "menubar": [
            {
                "title": "格式",
                "items": [
                    {
                        "text": "更改大小写",
                        "text_en": "Change Case",
                        "action_id": "format_change_case",
                    }
                ],
            }
        ],
        "action_registry": {
            "actions": {
                "bold": {
                    "canonical_id": "bold",
                    "aliases": [],
                    "label": "加粗",
                    "label_en": "Bold",
                    "shortcut": "Ctrl+B",
                    "visible": True,
                    "has_handler": True,
                    "ast": {"is_stub": False},
                },
                "drawTable": {
                    "canonical_id": "drawTable",
                    "aliases": [],
                    "label": "绘制表格",
                    "label_en": "Draw Table",
                    "shortcut": "",
                    "visible": True,
                    "has_handler": True,
                    "ast": {"is_stub": False},
                },
                "brokenStub": {
                    "canonical_id": "brokenStub",
                    "aliases": [],
                    "label": "文本效果",
                    "label_en": "Text Effects",
                    "shortcut": "",
                    "visible": True,
                    "has_handler": True,
                    "ast": {"is_stub": True, "stub_reason": "pass_only"},
                },
                "runtimeToast": {
                    "canonical_id": "runtimeToast",
                    "aliases": [],
                    "label": "签名行",
                    "label_en": "Signature Line",
                    "shortcut": "",
                    "visible": True,
                    "has_handler": True,
                    "ast": {"is_stub": False},
                },
            }
        },
        "chrome_and_shortcuts": {
            "chrome": {"has_h_ruler": True},
            "qshortcuts": ["Ctrl+F1"],
            "code_key_bindings": ["Qt.Key.Key_F7", "Ctrl+Shift+C"],
            "context_menus": [],
        },
    }


def test_normalize_control_label_strips_mnemonics_and_shortcuts() -> None:
    assert normalize_control_label("加粗(&B)") == "加粗"
    assert normalize_control_label("粘贴(V)...") == "粘贴"
    assert normalize_control_label("Bold (Ctrl+B)") == "bold"
    assert normalize_control_label("&Save As…") == "save as"


def test_match_control_classifies_match_classic_only_stub_and_missing() -> None:
    atb = _sample_atb_data()
    runtime_toasts = {"runtimeToast"}

    r_match = match_control(
        app="word",
        section="ribbon",
        tab="开始",
        group="字体",
        control_name="加粗",
        atb_data=atb,
        runtime_failed_actions=runtime_toasts,
    )
    assert r_match["status"] == "MATCH"
    assert r_match["credit"] == 1.0

    r_classic = match_control(
        app="word",
        section="ribbon",
        tab="插入",
        group="表格",
        control_name="绘制表格",
        atb_data=atb,
        runtime_failed_actions=runtime_toasts,
    )
    assert r_classic["status"] == "CLASSIC_ONLY"
    assert r_classic["credit"] == 0.5

    r_stub = match_control(
        app="word",
        section="ribbon",
        tab="开始",
        group="字体",
        control_name="文本效果",
        atb_data=atb,
        runtime_failed_actions=runtime_toasts,
    )
    assert r_stub["status"] == "STUB_OR_BROKEN"
    assert r_stub["credit"] == 0.0

    r_missing = match_control(
        app="word",
        section="ribbon",
        tab="开始",
        group="字体",
        control_name="双删除线",
        atb_data=atb,
        runtime_failed_actions=runtime_toasts,
    )
    assert r_missing["status"] == "MISSING"
    assert r_missing["credit"] == 0.0


def test_shippability_gate_blocks_on_any_missing_or_broken_must() -> None:
    rows = [
        {"app": "word", "priority": "must", "weight": 3, "status": "MATCH", "credit": 1.0},
        {"app": "word", "priority": "must", "weight": 3, "status": "MATCH", "credit": 1.0},
        {"app": "word", "priority": "must", "weight": 3, "status": "MATCH", "credit": 1.0},
        {"app": "word", "priority": "must", "weight": 3, "status": "MATCH", "credit": 1.0},
        {"app": "word", "priority": "must", "weight": 3, "status": "MATCH", "credit": 1.0},
        {"app": "word", "priority": "must", "weight": 3, "status": "MISSING", "credit": 0.0},
    ]
    sc = compute_scorecard(rows)
    assert sc["score_pct"] > 80.0
    assert sc["verdict"] == "NOT SHIPPABLE"
    assert len(sc["p0_blockers"]) == 1


def test_out_of_scope_controls_excluded_from_denominator() -> None:
    atb = _sample_atb_data()
    oos = match_control(
        app="word",
        section="ribbon",
        tab="开发工具",
        group="代码",
        control_name="Visual Basic",
        atb_data=atb,
        runtime_failed_actions=set(),
    )
    assert oos["status"] == "OUT_OF_SCOPE"
    sc = compute_scorecard(
        [
            {"app": "word", "priority": "must", "weight": 3, "status": "MATCH", "credit": 1.0},
            oos,
        ]
    )
    assert sc["scored_controls"] == 1
    assert sc["score_pct"] == 100.0
    assert sc["verdict"] == "SHIPPABLE"


def test_empty_or_malformed_uia_entries_do_not_crash(tmp_path: Path) -> None:
    ev = tmp_path / "evidence"
    ev.mkdir()
    for ms_app, atb_app in [("word", "quire"), ("excel", "ledger"), ("powerpoint", "lectern")]:
        (ev / f"msoffice_{ms_app}.json").write_text(
            json.dumps(
                {
                    "app": ms_app,
                    "qat": [{"name": ""}],
                    "tabs": [{"name": "开始", "groups": [{"name": "", "controls": [{}]}]}],
                    "contextual": [],
                    "dropdowns": [],
                    "backstage": [],
                    "status_bar": [],
                }
            ),
            encoding="utf-8",
        )
        (ev / f"atboffice_{atb_app}.json").write_text(
            json.dumps(_sample_atb_data()), encoding="utf-8"
        )
    summary = run_diff(ev, tmp_path / "summary.json", tmp_path / "matrix.csv")
    assert "overall" in summary


def test_shortcut_audit_matches_action_registry_and_widget_handlers() -> None:
    atb_excel = {
        "action_registry": {
            "actions": {
                "format_cells": {"shortcut": "Ctrl+1", "has_handler": True, "visible": True},
                "autoSum": {"shortcut": "Alt+=", "has_handler": True, "visible": True},
            }
        },
        "chrome_and_shortcuts": {
            "qshortcuts": ["Ctrl+Shift+L"],
            "code_key_bindings": ["Qt.Key.Key_F2"],
        },
    }
    rows = audit_shortcuts("excel", atb_excel)
    by_key = {r["shortcut"]: r for r in rows}
    assert by_key["Ctrl+1"]["present"] is True
    assert by_key["Alt+="]["present"] is True
    assert by_key["F2"]["present"] is True
    assert by_key["Ctrl+Shift+L"]["present"] is True


def test_ribbon_drop_container_with_wired_menu_items_is_match() -> None:
    atb = _sample_atb_data()
    atb["ribbon"]["tabs"][0]["groups"][0]["items"].append(
        {
            "kind": "command",
            "cmd": "columns_menu",
            "canonical_id": "columns_menu",
            "drop": True,
            "label": "分栏",
            "label_en": "Columns",
            "has_handler": False,
            "visible": True,
            "menu_items": [{"text": "两栏", "action_id": "col_2"}],
            "ast": {"is_stub": False},
        }
    )
    atb["action_registry"]["actions"]["columns_menu"] = {
        "canonical_id": "columns_menu",
        "label": "分栏",
        "visible": True,
        "has_handler": False,
        "ast": {"is_stub": True, "stub_reason": "missing_handler"},
    }
    res = match_control(
        app="word",
        section="ribbon",
        tab="页面布局",
        group="页面设置",
        control_name="分栏",
        atb_data=atb,
        runtime_failed_actions=set(),
    )
    assert res["status"] == "MATCH"
    assert res["credit"] == 1.0


def test_reset_slide_alias_matches_chinese_reset_label() -> None:
    """Issue #726: PowerPoint's 重设 (Reset) is Lectern's resetSlide, not a P0 gap."""
    from scripts.office_diff.diff_msoffice_ui import SEMANTIC_ALIASES

    assert SEMANTIC_ALIASES["重设"] == ["resetSlide"]


def test_ledger_fill_colour_widget_matches_shading() -> None:
    # Ledger's Home > Font group draws its fill colour picker with a widget factory
    # (_fill_color_btn), labelled "填充颜色"; Excel calls the control "底纹" (#750).
    atb = _sample_atb_data()
    atb["ribbon"]["tabs"][0]["groups"][0]["items"].append(
        {
            "kind": "widget",
            "cmd": None,
            "canonical_id": None,
            "label": "填充颜色",
            "label_en": "Fill Color",
            "has_action": False,
            "menu_items": [],
        }
    )
    res = match_control(
        app="excel",
        section="ribbon",
        tab="开始",
        group="字体",
        control_name="底纹",
        atb_data=atb,
        runtime_failed_actions=set(),
    )
    assert res["status"] == "MATCH"
    assert res["credit"] == 1.0


def test_spelling_status_field_matches_office_in_both_languages() -> None:
    def status(name: str, fields: list[dict]) -> str:
        data = _sample_atb_data()
        data["chrome_and_shortcuts"] = {"chrome": {"status_bar": {"fields": fields}}}
        return match_control(
            app="powerpoint",
            section="status_bar",
            tab="StatusBar",
            group="StatusBar",
            control_name=name,
            atb_data=data,
        )["status"]

    field = [{"key": "spelling", "text": "Spelling No Errors"}]
    for name in ("拼写检查 无错误", "拼写检查 有错误", "Spelling No Errors"):
        assert status(name, field) == "MATCH"
        assert status(name, []) != "MATCH"


def test_quire_has_words_remaining_should_priority_controls(qtbot) -> None:
    """Word 2010 controls of Epic #892, matched against a live Quire window."""
    from atboffice.ui.shell.quire_ribbon import build_quire_ribbon_spec
    from atboffice.ui.shell.quire_window import QuireWindow
    from scripts.office_diff import extract_atboffice_ui as extract

    win = QuireWindow()
    qtbot.addWidget(win)
    try:
        data = {
            "ribbon": extract.extract_ribbon_tree(win, build_quire_ribbon_spec(win)),
            "classic_toolbars": extract.extract_classic_toolbars(win),
            "menubar": extract.extract_menubar(win),
            "action_registry": extract.extract_action_registry(win),
        }
    finally:
        win.set_modified(False)
        win.close()
    picture, drawing = "图片工具 / 格式", "绘图工具 / 格式"
    controls = [
        ("ribbon", "页面布局", "排列", "对齐"),
        ("contextual", picture, "排列", "对齐"),
        ("contextual", drawing, "排列", "对齐"),
        ("ribbon", "引用", "目录", "添加文字"),
        ("ribbon", "引用", "脚注", "下一条脚注"),
        ("ribbon", "引用", "脚注", "显示备注"),
        ("ribbon", "引用", "题注", "插入表目录..."),
        ("ribbon", "引用", "题注", "更新表格"),
        ("contextual", picture, "调整", "删除背景"),
        ("contextual", picture, "调整", "更正"),
        ("contextual", picture, "调整", "艺术效果"),
        ("contextual", picture, "图片样式", "图片版式"),
        ("contextual", drawing, "文本", "创建链接"),
    ]
    rows = [
        match_control(
            app="word", section=section, tab=tab, group=group, control_name=name, atb_data=data
        )
        for section, tab, group, name in controls
    ]
    assert [r["control_name"] for r in rows if r["status"] != "MATCH"] == []
