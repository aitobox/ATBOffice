# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Unit and integration tests for paired random edit-mode audit (``edit-mode-audit``)."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

from scripts.office_diff.asset_links import DOCS_CDN_BASE
from scripts.office_diff.edit_mode_audit import (
    discover_editable_elements,
    evaluate_edit_mode_pair,
    run_edit_mode_audit,
    sample_editable_elements,
    select_corpus_audit_files,
)
from scripts.office_diff.office_craft_diff import REPO_ROOT, build_parser


def test_stratified_sampling_reproducible_and_filters_kinds() -> None:
    elements = (
        [{"element_id": f"tb_{i}", "kind": "textbox", "locator": {}} for i in range(5)]
        + [{"element_id": f"tbl_{i}", "kind": "table_cell", "locator": {}} for i in range(5)]
        + [{"element_id": f"sh_{i}", "kind": "autoshape_text", "locator": {}} for i in range(5)]
    )
    s1 = sample_editable_elements(elements, count=4, seed=42)
    s2 = sample_editable_elements(elements, count=4, seed=42)
    assert s1 == s2
    assert len(s1) == 4
    # Stratified round-robin must cover all 3 kinds within 4 picks.
    assert {e["kind"] for e in s1} == {"textbox", "table_cell", "autoshape_text"}

    only_tb = sample_editable_elements(elements, count=3, seed=7, kinds=["textbox"])
    assert len(only_tb) == 3
    assert all(e["kind"] == "textbox" for e in only_tb)


def test_evaluate_edit_mode_pair_classifications() -> None:
    # ATB click failure must always report CLICK_FAILED.
    cf = evaluate_edit_mode_pair(
        {"click_failed": True, "identity_verified": False, "reason": "no_edit"},
        {"identity_verified": True},
        edit_parity_px=None,
        atb_jump_px=None,
        office_jump_px=None,
    )
    assert cf["severity"] == "CLICK_FAILED"

    # Office unmatched must be excluded from distortion alerts.
    unm = evaluate_edit_mode_pair(
        {"identity_verified": True},
        {"identity_verified": False, "reason": "shape_not_found"},
        edit_parity_px={"perceptual_similarity": 0.2, "layout_similarity": 0.2},
        atb_jump_px={"perceptual_similarity": 0.5, "layout_similarity": 0.5},
        office_jump_px=None,
    )
    assert unm["severity"] == "UNMATCHED"

    # Benign symmetric edit border drop (both Office and ATB drop equally) -> PASS.
    sym = evaluate_edit_mode_pair(
        {"identity_verified": True},
        {"identity_verified": True},
        edit_parity_px={"perceptual_similarity": 0.96, "layout_similarity": 0.97},
        atb_jump_px={"perceptual_similarity": 0.52, "layout_similarity": 0.97},
        office_jump_px={"perceptual_similarity": 0.53, "layout_similarity": 0.98},
    )
    assert sym["severity"] == "PASS"
    assert sym["jump_asymmetry"] == 0.01

    # Strong jump asymmetry (Office steady, ATB jumps) -> SUSPECT_BROKEN.
    broken = evaluate_edit_mode_pair(
        {"identity_verified": True},
        {"identity_verified": True},
        edit_parity_px={"perceptual_similarity": 0.90, "layout_similarity": 0.93},
        atb_jump_px={"perceptual_similarity": 0.48, "layout_similarity": 0.72},
        office_jump_px={"perceptual_similarity": 0.95, "layout_similarity": 0.97},
    )
    assert broken["severity"] == "SUSPECT_BROKEN"
    assert broken["jump_asymmetry"] == 0.47

    # Moderate asymmetry -> SUSPECT_MAJOR.
    major = evaluate_edit_mode_pair(
        {"identity_verified": True},
        {"identity_verified": True},
        edit_parity_px={"perceptual_similarity": 0.93, "layout_similarity": 0.95},
        atb_jump_px={"perceptual_similarity": 0.85, "layout_similarity": 0.95},
        office_jump_px={"perceptual_similarity": 0.94, "layout_similarity": 0.96},
    )
    assert major["severity"] == "SUSPECT_MAJOR"

    # Minor delta -> MINOR.
    minor = evaluate_edit_mode_pair(
        {"identity_verified": True},
        {"identity_verified": True},
        edit_parity_px={"perceptual_similarity": 0.90, "layout_similarity": 0.96},
        atb_jump_px={"perceptual_similarity": 0.91, "layout_similarity": 0.97},
        office_jump_px={"perceptual_similarity": 0.95, "layout_similarity": 0.98},
    )
    assert minor["severity"] == "MINOR"

    # Excel editor bounds misalignment -> SUSPECT_BROKEN.
    geom_bad = evaluate_edit_mode_pair(
        {
            "identity_verified": True,
            "cell_rect": {"x": 50, "y": 50, "width": 80, "height": 24},
            "editor_rect": {"x": 150, "y": 50, "width": 80, "height": 24},
        },
        {"identity_verified": True},
        edit_parity_px={"perceptual_similarity": 0.98, "layout_similarity": 0.99},
        atb_jump_px={"perceptual_similarity": 0.98, "layout_similarity": 0.99},
        office_jump_px={"perceptual_similarity": 0.98, "layout_similarity": 0.99},
    )
    assert geom_bad["severity"] == "SUSPECT_BROKEN"
    assert geom_bad["reason"] == "editor_bounds_misaligned"


def test_parser_supports_edit_mode_audit_subcommand() -> None:
    parser = build_parser()
    args = parser.parse_args(
        [
            "--app",
            "powerpoint",
            "edit-mode-audit",
            "--sample-files",
            "10",
            "--elements-per-file",
            "3",
            "--seed",
            "99",
            "--kinds",
            "textbox,table_cell",
            "--all-pages",
            "--skip-ms-live",
            "--top-review",
            "12",
        ]
    )
    assert args.subcommand == "edit-mode-audit"
    assert args.sample_files == 10
    assert args.elements_per_file == 3
    assert args.seed == 99
    assert args.kinds == "textbox,table_cell"
    assert args.all_pages is True
    assert args.skip_ms_live is True
    assert args.top_review == 12


def test_discover_segregates_group_child_text_and_selects_corpus() -> None:
    ppt_dir = REPO_ROOT / "tests/docs/full_corpus/powerpoint"
    if not ppt_dir.is_dir():
        return
    selected = select_corpus_audit_files("powerpoint", ppt_dir, sample_files=5, seed=123)
    assert len(selected) == 5
    assert selected == select_corpus_audit_files("powerpoint", ppt_dir, sample_files=5, seed=123)

    # Find a deck with a group shape if present and verify segregation.
    group_candidates = sorted(ppt_dir.glob("*group*.pptx"))[:10]
    for fx in group_candidates:
        try:
            inv = discover_editable_elements("powerpoint", fx)
        except Exception:
            continue
        if inv["unsupported_inventory"].get("group_child_text", 0) > 0:
            assert all(e["kind"] != "group_child_text" for e in inv["elements"])
            break


def test_edit_mode_audit_headless_smoke_and_copy_isolation(tmp_path: Path) -> None:
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    fixtures = [
        (
            "powerpoint",
            REPO_ROOT
            / "tests/docs/full_corpus/powerpoint/libreoffice__03152a8c7b79__smoketest.pptx",
        ),
        (
            "word",
            REPO_ROOT / "tests/docs/full_corpus/word/libreoffice__00829d3e2d6e__tdf67207.docx",
        ),
        (
            "excel",
            REPO_ROOT
            / "tests/docs/full_corpus/excel"
            / "libreoffice__05698d49da69__tdf145129_DefaultRowHeight_28.35pt_SavedByExcel.xlsx",
        ),
    ]
    for app, fx in fixtures:
        if not fx.is_file():
            continue
        before_hash = hashlib.sha256(fx.read_bytes()).hexdigest()
        out_md = tmp_path / f"{app}-edit-mode-audit.md"
        summary = run_edit_mode_audit(
            app,
            [fx],
            work_root=tmp_path / app,
            office_exe=tmp_path / "missing.exe",
            elements_per_file=2,
            seed=42,
            skip_ms_live=True,
            out_md=out_md,
        )
        assert hashlib.sha256(fx.read_bytes()).hexdigest() == before_hash
        assert summary["files_audited"] == 1
        assert summary["total_elements"] >= 1
        assert out_md.is_file()
        md_text = out_md.read_text(encoding="utf-8")
        assert DOCS_CDN_BASE in md_text
        item0 = summary["ranked_items"][0]
        assert item0["fixture_cdn_url"].startswith(f"{DOCS_CDN_BASE}/")
        if item0.get("two_panel_png"):
            assert Path(item0["two_panel_png"]).is_file()
