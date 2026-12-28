# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Unit and integration tests for interactive GUI CRUD verification engine."""

from __future__ import annotations

import hashlib
import os
import stat
from pathlib import Path

from scripts.office_diff.asset_links import DOCS_CDN_BASE
from scripts.office_diff.interactive_crud import (
    compute_undo_reference_map,
    discover_crud_scenario,
    evaluate_edit_mode_distortion,
    load_crud_scenarios,
    prepare_isolated_work_copy,
    run_interactive_crud,
)
from scripts.office_diff.office_craft_diff import (
    REPO_ROOT,
    build_parser,
    compute_shippability_verdict,
)
from scripts.office_diff.round_ledger import compute_round_delta, format_round_delta_markdown


def test_crud_scenario_libraries_valid_and_isolated_from_paired_loader() -> None:
    from scripts.office_diff.paired_actions import load_scenarios

    for app in ("word", "excel", "powerpoint"):
        crud = load_crud_scenarios(app, tier="core")
        assert len(crud) >= 3
        for sc in crud:
            fixture = REPO_ROOT / sc["fixture"]
            if (REPO_ROOT / "tests" / "docs" / "full_corpus" / app).is_dir():
                assert fixture.is_file(), f"Missing fixture for {sc['id']}: {fixture}"
        # Existing paired_actions loader must remain completely unaffected.
        paired = load_scenarios(app, tier="all")
        assert paired


def test_prepare_isolated_work_copy_never_mutates_readonly_source(tmp_path: Path) -> None:
    src = tmp_path / "sample.pptx"
    payload = b"original-bytes-immutable"
    src.write_bytes(payload)
    orig_hash = hashlib.sha256(payload).hexdigest()
    orig_mode = src.stat().st_mode
    src.chmod(stat.S_IRUSR)
    try:
        source_snap, atb_copy, office_copy = prepare_isolated_work_copy(src, tmp_path / "sc")
        assert source_snap.is_file() and atb_copy.is_file() and office_copy.is_file()
        # Copies must be writable even when source is read-only.
        atb_copy.write_bytes(b"atb-mutated")
        office_copy.write_bytes(b"office-mutated")
        assert hashlib.sha256(src.read_bytes()).hexdigest() == orig_hash
    finally:
        src.chmod(orig_mode | stat.S_IWUSR)


def test_compute_undo_reference_map_tracks_undo_and_redo() -> None:
    steps = [
        {"step_id": "s1", "op": "click_edit_shape"},
        {"step_id": "s2", "op": "update_shape_text"},
        {"step_id": "s3", "op": "add_textbox"},
        {"step_id": "s4", "op": "delete_shape"},
        {"step_id": "s5", "op": "undo"},
        {"step_id": "s6", "op": "undo"},
        {"step_id": "s7", "op": "redo"},
        {"step_id": "s8", "op": "undo"},
        {"step_id": "s9", "op": "undo"},
    ]
    ref_map = compute_undo_reference_map(steps)
    assert ref_map == {5: 3, 6: 2, 7: 3, 8: 2, 9: 0}


def test_evaluate_edit_mode_distortion_pixel_and_geometry() -> None:
    not_entered = evaluate_edit_mode_distortion({"edit_mode_entered": False}, None)
    assert not_entered["distorted"] is True
    assert not_entered["reason"] == "edit_mode_not_entered"

    clean_px = evaluate_edit_mode_distortion(
        {"edit_mode_entered": True, "edit_mode_check_kind": "pixel_crop"},
        {"ok": True, "perceptual_similarity": 0.96, "layout_similarity": 0.97},
    )
    assert clean_px["distorted"] is False

    bad_px = evaluate_edit_mode_distortion(
        {"edit_mode_entered": True, "edit_mode_check_kind": "pixel_crop"},
        {"ok": True, "perceptual_similarity": 0.82, "layout_similarity": 0.85},
    )
    assert bad_px["distorted"] is True
    assert bad_px["reason"] == "EDIT_MODE_DISTORTION"

    ok_geom = evaluate_edit_mode_distortion(
        {
            "edit_mode_entered": True,
            "edit_mode_check_kind": "geometry_bounds",
            "cell_rect": {"x": 100, "y": 50, "width": 80, "height": 22},
            "editor_rect": {"x": 102, "y": 51, "width": 120, "height": 22},
        },
        None,
    )
    assert ok_geom["distorted"] is False

    bad_geom = evaluate_edit_mode_distortion(
        {
            "edit_mode_entered": True,
            "edit_mode_check_kind": "geometry_bounds",
            "cell_rect": {"x": 100, "y": 50, "width": 80, "height": 22},
            "editor_rect": {"x": 200, "y": 50, "width": 80, "height": 22},
        },
        None,
    )
    assert bad_geom["distorted"] is True
    assert bad_geom["reason"] == "editor_bounds_misaligned"


def test_discover_crud_scenario_for_all_three_apps() -> None:
    fixtures = {
        "powerpoint": REPO_ROOT
        / "tests/docs/full_corpus/powerpoint/libreoffice__03152a8c7b79__smoketest.pptx",
        "word": REPO_ROOT / "tests/docs/full_corpus/word/libreoffice__00829d3e2d6e__tdf67207.docx",
        "excel": REPO_ROOT
        / "tests/docs/full_corpus/excel"
        / "libreoffice__05698d49da69__tdf145129_DefaultRowHeight_28.35pt_SavedByExcel.xlsx",
    }
    for app, fx in fixtures.items():
        if not fx.is_file():
            continue
        sc = discover_crud_scenario(app, fx)
        assert sc["tier"] == "focus:auto_probe"
        assert len(sc["steps"]) >= 4
        assert any(s["op"].startswith("click_edit_") for s in sc["steps"])
        assert any(s["op"] == "undo" for s in sc["steps"])


def test_gate6_shippability_verdict_and_round_delta_backcompat() -> None:
    verdict_ok, reasons_ok = compute_shippability_verdict("powerpoint", 0, 99.0, 0, 0, 0, 0, 0)
    assert verdict_ok == "SHIPPABLE"
    assert reasons_ok == []

    verdict_bad, reasons_bad = compute_shippability_verdict("powerpoint", 0, 99.0, 0, 0, 0, 2, 1)
    assert verdict_bad == "NOT SHIPPABLE"
    assert any("interactive CRUD step failure" in r for r in reasons_bad)
    assert any("edit-mode distortion" in r for r in reasons_bad)

    prev = {
        "ui_parity": {"score_pct": 95.0, "p0_blockers": []},
        "corpus": {"critical_drop_files": 0},
    }
    curr = {
        "ui_parity": {"score_pct": 96.0, "p0_blockers": []},
        "corpus": {"critical_drop_files": 0},
        "interactive_crud": {"passed": 3, "total": 3, "edit_mode_distortions": 0},
    }
    delta = compute_round_delta(curr, prev)
    assert delta["metrics"]["crud_passed"]["delta"] == 3
    assert delta["metrics"]["crud_total"]["delta"] == 3
    assert delta["metrics"]["edit_mode_distortions"]["delta"] == 0
    md = format_round_delta_markdown("R14", delta)
    assert "`crud_passed`" in md


def test_parser_supports_interactive_crud_subcommand() -> None:
    parser = build_parser()
    args = parser.parse_args(
        [
            "--app",
            "powerpoint",
            "interactive-crud",
            "--file",
            "tests/docs/full_corpus/powerpoint/libreoffice__03152a8c7b79__smoketest.pptx",
            "--probe-limit",
            "2",
            "--skip-ms-live",
        ]
    )
    assert args.subcommand == "interactive-crud"
    assert args.probe_limit == 2
    assert args.skip_ms_live is True


def test_interactive_crud_headless_smoke_preserves_source_and_emits_cdn(tmp_path: Path) -> None:
    if os.environ.get("QT_QPA_PLATFORM") != "offscreen":
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
    fx = REPO_ROOT / "tests/docs/full_corpus/powerpoint/libreoffice__03152a8c7b79__smoketest.pptx"
    if not fx.is_file():
        return
    before_hash = hashlib.sha256(fx.read_bytes()).hexdigest()
    sc = load_crud_scenarios("powerpoint", scenario_id="ppt-crud-01-textbox-edit-mode-and-crud")
    summary = run_interactive_crud(
        "powerpoint",
        sc,
        work_root=tmp_path,
        office_exe=tmp_path / "missing.exe",
        skip_ms_live=True,
        skip_reload=True,
    )
    assert hashlib.sha256(fx.read_bytes()).hexdigest() == before_hash
    assert summary["status"] == "EXECUTED"
    assert summary["total"] == 1
    sc_rec = summary["scenarios"][0]
    assert sc_rec["fixture_cdn_url"] == (
        f"{DOCS_CDN_BASE}/full_corpus/powerpoint/libreoffice__03152a8c7b79__smoketest.pptx"
    )
    assert len(sc_rec["steps"]) == 7
    assert (tmp_path / "interactive_crud" / "interactive_crud_summary.json").is_file()
