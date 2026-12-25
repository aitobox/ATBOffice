# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Office diff harness for Ledger: fresh suite files, scenarios and evidence (#845, #850, #851)."""

from __future__ import annotations

import importlib
import json
import os
import re
import sys
import zipfile
from pathlib import Path
from typing import Any

import pytest

from scripts.office_diff import office_craft_diff as craft
from scripts.office_diff import paired_actions
from scripts.office_diff.feature_gaps import load_ui_gaps
from scripts.office_diff.paired_actions import (
    SCENARIOS_DIR,
    _apply_atb_ops_and_save,
    inspect_ooxml_semantics,
    load_scenarios,
)

_SCRIPTS_DIR = str(craft.REPO_ROOT / "scripts")
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)


@pytest.mark.parametrize("ext", ["docx", "xlsx", "pptx"])
def test_action_suite_replaces_the_file_of_an_earlier_run(
    qapp: Any, tmp_path: Path, ext: str
) -> None:
    old = tmp_path / f"action_suite.{ext}"
    with zipfile.ZipFile(old, "w") as zf:
        zf.writestr("stale.txt", "earlier run")
    os.utime(old, (1_700_000_000, 1_700_000_000))
    report = importlib.import_module(f"edit_actions_{ext}").run_suite(tmp_path)
    assert report.ok, report.unexpected_dialogs
    assert old.stat().st_mtime > 1_700_000_000
    with zipfile.ZipFile(old) as zf:
        assert "stale.txt" not in zf.namelist()


def test_save_step_fails_when_nothing_is_written(tmp_path: Path) -> None:
    common = importlib.import_module("action_suite_common")
    target = tmp_path / "action_suite.xlsx"
    target.write_bytes(b"earlier run")
    harness = common.ActionSuiteHarness("xlsx", target)
    harness.trigger = lambda *_a: None  # a Save As that is declined
    with pytest.raises(AssertionError, match="did not write"):
        harness.save_as_new_file(None, target)


ROUND3 = json.loads((SCENARIOS_DIR / "excel_round3.json").read_text(encoding="utf-8"))


def test_round3_covers_core_and_both_topics() -> None:
    ids = {s["id"] for s in ROUND3}
    for tier in ("core", "focus:pivot_tables", "focus:charts"):
        assert ids & {s["id"] for s in load_scenarios("excel", tier=tier)}


ROUND4 = json.loads((SCENARIOS_DIR / "excel_round4.json").read_text(encoding="utf-8"))


def test_round4_covers_comments_validation_and_row_heights() -> None:
    for tier in ("core", "focus:comments", "focus:data_validation"):
        assert any(s in ROUND4 for s in load_scenarios("excel", tier=tier))
    assert all(s["verify"]["row_heights"] for s in ROUND4)
    assert all((craft.REPO_ROOT / s["fixture"]).is_file() for s in ROUND4)


@pytest.mark.parametrize("scenario", ROUND4, ids=[s["id"] for s in ROUND4])
def test_round4_scenario_keeps_parts_heights_and_its_topic(
    scenario: dict[str, Any], tmp_path: Path
) -> None:
    src, dst = craft.REPO_ROOT / scenario["fixture"], tmp_path / "out.xlsx"
    res = _apply_atb_ops_and_save(craft.get_app_profile("excel"), src, dst, scenario["atb_ops"])
    assert res["ok"], res
    semantics = inspect_ooxml_semantics("excel", dst, scenario["verify"]["xml_checks"])
    assert semantics["ok"], semantics
    assert paired_actions.row_height_changes(src, dst) == []
    with zipfile.ZipFile(src) as before, zipfile.ZipFile(dst) as after:
        critical = {n for n in before.namelist() if craft.is_critical_part("excel", n)}
        assert critical <= set(after.namelist())

        def text(zf: zipfile.ZipFile, part: str) -> bytes:
            return b"".join(zf.read(n) for n in zf.namelist() if n.startswith(part))

        rules = b"<dataValidation "
        kept = text(after, "xl/worksheets/").count(rules)
        assert kept == text(before, "xl/worksheets/").count(rules)
        if scenario["topic"] == "data_validation":
            assert kept > 0
        if scenario["topic"] == "comments":
            comments = text(after, "xl/comments")
            assert b"Round 4 comment" in comments
            assert (
                comments.count(b"<comment ") == text(before, "xl/comments").count(b"<comment ") + 1
            )


def test_changed_row_heights_are_reported(tmp_path: Path) -> None:
    ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    paths = []
    for name, row in (("a", '<row r="1"/><row r="2" ht="20"/>'), ("b", '<row r="1" ht="14.25"/>')):
        path = tmp_path / f"{name}.xlsx"
        with zipfile.ZipFile(path, "w") as zf:
            xml = f'<worksheet xmlns="{ns}"><sheetData>{row}</sheetData></worksheet>'
            zf.writestr("xl/worksheets/sheet1.xml", xml)
        paths.append(path)
    assert paired_actions.row_height_changes(paths[0], paths[0]) == []
    changes = paired_actions.row_height_changes(*paths)
    assert [c.split(":")[1] for c in changes] == ["1", "2"]


def test_a_scenario_can_replace_one_of_an_earlier_round(tmp_path: Path) -> None:
    item: dict[str, Any] = {k: "" for k in ("topic", "title", "fixture")}
    item |= {"tier": "core", "office_ops": [], "atb_ops": [], "verify": {}}
    first = [{**item, "id": "locked"}, {**item, "id": "kept"}]
    (tmp_path / "excel.json").write_text(json.dumps(first), encoding="utf-8")
    later = [{**item, "id": "open", "replaces": "locked"}]
    (tmp_path / "excel_round3.json").write_text(json.dumps(later), encoding="utf-8")
    assert [s["id"] for s in load_scenarios("excel", tmp_path)] == ["kept", "open"]


@pytest.mark.parametrize("scenario", ROUND3, ids=[s["id"] for s in ROUND3])
def test_round3_scenario_keeps_every_critical_part(
    scenario: dict[str, Any], tmp_path: Path
) -> None:
    src, dst = craft.REPO_ROOT / scenario["fixture"], tmp_path / "out.xlsx"
    if not src.is_file():
        pytest.skip("the full corpus is not in the repository")
    with zipfile.ZipFile(src) as zf:
        before = set(zf.namelist())
        assert b"<fileSharing" not in zf.read("xl/workbook.xml"), "needs a password in Excel"
    res = _apply_atb_ops_and_save(craft.get_app_profile("excel"), src, dst, scenario["atb_ops"])
    assert res["ok"], res
    semantics = inspect_ooxml_semantics("excel", dst, scenario["verify"]["xml_checks"])
    assert semantics["ok"], semantics
    with zipfile.ZipFile(dst) as zf:
        removed = before - set(zf.namelist())
    assert not [p for p in removed if craft.is_critical_part("excel", p)]


def test_ui_gaps_are_named_from_the_control_name_column(tmp_path: Path) -> None:
    matrix = tmp_path / "ui_matrix.csv"
    matrix.write_text(
        "app,tab,control_name,priority,status\n"
        "excel,布局,图表标题,must,MISSING\n"
        "excel,开始,保存,must,MATCH\n",
        encoding="utf-8",
    )
    assert [(g["tab"], g["label"]) for g in load_ui_gaps(matrix, "excel")] == [("布局", "图表标题")]


def test_archive_evidence_goes_into_the_project(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    projects = []

    def cli(_args: list[str], **kw: Any) -> dict[str, Any]:
        projects.append(kw.get("project_cany"))
        return {"id": f"ev_{len(projects)}", "result": {}}

    monkeypatch.setattr(craft, "run_craft_json", cli)
    office = tmp_path / "office.xlsx"
    office.write_bytes(b"")
    cany = tmp_path / "excel_diff.cany"
    res = paired_actions.compare_paired_saves(
        "excel", tmp_path / "a.xlsx", tmp_path / "b.xlsx", office_saved=office, project_cany=cany
    )
    assert projects == [cany, cany]
    assert [res[k]["evidence_id"] for k in ("orig_vs_atb", "office_vs_atb")] == ["ev_1", "ev_2"]


def test_ledger_is_captured_at_100_percent_like_excel(tmp_path: Path) -> None:
    """The Excel baseline ignores the saved zoom, so a zoomed sheet looked oversized (#848)."""
    from PySide6.QtGui import QImage

    from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
    from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel
    from scripts.office_diff.capture import run_isolated_capture
    from scripts.office_diff.models import DocumentTarget

    baseline = tmp_path / "msoffice"
    baseline.mkdir()
    pictures = []
    for zoom in (100, 160):
        wb = WorkbookModel()
        wb.sheets[0].set_cell_value(1, 1, "Text")
        wb.sheets[0].extra["zoom"] = zoom
        wb.sheets[0].view_state.zoom_scale = zoom
        path = tmp_path / f"zoom{zoom}.xlsx"
        write_xlsx(wb, path)
        blank = QImage(700, 300, QImage.Format.Format_RGB32)
        assert blank.save(str(baseline / f"{path.name}.png"))
        target = DocumentTarget(path.name, path, "xlsx", "excel", "ok", True)
        # In a process of its own, as the harness does: a capture replaces Qt's dialogs.
        res = run_isolated_capture(
            target, tmp_path / "out", timeout=120, canvas_only=True, baseline_dir=baseline
        )
        assert (res.status, res.width, res.height) == ("captured", 700, 300), res.error
        pictures.append(QImage(str(res.screenshot_path)))
    first, second = pictures
    differing = sum(
        first.pixel(x, y) != second.pixel(x, y) for y in range(0, 300, 3) for x in range(0, 700, 3)
    )
    assert differing < 100, "at 160 % every grid line would be somewhere else"


ROUND5 = json.loads((SCENARIOS_DIR / "excel_round5.json").read_text(encoding="utf-8"))
R5_TOPICS = ("macros_vba", "embeddings", "slicers_timelines", "data_validation", "comments")


def test_round5_covers_the_remaining_topics() -> None:
    assert [s["topic"] for s in ROUND5] == list(R5_TOPICS)
    for topic in R5_TOPICS:
        assert any(s in ROUND5 for s in load_scenarios("excel", tier=f"focus:{topic}"))


@pytest.mark.parametrize("scenario", ROUND5, ids=[s["id"] for s in ROUND5])
def test_round5_scenario_keeps_its_topic(scenario: dict[str, Any], tmp_path: Path) -> None:
    src = craft.REPO_ROOT / scenario["fixture"]
    if not src.is_file():
        pytest.skip("the full corpus is not in the repository")
    dst = tmp_path / f"out{src.suffix}"
    res = _apply_atb_ops_and_save(craft.get_app_profile("excel"), src, dst, scenario["atb_ops"])
    assert res["ok"], res
    semantics = inspect_ooxml_semantics("excel", dst, scenario["verify"]["xml_checks"])
    assert semantics["ok"], semantics
    edited = paired_actions.edited_comments(scenario["atb_ops"])
    assert paired_actions.comment_changes(src, dst, edited) == []
    assert paired_actions.validation_changes(src, dst) == []
    assert paired_actions.row_height_changes(src, dst) == []
    with zipfile.ZipFile(src) as before, zipfile.ZipFile(dst) as after:
        kept = set(after.namelist())
        for name in before.namelist():
            if craft.is_critical_part("excel", name):
                assert name in kept
            if name.startswith(("xl/vbaProject", "xl/embeddings/", "xl/slicer")):
                assert after.read(name) == before.read(name)
        if src.suffix == ".xlsm":
            assert b"macroEnabled.main+xml" in after.read("[Content_Types].xml")


NOTES = craft.REPO_ROOT / "tests/docs/excel/xlsx/poi__SimpleWithComments.xlsx"


def _edited_copy(src: Path, dst: Path, part: str, old: bytes, new: bytes) -> Path:
    with zipfile.ZipFile(src) as before, zipfile.ZipFile(dst, "w") as after:
        for name in before.namelist():
            data = before.read(name)
            if name == part:
                assert old in data
                data = data.replace(old, new, 1)
            after.writestr(name, data)
    return dst


def test_changed_comments_are_reported(tmp_path: Path) -> None:
    vml, xml = "xl/drawings/vmlDrawing1.vml", "xl/comments1.xml"
    changes = paired_actions.comment_changes
    assert changes(NOTES, NOTES) == []
    moved = _edited_copy(NOTES, tmp_path / "a.xlsx", vml, b"2, 15, 1, 7,", b"0, 0, 0, 0,")
    assert changes(NOTES, moved) == [f"{vml}:B3:anchor changed"]
    assert changes(NOTES, moved, {"B3"}) == []
    plain = _edited_copy(NOTES, tmp_path / "b.xlsx", xml, b"<b/>", b"")
    assert changes(NOTES, plain) == [f"{xml}:B1:rich text changed"]
    lost = _edited_copy(NOTES, tmp_path / "c.xlsx", vml, b"x:Anchor>", b"x:Other>")
    assert f"{vml}:B1:no anchor" in changes(NOTES, lost, {"B1"})


def test_a_changed_comment_fails_the_scenario(tmp_path: Path, monkeypatch: Any) -> None:
    scenario = {**ROUND5[4], "verify": {"compare_saved_archives": False}}

    def run(name: str) -> dict[str, Any]:
        return paired_actions.run_paired_scenarios(
            "excel",
            [scenario],
            work_root=tmp_path / name,
            office_exe=tmp_path / "none.exe",
            skip_ms_live=True,
        )

    good = run("good")["scenarios"][0]
    assert good["comment_changes"] == [] and good["xml_semantics"]["ok"]
    monkeypatch.setattr(paired_actions, "comment_changes", lambda *_a: ["B3"])
    bad = run("bad")["scenarios"][0]
    assert not bad["xml_semantics"]["ok"]
    assert "comments_changed" in bad["xml_semantics"]["issues"]


ROUND6 = json.loads((SCENARIOS_DIR / "excel_round6.json").read_text(encoding="utf-8"))
R6_TOPICS = ("page_setup", "protection", "header_footer", "slicer_pivot_pair")


def test_round6_covers_workbook_level_topics() -> None:
    assert [s["topic"] for s in ROUND6] == list(R6_TOPICS)
    for topic in R6_TOPICS:
        assert any(s in ROUND6 for s in load_scenarios("excel", tier=f"focus:{topic}"))


@pytest.mark.parametrize("scenario", ROUND6, ids=[s["id"] for s in ROUND6])
def test_round6_scenario_passes_headless(scenario: dict[str, Any], tmp_path: Path) -> None:
    src = craft.REPO_ROOT / scenario["fixture"]
    if not src.is_file():
        pytest.skip("the full corpus is not in the repository")
    offline = {**scenario, "verify": {**scenario["verify"], "compare_saved_archives": False}}
    summary = paired_actions.run_paired_scenarios(
        "excel", [offline], work_root=tmp_path, office_exe=tmp_path / "none.exe", skip_ms_live=True
    )
    result = summary["scenarios"][0]
    assert result["status"] == "PASS_HEADLESS", result
    assert result["col_width_changes"] == [] and result["row_height_changes"] == []
    saved = tmp_path / "paired_actions" / "saves" / f"{scenario['id']}_atb{src.suffix}"

    def settings(path: Path) -> list[list[bytes]]:
        with zipfile.ZipFile(path) as zf:
            sheets = sorted(n for n in zf.namelist() if n.startswith("xl/worksheets/sheet"))
            return [
                re.findall(rb"<headerFooter.*?</headerFooter>|<pageMargins[^>]*>", zf.read(n), re.S)
                for n in sheets
            ]

    assert settings(saved) == settings(src)
    with zipfile.ZipFile(src) as before, zipfile.ZipFile(saved) as after:
        kept = set(after.namelist())
        assert not [
            n for n in before.namelist() if craft.is_critical_part("excel", n) and n not in kept
        ]
        protected = b"<sheetProtection" in before.read("xl/worksheets/sheet1.xml")
        assert (b"<sheetProtection" in after.read("xl/worksheets/sheet1.xml")) is protected
        if scenario["topic"] == "header_footer":  # permissions of a sheet not protected now
            stored = b'<sheetProtection deleteColumns="0" deleteRows="0"/>'
            assert stored in after.read("xl/worksheets/sheet1.xml")


MACROS = (
    craft.REPO_ROOT / "tests/docs/excel/craft/libreoffice__4353ee73ebbf__VariousTestMacros.xlsm"
)


def test_rounded_column_widths_are_reported(tmp_path: Path) -> None:
    changes = paired_actions.col_width_changes
    assert changes(MACROS, MACROS) == []
    sheet = "xl/worksheets/sheet1.xml"
    rounded = _edited_copy(MACROS, tmp_path / "a.xlsm", sheet, b'"9.06640625"', b'"9"')
    assert changes(MACROS, rounded) == [f"{sheet}:{c}:9.06640625 -> 9" for c in "BC"]
    lost = _edited_copy(MACROS, tmp_path / "b.xlsm", sheet, b'width="9.06640625"', b"")
    assert changes(MACROS, lost) == [f"{sheet}:{c}:9.06640625 -> None" for c in "BC"]


def test_a_theme_excel_2010_cannot_open_is_reported(tmp_path: Path) -> None:
    assert inspect_ooxml_semantics("excel", MACROS)["ok"]
    with zipfile.ZipFile(MACROS) as zf:
        theme = zf.read("xl/theme/theme1.xml")
    lines = re.search(rb"<a:lnStyleLst>.*?</a:lnStyleLst>", theme, re.S)[0]
    one = b"<a:lnStyleLst><a:ln/></a:lnStyleLst>"
    short = _edited_copy(MACROS, tmp_path / "a.xlsm", "xl/theme/theme1.xml", lines, one)
    semantics = inspect_ooxml_semantics("excel", short)
    assert semantics["issues"] == ["theme_list_too_short:lnStyleLst:1"] and not semantics["ok"]


def test_a_changed_column_width_fails_the_scenario(tmp_path: Path, monkeypatch: Any) -> None:
    monkeypatch.setattr(paired_actions, "col_width_changes", lambda *_a: ["B"])
    scenario = {**ROUND6[2], "verify": {"compare_saved_archives": False}}

    def issues(**verify: Any) -> list[str]:
        summary = paired_actions.run_paired_scenarios(
            "excel",
            [{**scenario, "verify": {**scenario["verify"], **verify}}],
            work_root=tmp_path,
            office_exe=tmp_path / "none.exe",
            skip_ms_live=True,
        )
        return summary["scenarios"][0]["xml_semantics"]["issues"]

    assert issues() == ["col_widths_changed"]
    assert issues(resizes_columns=True) == []


# -- round 7: CJK metrics, icon sets, untouched protection and views (#971) ---------------

ROUND7 = json.loads((SCENARIOS_DIR / "excel_round7.json").read_text(encoding="utf-8"))
VALIDITY = craft.REPO_ROOT / "tests/docs/excel/craft/libreoffice__07be269457bb__validity.xlsx"
BOOK, SHEET1 = "xl/workbook.xml", "xl/worksheets/sheet1.xml"


def test_round7_covers_cjk_metrics_and_icon_sets() -> None:
    assert [s["topic"] for s in ROUND7] == ["cjk_metrics", "cjk_metrics", "iconset_cf"]
    for scenario in ROUND7:
        assert scenario in load_scenarios("excel", tier=f"focus:{scenario['topic']}")
        assert scenario in load_scenarios("excel", tier="all")


def _run(scenario: dict[str, Any], tmp_path: Path) -> dict[str, Any]:
    offline = {**scenario, "verify": {**scenario["verify"], "compare_saved_archives": False}}
    summary = paired_actions.run_paired_scenarios(
        "excel", [offline], work_root=tmp_path, office_exe=tmp_path / "none.exe", skip_ms_live=True
    )
    return summary["scenarios"][0]


ALL_EXCEL = load_scenarios("excel", tier="all")


@pytest.mark.parametrize("scenario", ALL_EXCEL, ids=[s["id"] for s in ALL_EXCEL])
def test_every_excel_scenario_keeps_protection_and_views(
    scenario: dict[str, Any], tmp_path: Path
) -> None:
    if not (craft.REPO_ROOT / scenario["fixture"]).is_file():
        pytest.skip("the full corpus is not in the repository")
    result = _run(scenario, tmp_path)
    assert result["workbook_markup_changes"] == []
    assert result["status"] == "PASS_HEADLESS", result


@pytest.mark.parametrize(
    ("part", "old", "new", "change"),
    [
        (BOOK, b"<workbookProtection/>", b"", "workbookProtection:[{}] -> []"),
        (SHEET1, b' zoomScaleNormal="100"', b"", "sheetView/zoomScaleNormal:100 -> None"),
        (SHEET1, b' zoomScalePageLayoutView="100"', b"", "zoomScalePageLayoutView:100 -> None"),
        (
            SHEET1,
            b'zoomScaleNormal="100"',
            b'zoomScaleNormal="100" zoomScaleSheetLayoutView="100"',
            "sheetView/zoomScaleSheetLayoutView:None -> 100",
        ),
        (SHEET1, b'zoomScale="100"', b'zoomScale="80"', "sheetView/zoomScale:100 -> 80"),
        (SHEET1, b' colorId="64"', b"", "sheetView/colorId:64 -> None"),
    ],
    ids=("protection", "normal", "page layout", "invented", "changed", "colour"),
)
def test_changed_protection_or_view_fails_the_scenario(
    part: str, old: bytes, new: bytes, change: str, tmp_path: Path, monkeypatch: Any
) -> None:
    def save_changed(_profile: Any, src: Path, dst: Path, _ops: Any) -> dict[str, Any]:
        _edited_copy(src, dst, part, old, new)
        return {"ok": True}

    fixture = str(VALIDITY.relative_to(craft.REPO_ROOT))
    scenario = {**ROUND7[2], "fixture": fixture, "verify": {}}
    assert paired_actions.workbook_markup_changes(VALIDITY, VALIDITY) == []
    monkeypatch.setattr(paired_actions, "_apply_atb_ops_and_save", save_changed)
    result = _run(scenario, tmp_path)
    assert result["xml_semantics"]["issues"] == ["workbook_markup_changed"]
    assert any(change in found for found in result["workbook_markup_changes"])


def test_an_operation_may_change_what_it_is_for(tmp_path: Path) -> None:
    changes = paired_actions.workbook_markup_changes
    unlocked = _edited_copy(VALIDITY, tmp_path / "a.xlsx", BOOK, b"<workbookProtection/>", b"")
    assert changes(VALIDITY, unlocked, [{"cmd": "ledger.protect.workbook"}]) == []
    zoomed = _edited_copy(
        VALIDITY, tmp_path / "b.xlsx", SHEET1, b'zoomScale="100"', b'zoomScale="80"'
    )
    assert changes(VALIDITY, zoomed, [{"cmd": "ledger.view.show_custom"}]) == []
    assert changes(VALIDITY, zoomed, [{"cmd": "ledger.cell.set_values"}])


# -- round 8: Page Layout, compact pivots, wrapped rows, one selected tab (#994) ----------

ROUND8 = json.loads((SCENARIOS_DIR / "excel_round8.json").read_text(encoding="utf-8"))
PIVOT4 = craft.REPO_ROOT / "tests/docs/excel/craft/openxml-sdk__5dc27e92b3e0__Pivot4.xlsx"


def test_round8_covers_page_layout_pivots_and_wrapped_rows() -> None:
    assert [s["id"] for s in ROUND8] == [
        "xl-focus-r8-01-page-layout-58616",
        "xl-focus-r8-02-pivot4-compact",
        "xl-focus-r8-03-wrap-autofit-formatkm",
        "xl-focus-r8-04-cjk-dengxian-pmingliu",
    ]
    for scenario in ROUND8:
        assert scenario in load_scenarios("excel", tier=f"focus:{scenario['topic']}")
        assert scenario in ALL_EXCEL


def _with_selected(src: Path, dst: Path, *numbers: int) -> Path:
    """``src`` with the tabs of ``sheet<number>.xml`` selected and no other."""
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(dst, "w") as zout:
        for name in zin.namelist():
            data = zin.read(name)
            if m := re.fullmatch(r"xl/worksheets/sheet(\d+)\.xml", name):
                data = data.replace(b' tabSelected="1"', b"")
                if int(m.group(1)) in numbers:
                    data = data.replace(b"<sheetView ", b'<sheetView tabSelected="1" ', 1)
            zout.writestr(name, data)
    return dst


@pytest.mark.parametrize(
    ("before", "after", "flagged"),
    [
        ((1,), (1,), False),
        ((1,), (2,), False),  # another tab became active
        ((1,), (1, 2), True),
        ((), (2, 3), True),
        ((1, 2), (1, 2), False),  # the source's own group
        ((1, 2), (1,), False),
        ((1, 2), (1, 2, 3), True),
    ],
)
def test_a_save_must_not_group_sheets(
    before: tuple[int, ...], after: tuple[int, ...], flagged: bool, tmp_path: Path
) -> None:
    src = _with_selected(PIVOT4, tmp_path / "a.xlsx", *before)
    dst = _with_selected(PIVOT4, tmp_path / "b.xlsx", *after)
    ops = [{"cmd": "ledger.view.show_custom"}]
    for changes in (
        paired_actions.workbook_markup_changes(src, dst),
        paired_actions.workbook_markup_changes(src, dst, ops),
    ):
        assert [c.split(":")[0] for c in changes] == (["tabSelected"] if flagged else [])


def test_a_workbook_with_the_default_password_is_read_from_a_copy(tmp_path: Path) -> None:
    source = craft.REPO_ROOT / ROUND8[0]["fixture"]
    before = source.read_bytes()
    assert not zipfile.is_zipfile(source)
    copy = paired_actions.without_default_password(source, tmp_path / "in" / "copy.xlsx")
    assert zipfile.is_zipfile(copy) and source.read_bytes() == before
    assert paired_actions.without_default_password(PIVOT4, tmp_path / "x.xlsx") == PIVOT4
