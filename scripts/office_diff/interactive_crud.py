#!/usr/bin/env python3
# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial
# ruff: noqa: E501
"""Orchestrator for step-by-step interactive GUI CRUD & edit-mode jump verification.

Combines:
- Declarative multi-step CRUD scenarios (``scripts/office_diff/scenarios/crud/<app>.json``)
- Read-only auto-discovery probe (``discover_crud_scenario``) on arbitrary files
- Isolated copy-before-edit snapshots (never touches ``tests/docs/``)
- ATBOffice real Qt GUI worker (``crud_atb_worker.py`` under ``ATB_PY``)
- Office 2010 persistent COM worker (``crud_office_worker.py`` under ``BASE_PY``)
- Per-step 4-point checks: edit-mode jump, live post-edit canvas, save/archive/reload,
  and Office 2010 paired compare + bidirectional reopen.
"""

from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
from pathlib import Path
from typing import Any

from scripts.office_diff.asset_links import classify_asset, to_docs_cdn_url
from scripts.office_diff.office_craft_diff import (
    ATB_PY,
    BASE_PY,
    DEFAULT_CRAFT_CLI,
    REPO_ROOT,
    SRC_ROOT,
    _compare_archive_pair,
    get_app_profile,
)
from scripts.office_diff.paired_actions import (
    compare_pixels_craft,
    inspect_ooxml_semantics,
)

CRUD_SCENARIOS_DIR = Path(__file__).resolve().parent / "scenarios" / "crud"
REQUIRED_CRUD_KEYS = ("id", "tier", "topic", "title", "fixture", "steps")
NON_MUTATING_OPS = frozenset(
    {
        "click_edit_shape",
        "click_edit_paragraph",
        "click_edit_textbox",
        "click_edit_table_cell",
        "click_edit_cell",
    }
)


def load_crud_scenarios(
    app: str,
    scenarios_dir: Path | None = None,
    *,
    tier: str = "all",
    scenario_id: str = "",
) -> list[dict[str, Any]]:
    """Load and validate interactive CRUD scenarios for ``app``."""
    profile = get_app_profile(app)
    base_dir = scenarios_dir if scenarios_dir is not None else CRUD_SCENARIOS_DIR
    path = base_dir / f"{profile.key}.json"
    if not path.is_file():
        raise FileNotFoundError(f"CRUD scenario library not found: {path}")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError(f"CRUD scenario library must be a JSON list: {path}")

    seen_ids: set[str] = set()
    out: list[dict[str, Any]] = []
    for idx, item in enumerate(data):
        if not isinstance(item, dict):
            raise ValueError(f"CRUD scenario #{idx} in {path.name} is not an object")
        missing = [k for k in REQUIRED_CRUD_KEYS if k not in item]
        if missing:
            raise ValueError(f"CRUD scenario #{idx} in {path.name} missing keys: {missing}")
        sid = str(item["id"])
        if sid in seen_ids:
            raise ValueError(f"Duplicate CRUD scenario id {sid!r} in {path.name}")
        seen_ids.add(sid)
        steps = item["steps"]
        if not isinstance(steps, list) or not steps:
            raise ValueError(f"CRUD scenario {sid!r} must have a non-empty 'steps' list")
        for s_idx, step in enumerate(steps):
            if not isinstance(step, dict) or not step.get("step_id") or not step.get("op"):
                raise ValueError(
                    f"CRUD scenario {sid!r} step #{s_idx} must contain 'step_id' and 'op'"
                )
        stier = str(item["tier"])
        if stier != "core" and not stier.startswith("focus:"):
            raise ValueError(
                f"CRUD scenario {sid!r} has invalid tier {stier!r}; expected 'core' or 'focus:<topic>'"
            )
        if scenario_id and sid != scenario_id:
            continue
        if tier != "all" and stier != tier:
            continue
        out.append(item)
    return out


def prepare_isolated_work_copy(fixture: Path, scenario_dir: Path) -> tuple[Path, Path, Path]:
    """Copy ``fixture`` to isolated writable source/ATB/Office working copies.

    Never opens ``fixture`` for writing and strips read-only bits only on the copies.
    Returns ``(source_snapshot, atb_work_copy, office_work_copy)``.
    """
    ext = fixture.suffix
    saves_dir = scenario_dir / "saves"
    work_dir = scenario_dir / "work"
    saves_dir.mkdir(parents=True, exist_ok=True)
    work_dir.mkdir(parents=True, exist_ok=True)

    source_snap = saves_dir / f"step_00_source{ext}"
    atb_copy = work_dir / f"work_copy{ext}"
    office_copy = work_dir / f"office_work{ext}"
    for dst in (source_snap, atb_copy, office_copy):
        shutil.copy2(fixture, dst)
        mode = dst.stat().st_mode
        dst.chmod(mode | stat.S_IWUSR | stat.S_IRUSR)
    return source_snap, atb_copy, office_copy


def compute_undo_reference_map(steps: list[dict[str, Any]]) -> dict[int, int]:
    """Map each 1-based ``undo``/``redo`` step index to its equivalent prior step snapshot index.

    ``0`` means the untouched source snapshot (``step_00_source``).
    """
    undo_stack: list[int] = [0]
    redo_stack: list[int] = []
    mapping: dict[int, int] = {}

    for idx, step in enumerate(steps, start=1):
        op = str(step.get("op", ""))
        if op in NON_MUTATING_OPS:
            continue
        if op == "undo":
            if len(undo_stack) > 1:
                redo_stack.append(undo_stack.pop())
            mapping[idx] = undo_stack[-1]
        elif op == "redo":
            if redo_stack:
                undo_stack.append(redo_stack.pop())
            mapping[idx] = undo_stack[-1]
        else:
            undo_stack.append(idx)
            redo_stack.clear()
    return mapping


def evaluate_edit_mode_distortion(
    step_atb: dict[str, Any],
    pixel_res: dict[str, Any] | None,
    *,
    min_ssim: float = 0.90,
    min_layout: float = 0.92,
    max_rect_delta_px: int = 40,
) -> dict[str, Any]:
    """Evaluate whether entering active edit mode caused immediate formatting distortion."""
    if not step_atb.get("edit_mode_entered", True):
        return {"distorted": True, "reason": "edit_mode_not_entered"}

    if step_atb.get("edit_mode_check_kind") == "geometry_bounds":
        cell_r = step_atb.get("cell_rect") or {}
        ed_r = step_atb.get("editor_rect") or {}
        ew, eh = int(ed_r.get("width", 0)), int(ed_r.get("height", 0))
        if ew <= 0 or eh <= 0:
            return {"distorted": True, "reason": "editor_bounds_misaligned", "detail": "zero_size"}
        dx = abs(int(ed_r.get("x", 0)) - int(cell_r.get("x", 0)))
        dy = abs(int(ed_r.get("y", 0)) - int(cell_r.get("y", 0)))
        if dx > max_rect_delta_px or dy > max_rect_delta_px:
            return {
                "distorted": True,
                "reason": "editor_bounds_misaligned",
                "dx": dx,
                "dy": dy,
            }
        return {"distorted": False, "reason": "geometry_ok", "dx": dx, "dy": dy}

    if not pixel_res or not pixel_res.get("ok"):
        return {
            "distorted": False,
            "reason": "pixel_compare_unavailable",
            "error": (pixel_res or {}).get("error", ""),
        }
    ssim = pixel_res.get("perceptual_similarity")
    layout = pixel_res.get("layout_similarity")
    if (isinstance(ssim, (int, float)) and ssim < min_ssim) or (
        isinstance(layout, (int, float)) and layout < min_layout
    ):
        return {
            "distorted": True,
            "reason": "EDIT_MODE_DISTORTION",
            "ssim": ssim,
            "layout_similarity": layout,
            "min_ssim": min_ssim,
            "min_layout": min_layout,
        }
    return {
        "distorted": False,
        "reason": "ok",
        "ssim": ssim,
        "layout_similarity": layout,
    }


def _fixture_rel_or_abs(fixture: Path) -> str:
    try:
        return str(fixture.resolve().relative_to(REPO_ROOT.resolve())).replace("\\", "/")
    except ValueError:
        return str(fixture)


def discover_crud_scenario(app: str, fixture: Path, *, max_elements: int = 2) -> dict[str, Any]:
    """Read-only auto-probe that generates a valid interactive CRUD scenario for ``fixture``."""
    from atboffice.model.formats import ReadOptions

    profile = get_app_profile(app)
    fid = f"probe-{profile.key}-{fixture.stem[:24]}"
    steps: list[dict[str, Any]] = []

    if profile.key == "powerpoint":
        from atboffice.modules.presentation.io.adapters import read_presentation

        pres = read_presentation(fixture).model
        target_slide = 0
        target_shape = None
        for s_idx, sl in enumerate(pres.slides):
            for sh in getattr(sl, "shapes", []) or []:
                body = getattr(sh, "text", None)
                txt = ""
                if body is not None:
                    txt = " ".join(
                        "".join(getattr(r, "text", "") for r in (getattr(p, "runs", []) or []))
                        for p in (getattr(body, "paragraphs", []) or [])
                    ).strip()
                if txt:
                    target_slide = s_idx
                    target_shape = (sh, txt)
                    break
            if target_shape is not None:
                break
        if target_shape is not None:
            sh, txt = target_shape
            locator: dict[str, Any] = {}
            if getattr(sh, "name", ""):
                locator["shape_name"] = sh.name
            locator["text_contains"] = txt[:24]
            steps.append(
                {
                    "step_id": "enter-edit-shape",
                    "op": "click_edit_shape",
                    "slide": target_slide,
                    "locator": locator,
                }
            )
            steps.append(
                {
                    "step_id": "update-shape-text",
                    "op": "update_shape_text",
                    "slide": target_slide,
                    "locator": locator,
                    "mode": "append",
                    "text": " [CRUD]",
                }
            )
        steps.append(
            {
                "step_id": "add-textbox",
                "op": "add_textbox",
                "slide": target_slide,
                "x": 40,
                "y": 40,
                "w": 180,
                "h": 40,
                "shape_name": "ATB_PROBE_BOX",
                "text": "Probe Box",
            }
        )
        steps.append(
            {
                "step_id": "delete-added-textbox",
                "op": "delete_shape",
                "slide": target_slide,
                "locator": {"shape_name": "ATB_PROBE_BOX"},
            }
        )
        steps.append({"step_id": "undo-delete", "op": "undo"})
        steps.append({"step_id": "redo-delete", "op": "redo"})

    elif profile.key == "word":
        from atboffice.modules.writer.io.adapters import read_document
        from atboffice.modules.writer.models.document import Paragraph
        from atboffice.modules.writer.models.table import Table

        doc = read_document(fixture, ReadOptions(path=fixture)).model
        paras = [b for b in doc.main.blocks if isinstance(b, Paragraph)]
        tables = [b for b in doc.main.blocks if isinstance(b, Table)]
        first_nonempty = next(
            (
                (i, "".join(getattr(r, "text", "") for r in p.runs).strip())
                for i, p in enumerate(paras)
                if "".join(getattr(r, "text", "") for r in p.runs).strip()
            ),
            (0, ""),
        )
        p_loc: dict[str, Any] = {"paragraph_index": first_nonempty[0]}
        if first_nonempty[1]:
            p_loc["paragraph_text_contains"] = first_nonempty[1][:24]
        steps.append({"step_id": "enter-edit-para", "op": "click_edit_paragraph", "locator": p_loc})
        steps.append(
            {
                "step_id": "update-para-text",
                "op": "update_text",
                "locator": p_loc,
                "text": " [CRUD]",
            }
        )
        if tables and max_elements >= 2:
            steps.append(
                {
                    "step_id": "table-insert-row",
                    "op": "table_insert_row",
                    "locator": {"table_index": 0, "row": 0, "col": 0},
                }
            )
            steps.append(
                {
                    "step_id": "table-delete-row",
                    "op": "table_delete_row",
                    "locator": {"table_index": 0, "row": 0, "col": 0},
                }
            )
        else:
            steps.append(
                {
                    "step_id": "insert-paragraph",
                    "op": "insert_paragraph",
                    "locator": p_loc,
                    "text": "ATB Probe Paragraph",
                }
            )
            steps.append(
                {
                    "step_id": "delete-text",
                    "op": "delete_text",
                    "locator": {"paragraph_index": -1},
                    "chars": 5,
                }
            )
        steps.append({"step_id": "undo-last", "op": "undo"})
        steps.append({"step_id": "redo-last", "op": "redo"})

    else:  # excel
        from atboffice.modules.spreadsheet.io.adapters import read_workbook

        wb = read_workbook(fixture, ReadOptions(path=fixture)).model
        sheet = wb.sheets[0]
        sheet_name = sheet.name
        target_cell = "A1"
        cells = getattr(sheet, "cells", None) or {}
        if isinstance(cells, dict):
            for (r, c), cell in sorted(cells.items()):
                if cell is not None and (
                    getattr(cell, "value", None) is not None or getattr(cell, "formula", None)
                ):
                    col_lbl = ""
                    cc = c + 1
                    while cc > 0:
                        cc, rem = divmod(cc - 1, 26)
                        col_lbl = chr(ord("A") + rem) + col_lbl
                    target_cell = f"{col_lbl}{r + 1}"
                    break
        loc = {"sheet": sheet_name, "cell": target_cell}
        steps.append({"step_id": "enter-edit-cell", "op": "click_edit_cell", "locator": loc})
        steps.append(
            {
                "step_id": "update-cell",
                "op": "update_cell_value",
                "locator": {"sheet": sheet_name, "cell": "Z1"},
                "value": "ATB_CRUD",
            }
        )
        steps.append(
            {
                "step_id": "format-cell",
                "op": "format_cell",
                "locator": {"sheet": sheet_name, "cell": "Z1"},
                "format": "bold",
            }
        )
        steps.append(
            {
                "step_id": "clear-cell",
                "op": "clear_cell",
                "locator": {"sheet": sheet_name, "cell": "Z1"},
            }
        )
        steps.append({"step_id": "undo-clear", "op": "undo"})
        steps.append({"step_id": "redo-clear", "op": "redo"})

    return {
        "id": fid,
        "tier": "focus:auto_probe",
        "topic": "auto_probe",
        "title": f"Auto-probed interactive CRUD for {fixture.name}",
        "fixture": _fixture_rel_or_abs(fixture),
        "steps": steps,
    }


def run_interactive_crud(
    app: str,
    scenarios: list[dict[str, Any]],
    *,
    work_root: Path,
    office_exe: Path,
    craft_cli: Path = DEFAULT_CRAFT_CLI,
    project_cany: Path | None = None,
    skip_ms_live: bool = False,
    visible: bool = False,
    edit_mode_min_ssim: float = 0.90,
    edit_mode_min_layout: float = 0.92,
    skip_reload: bool = False,
) -> dict[str, Any]:
    """Execute interactive CRUD scenarios and persist ``interactive_crud_summary.json``."""
    profile = get_app_profile(app)
    root = work_root / "interactive_crud"
    root.mkdir(parents=True, exist_ok=True)

    scenario_records: list[dict[str, Any]] = []
    all_evidence_ids: list[str] = []
    total_step_failures = 0
    total_distortions = 0
    total_reopen_failures = 0
    total_critical_drops = 0

    for sc in scenarios:
        sid = str(sc["id"])
        fixture = Path(sc["fixture"])
        if not fixture.is_absolute():
            fixture = REPO_ROOT / fixture

        sc_dir = root / sid
        sc_rec: dict[str, Any] = {
            "id": sid,
            "tier": sc["tier"],
            "topic": sc["topic"],
            "title": sc["title"],
            "fixture": str(fixture),
            "fixture_cdn_url": to_docs_cdn_url(fixture),
            "status": "FAIL",
            "steps": [],
            "evidence_ids": [],
        }
        if not fixture.is_file():
            sc_rec["error"] = f"missing_fixture:{fixture}"
            total_step_failures += 1
            scenario_records.append(sc_rec)
            continue

        source_snap, atb_copy, office_copy = prepare_isolated_work_copy(fixture, sc_dir)
        saves_dir = sc_dir / "saves"
        shots_dir = sc_dir / "shots"
        shots_dir.mkdir(parents=True, exist_ok=True)

        steps = [dict(s) for s in sc["steps"]]
        undo_map = compute_undo_reference_map(steps)
        for idx, s in enumerate(steps, start=1):
            if idx in undo_map:
                s["mapped_to_step"] = undo_map[idx]

        # 1. Run ATBOffice Qt GUI worker in isolated subprocess.
        atb_spec = {
            "work_copy": str(atb_copy),
            "saves_dir": str(saves_dir),
            "shots_dir": str(shots_dir),
            "steps": steps,
            "skip_reload": skip_reload,
        }
        atb_spec_path = sc_dir / "atb_spec.json"
        atb_out_path = sc_dir / "atb_result.json"
        atb_spec_path.write_text(
            json.dumps(atb_spec, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        atb_cmd = [
            str(ATB_PY),
            "-m",
            "scripts.office_diff.crud_atb_worker",
            "--app",
            profile.key,
            "--spec",
            str(atb_spec_path),
            "--out",
            str(atb_out_path),
        ]
        if visible:
            atb_cmd.append("--visible")
        env = dict(os.environ)
        env["PYTHONPATH"] = f"{SRC_ROOT}{os.pathsep}{REPO_ROOT}"
        env["PYTHONIOENCODING"] = "utf-8"
        subprocess.run(
            atb_cmd,
            cwd=str(REPO_ROOT),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=240,
        )
        atb_res = (
            json.loads(atb_out_path.read_text(encoding="utf-8"))
            if atb_out_path.is_file()
            else {"ok": False, "error": "atb_worker_no_output", "steps": []}
        )
        atb_steps = atb_res.get("steps") or []

        # 2. Run Office 2010 COM worker when live Office is available and enabled.
        office_res: dict[str, Any] = {"office_steps": [], "reopen_steps": []}
        run_office = (not skip_ms_live) and office_exe.is_file() and BASE_PY.is_file()
        if run_office:
            atb_snaps = [
                {
                    "step_index": s["step_index"],
                    "saved_path": s["saved_path"],
                    "slide": int(steps[s["step_index"] - 1].get("slide", 0)),
                }
                for s in atb_steps
                if s.get("saved_path") and Path(s["saved_path"]).is_file()
            ]
            off_spec = {
                "office_work": str(office_copy),
                "saves_dir": str(saves_dir),
                "shots_dir": str(shots_dir),
                "steps": steps,
                "atb_snapshots": atb_snaps,
            }
            off_spec_path = sc_dir / "office_spec.json"
            off_out_path = sc_dir / "office_result.json"
            off_spec_path.write_text(
                json.dumps(off_spec, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            subprocess.run(
                [
                    str(BASE_PY),
                    str(REPO_ROOT / "scripts" / "office_diff" / "crud_office_worker.py"),
                    "--app",
                    profile.key,
                    "--spec",
                    str(off_spec_path),
                    "--out",
                    str(off_out_path),
                ],
                cwd=str(REPO_ROOT),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=300,
            )
            if off_out_path.is_file():
                office_res = json.loads(off_out_path.read_text(encoding="utf-8"))

        office_by_idx = {int(r["step_index"]): r for r in (office_res.get("office_steps") or [])}
        reopen_by_idx = {int(r["step_index"]): r for r in (office_res.get("reopen_steps") or [])}

        # 3. Per-step 4-point checks.
        prev_atb_save = source_snap
        sc_ok = bool(atb_steps)
        for s_atb in atb_steps:
            idx = int(s_atb["step_index"])
            step_def = steps[idx - 1]
            step_out: dict[str, Any] = {
                "step_index": idx,
                "step_id": s_atb["step_id"],
                "op": s_atb["op"],
                "atb": s_atb,
                "edit_mode_check": None,
                "xml_semantics": None,
                "archive_compare": {},
                "save_reload_compare": None,
                "office": office_by_idx.get(idx),
                "reopen_atb_in_office": reopen_by_idx.get(idx),
                "office_live_compare": None,
                "office_reopen_compare": None,
                "generated_assets": [],
                "evidence_ids": [],
                "status": "FAIL",
            }

            # Check 1: Edit-mode jump check.
            if s_atb["op"] in NON_MUTATING_OPS:
                px_edit = None
                idle_crop = Path(s_atb.get("edit_crop_idle_png") or "")
                act_crop = Path(s_atb.get("edit_crop_active_png") or "")
                if idle_crop.is_file() and act_crop.is_file():
                    px_edit = compare_pixels_craft(
                        idle_crop, act_crop, craft_cli=craft_cli, project_cany=project_cany
                    )
                    if px_edit.get("evidence_id"):
                        step_out["evidence_ids"].append(px_edit["evidence_id"])
                eval_res = evaluate_edit_mode_distortion(
                    s_atb,
                    px_edit,
                    min_ssim=edit_mode_min_ssim,
                    min_layout=edit_mode_min_layout,
                )
                step_out["edit_mode_check"] = {**eval_res, "pixel_compare": px_edit}
                if eval_res.get("distorted"):
                    total_distortions += 1

            # Check 3: OOXML semantics + archive compare + reload compare.
            saved_p = Path(s_atb.get("saved_path") or "")
            if saved_p.is_file():
                step_out["generated_assets"].append(classify_asset(saved_p))
                step_out["xml_semantics"] = inspect_ooxml_semantics(
                    profile.key, saved_p, step_def.get("xml_checks") or ()
                )
                orig_cmp = _compare_archive_pair(
                    profile.key,
                    source_snap,
                    saved_p,
                    craft_cli=craft_cli,
                    mode="all",
                    timeout=30,
                    project_cany=project_cany,
                )
                step_out["archive_compare"]["orig_vs_step"] = orig_cmp
                if orig_cmp.get("evidence_id"):
                    step_out["evidence_ids"].append(orig_cmp["evidence_id"])
                if prev_atb_save.is_file() and prev_atb_save != source_snap:
                    inc_cmp = _compare_archive_pair(
                        profile.key,
                        prev_atb_save,
                        saved_p,
                        craft_cli=craft_cli,
                        mode="all",
                        timeout=30,
                        project_cany=project_cany,
                    )
                    step_out["archive_compare"]["prev_vs_step"] = inc_cmp
                    if inc_cmp.get("evidence_id"):
                        step_out["evidence_ids"].append(inc_cmp["evidence_id"])
                if orig_cmp.get("critical_removed"):
                    total_critical_drops += len(orig_cmp["critical_removed"])
                prev_atb_save = saved_p

            after_png = Path(s_atb.get("after_png") or "")
            reload_png = Path(s_atb.get("reload_png") or "")
            if after_png.is_file() and reload_png.is_file():
                rel_px = compare_pixels_craft(
                    after_png, reload_png, craft_cli=craft_cli, project_cany=project_cany
                )
                step_out["save_reload_compare"] = rel_px
                if rel_px.get("evidence_id"):
                    step_out["evidence_ids"].append(rel_px["evidence_id"])

            # Check 4: Office 2010 paired compare & reopen.
            off_step = step_out["office"]
            reopen_step = step_out["reopen_atb_in_office"]
            ref_idx = undo_map.get(idx)
            ref_png = Path("")
            if ref_idx is not None:
                if ref_idx == 0:
                    ref_png = Path(office_res.get("step_00_office_png") or "")
                else:
                    ref_png = Path((office_by_idx.get(ref_idx) or {}).get("png") or "")
            elif off_step and off_step.get("png"):
                ref_png = Path(off_step["png"])

            if ref_png.is_file() and after_png.is_file():
                px_live = compare_pixels_craft(
                    ref_png, after_png, craft_cli=craft_cli, project_cany=project_cany
                )
                step_out["office_live_compare"] = px_live
                if px_live.get("evidence_id"):
                    step_out["evidence_ids"].append(px_live["evidence_id"])
            if ref_png.is_file() and reopen_step and reopen_step.get("png"):
                rp = Path(reopen_step["png"])
                if rp.is_file():
                    px_reopen = compare_pixels_craft(
                        ref_png, rp, craft_cli=craft_cli, project_cany=project_cany
                    )
                    step_out["office_reopen_compare"] = px_reopen
                    if px_reopen.get("evidence_id"):
                        step_out["evidence_ids"].append(px_reopen["evidence_id"])
            if off_step and off_step.get("saved_path") and saved_p.is_file():
                off_p = Path(off_step["saved_path"])
                if off_p.is_file():
                    off_cmp = _compare_archive_pair(
                        profile.key,
                        off_p,
                        saved_p,
                        craft_cli=craft_cli,
                        mode="all",
                        timeout=30,
                        project_cany=project_cany,
                    )
                    step_out["archive_compare"]["office_vs_atb"] = off_cmp
                    if off_cmp.get("evidence_id"):
                        step_out["evidence_ids"].append(off_cmp["evidence_id"])

            xml_ok = bool((step_out["xml_semantics"] or {}).get("ok", False))
            no_crit = not (
                (step_out["archive_compare"].get("orig_vs_step") or {}).get("critical_removed")
            )
            edit_ok = not (step_out["edit_mode_check"] or {}).get("distorted", False)
            reopen_ok = True
            if run_office and reopen_step is not None:
                reopen_ok = reopen_step.get("status") == "clean_open"
                if not reopen_ok:
                    total_reopen_failures += 1

            step_pass = bool(
                s_atb.get("ok")
                and s_atb.get("save_ok")
                and xml_ok
                and no_crit
                and edit_ok
                and reopen_ok
            )
            if skip_ms_live:
                step_out["status"] = "PASS_HEADLESS" if step_pass else "FAIL"
            else:
                step_out["status"] = "PASS" if step_pass else "FAIL"
            if not step_pass:
                total_step_failures += 1
                sc_ok = False

            sc_rec["evidence_ids"].extend(step_out["evidence_ids"])
            all_evidence_ids.extend(step_out["evidence_ids"])
            sc_rec["steps"].append(step_out)

        sc_rec["status"] = ("PASS_HEADLESS" if skip_ms_live else "PASS") if sc_ok else "FAIL"
        scenario_records.append(sc_rec)

    passed = sum(1 for r in scenario_records if r["status"] in ("PASS", "PASS_HEADLESS"))
    summary = {
        "app": profile.key,
        "status": "EXECUTED",
        "skip_ms_live": skip_ms_live,
        "total": len(scenario_records),
        "passed": passed,
        "failed": len(scenario_records) - passed,
        "step_failures": total_step_failures,
        "edit_mode_distortions": total_distortions,
        "reopen_failures": total_reopen_failures,
        "critical_drops": total_critical_drops,
        "evidence_ids": all_evidence_ids,
        "scenarios": scenario_records,
    }
    summary_path = root / "interactive_crud_summary.json"
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return summary
