#!/usr/bin/env python3
# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial
# ruff: noqa: E501
"""Paired random edit-mode audit orchestrator for ``atb-office-anything-diff``.

Discovers editable elements in isolated copies of real Office documents, performs
reproducible stratified random sampling (``--seed``), drives MS Office 2010 FIRST
and ATBOffice SECOND with strict post-entry identity verification so BOTH sides
edit the exact same element, computes jump asymmetry and edit-mode parity via
``craft-anything-cli web-pixels-compare --common-area``, composes labeled 4-panel
contact sheets (2-panel via Qt in ``--skip-ms-live`` mode), and writes JSON +
Markdown audit reports with CDN links for ``tests/docs/`` fixtures.
"""

from __future__ import annotations

import hashlib
import json
import os
import random
import re
import shutil
import stat
import subprocess
from collections import Counter, defaultdict
from collections.abc import Collection
from pathlib import Path
from typing import Any

from scripts.office_diff.asset_links import format_doc_markdown_link, to_docs_cdn_url
from scripts.office_diff.office_craft_diff import (
    ATB_PY,
    BASE_PY,
    DEFAULT_CRAFT_CLI,
    REPO_ROOT,
    SRC_ROOT,
    get_app_profile,
)
from scripts.office_diff.paired_actions import compare_pixels_craft

SEVERITY_ORDER: dict[str, int] = {
    "CLICK_FAILED": 0,
    "SUSPECT_BROKEN": 1,
    "SUSPECT_MAJOR": 2,
    "MINOR": 3,
    "PASS": 4,
    "UNMATCHED": 5,
}

_CORPUS_FEATURE_HINTS: dict[str, tuple[str, ...]] = {
    "powerpoint": (
        "text",
        "table",
        "vert",
        "rot",
        "font",
        "shape",
        "group",
        "placeholder",
        "style",
    ),
    "excel": ("merge", "wrap", "formula", "format", "style", "font", "height", "align", "table"),
    "word": ("textbox", "frame", "table", "header", "footer", "style", "font", "align", "vert"),
}


def _slugify(name: str, max_len: int = 40) -> str:
    clean = re.sub(r"[^A-Za-z0-9_.-]+", "_", name).strip("_")
    h = hashlib.sha1(name.encode("utf-8", errors="ignore")).hexdigest()[:6]
    return f"{clean[: max_len - 7]}_{h}" if len(clean) > max_len else f"{clean}_{h}"


def _a1_from_rc(row: int, col: int) -> str:
    c = col + 1
    letters = ""
    while c > 0:
        c, rem = divmod(c - 1, 26)
        letters = chr(ord("A") + rem) + letters
    return f"{letters}{row + 1}"


def _prepare_copies(fixture: Path, file_dir: Path) -> tuple[Path, Path]:
    """Copy ``fixture`` into isolated writable ATB and Office working copies."""
    work_dir = file_dir / "work"
    work_dir.mkdir(parents=True, exist_ok=True)
    ext = fixture.suffix
    atb_copy = work_dir / f"atb_copy{ext}"
    office_copy = work_dir / f"office_copy{ext}"
    for dst in (atb_copy, office_copy):
        shutil.copy2(fixture, dst)
        dst.chmod(dst.stat().st_mode | stat.S_IWUSR | stat.S_IRUSR)
    return atb_copy, office_copy


def discover_editable_elements(
    app: str, fixture: Path, *, all_pages: bool = False
) -> dict[str, Any]:
    """Read-only discovery of editable elements in ``fixture``.

    PPTX ``group_child_text`` shapes are counted under ``unsupported_inventory``
    rather than returned in ``elements`` so they do not consume random sample slots.
    """
    from atboffice.model.formats import ReadOptions

    profile = get_app_profile(app)
    elements: list[dict[str, Any]] = []
    unsupported: dict[str, int] = {}

    if profile.key == "powerpoint":
        from atboffice.modules.presentation.io.adapters import read_presentation
        from atboffice.modules.presentation.tools import table_ops

        pres = read_presentation(fixture).model
        sw = float(getattr(pres, "slide_width", 720.0) or 720.0)
        sh = float(getattr(pres, "slide_height", 540.0) or 540.0)
        group_child_text_count = 0

        def _count_group_text(kids: list[Any]) -> int:
            cnt = 0
            for kid in kids:
                if getattr(kid, "kids", None):
                    cnt += _count_group_text(list(kid.kids))
                else:
                    body = getattr(kid, "text", None)
                    txt = (
                        " ".join(
                            "".join(getattr(r, "text", "") for r in (getattr(p, "runs", []) or []))
                            for p in (getattr(body, "paragraphs", []) or [])
                        ).strip()
                        if body is not None
                        else ""
                    )
                    if txt:
                        cnt += 1
            return cnt

        for s_idx, sl in enumerate(pres.slides):
            for sh_idx, shape in enumerate(getattr(sl, "shapes", []) or []):
                if getattr(shape, "kids", None) or getattr(shape, "shape_type", "") == "group":
                    group_child_text_count += _count_group_text(
                        list(getattr(shape, "kids", []) or [])
                    )
                    continue
                if getattr(shape, "tbl", None):
                    tbl = shape.tbl
                    n_r, n_c = table_ops.dims(tbl)
                    for r_i in range(min(n_r, 4)):
                        for c_i in range(min(n_c, 4)):
                            cell = table_ops.cell_at(tbl, r_i, c_i)
                            if not cell:
                                continue
                            txt = str(cell.get("text") or "").strip()
                            if not txt and r_i > 0:
                                continue
                            elements.append(
                                {
                                    "element_id": f"s{s_idx}_tbl{sh_idx}_r{r_i}c{c_i}",
                                    "kind": "table_cell",
                                    "text_snippet": txt[:32],
                                    "locator": {
                                        "slide": s_idx,
                                        "shape_name": str(getattr(shape, "name", "")),
                                        "shape_index": sh_idx,
                                        "row": r_i,
                                        "col": c_i,
                                        "text_contains": txt[:24],
                                        "norm_bbox": [
                                            round(float(shape.x) / sw, 4),
                                            round(float(shape.y) / sh, 4),
                                            round(float(shape.w) / sw, 4),
                                            round(float(shape.h) / sh, 4),
                                        ],
                                    },
                                }
                            )
                    continue

                body = getattr(shape, "text", None)
                txt = (
                    " ".join(
                        "".join(getattr(r, "text", "") for r in (getattr(p, "runs", []) or []))
                        for p in (getattr(body, "paragraphs", []) or [])
                    ).strip()
                    if body is not None
                    else ""
                )
                if not txt:
                    continue
                if getattr(shape, "w", 0) <= 2 or getattr(shape, "h", 0) <= 2:
                    continue
                st = str(getattr(shape, "shape_type", "") or "").lower()
                ph = getattr(shape, "placeholder_type", None) or getattr(shape, "ph_type", None)
                if ph:
                    kind = "placeholder"
                elif st in ("textbox", "text"):
                    kind = "textbox"
                else:
                    kind = "autoshape_text"
                elements.append(
                    {
                        "element_id": f"s{s_idx}_sh{sh_idx}_{kind}",
                        "kind": kind,
                        "text_snippet": txt[:32],
                        "locator": {
                            "slide": s_idx,
                            "shape_name": str(getattr(shape, "name", "")),
                            "shape_index": sh_idx,
                            "text_contains": txt[:24],
                            "norm_bbox": [
                                round(float(shape.x) / sw, 4),
                                round(float(shape.y) / sh, 4),
                                round(float(shape.w) / sw, 4),
                                round(float(shape.h) / sh, 4),
                            ],
                        },
                    }
                )
        if group_child_text_count > 0:
            unsupported["group_child_text"] = group_child_text_count

    elif profile.key == "excel":
        from atboffice.modules.spreadsheet.io.adapters import read_workbook

        wb = read_workbook(fixture, ReadOptions(path=fixture)).model
        sheet = wb.sheets[0]
        merge_fn = getattr(sheet, "get_merge_range", None)
        cells = getattr(sheet, "cells", None) or {}
        if isinstance(cells, dict):
            seen_tl: set[tuple[int, int]] = set()
            for (r, c), cell in sorted(cells.items()):
                if cell is None:
                    continue
                has_val = getattr(cell, "value", None) not in (None, "")
                has_fml = bool(getattr(cell, "formula", None))
                if not has_val and not has_fml:
                    continue
                m = merge_fn(r, c) if merge_fn is not None else None
                tl = (m[0], m[1]) if m is not None else (r, c)
                if tl in seen_tl:
                    continue
                seen_tl.add(tl)
                if has_fml:
                    kind = "formula_cell"
                elif m is not None:
                    kind = "merged_cell"
                elif bool(getattr(cell, "wrap_text", False)):
                    kind = "wrapped_cell"
                elif getattr(cell, "format_code", None) not in (None, "", "General", "@"):
                    kind = "formatted_cell"
                else:
                    kind = "plain_cell"
                a1 = _a1_from_rc(tl[0], tl[1])
                snippet = str(getattr(cell, "formula", None) or getattr(cell, "value", ""))[:32]
                elements.append(
                    {
                        "element_id": f"xl_{sheet.name}_{a1}",
                        "kind": kind,
                        "text_snippet": snippet,
                        "locator": {"sheet": sheet.name, "cell": a1},
                    }
                )

    else:  # word
        from atboffice.modules.writer.io.adapters import read_document
        from atboffice.modules.writer.models.document import Paragraph
        from atboffice.modules.writer.models.table import Table

        doc = read_document(fixture, ReadOptions(path=fixture)).model
        # Headers & footers
        hf_map = getattr(doc, "hf", None) or {}
        seen_hf: set[str] = set()
        for key, story in hf_map.items():
            kstr = str(key).lower()
            hf_kind = "ftr" if "ftr" in kstr or "footer" in kstr else "hdr"
            if hf_kind in seen_hf:
                continue
            txt = " ".join(
                "".join(getattr(r, "text", "") for r in getattr(b, "runs", []))
                for b in (getattr(story, "blocks", None) or [])
                if isinstance(b, Paragraph)
            ).strip()
            if txt:
                seen_hf.add(hf_kind)
                elements.append(
                    {
                        "element_id": f"wd_hf_{hf_kind}",
                        "kind": "header_footer",
                        "text_snippet": txt[:32],
                        "locator": {"hf_kind": hf_kind, "text_snippet": txt[:24]},
                    }
                )

        max_blocks = len(doc.main.blocks) if all_pages else min(len(doc.main.blocks), 30)
        p_idx = 0
        t_idx = 0
        for blk in doc.main.blocks[:max_blocks]:
            if isinstance(blk, Table):
                for r_i, row in enumerate(blk.rows[:3]):
                    for c_i, cell in enumerate(row.cells[:3]):
                        first_p = next(
                            (cb for cb in cell.blocks if isinstance(cb, Paragraph)), None
                        )
                        if first_p is None:
                            continue
                        txt = "".join(getattr(r, "text", "") for r in first_p.runs).strip()
                        if not txt and (r_i > 0 or c_i > 0):
                            continue
                        elements.append(
                            {
                                "element_id": f"wd_t{t_idx}_r{r_i}c{c_i}",
                                "kind": "table_cell",
                                "text_snippet": txt[:32],
                                "locator": {
                                    "table_index": t_idx,
                                    "row": r_i,
                                    "col": c_i,
                                    "text_snippet": txt[:24],
                                },
                            }
                        )
                t_idx += 1
            elif isinstance(blk, Paragraph):
                for r in getattr(blk, "runs", []):
                    if getattr(r, "t", "") == "textbox" or getattr(r, "story", None) is not None:
                        story = getattr(r, "story", None)
                        st_txt = " ".join(
                            "".join(getattr(rr, "text", "") for rr in getattr(pb, "runs", []))
                            for pb in (getattr(story, "blocks", None) or [])
                            if isinstance(pb, Paragraph)
                        ).strip()
                        rname = str(getattr(r, "name", "") or "")
                        elements.append(
                            {
                                "element_id": f"wd_tb_{p_idx}_{len(elements)}",
                                "kind": "floating_textbox",
                                "text_snippet": st_txt[:32],
                                "locator": {
                                    "shape_name": rname,
                                    "text_snippet": st_txt[:24],
                                    "paragraph_index": p_idx,
                                },
                            }
                        )
                ptxt = "".join(getattr(r, "text", "") for r in blk.runs).strip()
                if ptxt:
                    elements.append(
                        {
                            "element_id": f"wd_p{p_idx}",
                            "kind": "styled_paragraph",
                            "text_snippet": ptxt[:32],
                            "locator": {
                                "paragraph_index": p_idx,
                                "paragraph_text_contains": ptxt[:24],
                            },
                        }
                    )
                p_idx += 1

    return {"elements": elements, "unsupported_inventory": unsupported}


def sample_editable_elements(
    elements: list[dict[str, Any]],
    *,
    count: int = 4,
    seed: int = 2026,
    kinds: Collection[str] | None = None,
) -> list[dict[str, Any]]:
    """Deterministic stratified random sample across ``kind`` buckets."""
    if count <= 0 or not elements:
        return []
    allowed = {k.strip() for k in kinds if k.strip()} if kinds else None
    filtered = [el for el in elements if allowed is None or str(el.get("kind")) in allowed]
    if not filtered:
        return []

    buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for el in filtered:
        buckets[str(el.get("kind", "unknown"))].append(el)

    rng = random.Random(seed)
    bucket_keys = sorted(buckets)
    rng.shuffle(bucket_keys)
    for k in bucket_keys:
        rng.shuffle(buckets[k])

    picked: list[dict[str, Any]] = []
    round_idx = 0
    while len(picked) < count:
        added_any = False
        for k in bucket_keys:
            if round_idx < len(buckets[k]):
                picked.append(buckets[k][round_idx])
                added_any = True
                if len(picked) >= count:
                    break
        if not added_any:
            break
        round_idx += 1
    return picked


def select_corpus_audit_files(
    app: str, corpus_dir: Path, *, sample_files: int = 15, seed: int = 2026
) -> list[Path]:
    """Select a deterministic, feature-diverse subset of OOXML files from ``corpus_dir``."""
    profile = get_app_profile(app)
    if not corpus_dir.is_dir() or sample_files <= 0:
        return []
    all_files = sorted(
        p
        for p in corpus_dir.iterdir()
        if p.is_file() and p.suffix.lower() in profile.ooxml_extensions
    )
    if len(all_files) <= sample_files:
        return all_files

    hints = _CORPUS_FEATURE_HINTS.get(profile.key, ())
    rng = random.Random(seed)
    buckets: dict[str, list[Path]] = defaultdict(list)
    for p in all_files:
        low = p.name.lower()
        matched = next((h for h in hints if h in low), "other")
        buckets[matched].append(p)
    for b in buckets.values():
        rng.shuffle(b)

    keys = sorted(buckets)
    rng.shuffle(keys)
    chosen: list[Path] = []
    idx = 0
    while len(chosen) < sample_files:
        progressed = False
        for k in keys:
            if idx < len(buckets[k]):
                chosen.append(buckets[k][idx])
                progressed = True
                if len(chosen) >= sample_files:
                    break
        if not progressed:
            break
        idx += 1
    return chosen


def evaluate_edit_mode_pair(
    atb_rec: dict[str, Any],
    office_rec: dict[str, Any] | None,
    *,
    edit_parity_px: dict[str, Any] | None,
    atb_jump_px: dict[str, Any] | None,
    office_jump_px: dict[str, Any] | None,
    max_rect_delta_px: int = 40,
) -> dict[str, Any]:
    """Classify one audited element pair into severity tier with transparent metrics."""
    if atb_rec.get("click_failed") or not atb_rec.get("identity_verified"):
        return {
            "severity": "CLICK_FAILED",
            "reason": str(atb_rec.get("reason") or "click_failed"),
            "jump_asymmetry": None,
            "layout_asymmetry": None,
            "edit_parity_ssim": None,
            "edit_parity_layout": None,
            "atb_jump_ssim": None,
            "atb_jump_layout": None,
            "office_jump_ssim": None,
            "office_jump_layout": None,
        }

    if office_rec is not None and not office_rec.get("identity_verified"):
        return {
            "severity": "UNMATCHED",
            "reason": str(office_rec.get("reason") or "office_unmatched"),
            "jump_asymmetry": None,
            "layout_asymmetry": None,
            "edit_parity_ssim": None,
            "edit_parity_layout": None,
            "atb_jump_ssim": (atb_jump_px or {}).get("perceptual_similarity"),
            "atb_jump_layout": (atb_jump_px or {}).get("layout_similarity"),
            "office_jump_ssim": None,
            "office_jump_layout": None,
        }

    atb_j_ssim = (atb_jump_px or {}).get("perceptual_similarity")
    atb_j_lay = (atb_jump_px or {}).get("layout_similarity")
    off_j_ssim = (office_jump_px or {}).get("perceptual_similarity")
    off_j_lay = (office_jump_px or {}).get("layout_similarity")
    ep_ssim = (edit_parity_px or {}).get("perceptual_similarity")
    ep_lay = (edit_parity_px or {}).get("layout_similarity")

    jump_asym = (
        round(float(off_j_ssim) - float(atb_j_ssim), 4)
        if isinstance(off_j_ssim, (int, float)) and isinstance(atb_j_ssim, (int, float))
        else None
    )
    lay_asym = (
        round(float(off_j_lay) - float(atb_j_lay), 4)
        if isinstance(off_j_lay, (int, float)) and isinstance(atb_j_lay, (int, float))
        else None
    )

    # Excel editor geometry bounds check.
    geom_bad = False
    cell_r = atb_rec.get("cell_rect") or {}
    ed_r = atb_rec.get("editor_rect") or {}
    if cell_r and ed_r:
        ew, eh = int(ed_r.get("width", 0)), int(ed_r.get("height", 0))
        dx = abs(int(ed_r.get("x", 0)) - int(cell_r.get("x", 0)))
        dy = abs(int(ed_r.get("y", 0)) - int(cell_r.get("y", 0)))
        if ew <= 0 or eh <= 0 or dx > max_rect_delta_px or dy > max_rect_delta_px:
            geom_bad = True

    if office_rec is None:
        # ATB-only (--skip-ms-live) mode
        if geom_bad:
            sev, reason = "SUSPECT_BROKEN", "editor_bounds_misaligned"
        elif isinstance(atb_j_lay, (int, float)) and atb_j_lay < 0.85:
            sev, reason = "SUSPECT_BROKEN", "atb_jump_layout_low"
        elif isinstance(atb_j_lay, (int, float)) and atb_j_lay < 0.92:
            sev, reason = "SUSPECT_MAJOR", "atb_jump_layout_drift"
        elif isinstance(atb_j_ssim, (int, float)) and atb_j_ssim < 0.90:
            sev, reason = "MINOR", "atb_jump_ssim_drop"
        else:
            sev, reason = "PASS", "atb_only_ok"
    else:
        if (
            geom_bad
            or (jump_asym is not None and jump_asym >= 0.15)
            or (lay_asym is not None and lay_asym >= 0.10)
            or (isinstance(ep_lay, (int, float)) and ep_lay < 0.85)
        ):
            sev = "SUSPECT_BROKEN"
            reason = (
                "editor_bounds_misaligned"
                if geom_bad
                else "high_asymmetry_or_low_edit_parity_layout"
            )
        elif (
            (jump_asym is not None and jump_asym >= 0.07)
            or (lay_asym is not None and lay_asym >= 0.05)
            or (isinstance(ep_lay, (int, float)) and ep_lay < 0.92)
        ):
            sev, reason = "SUSPECT_MAJOR", "moderate_asymmetry_or_layout_drift"
        elif (jump_asym is not None and jump_asym >= 0.03) or (
            isinstance(ep_ssim, (int, float)) and ep_ssim < 0.92
        ):
            sev, reason = "MINOR", "minor_visual_delta"
        else:
            sev, reason = "PASS", "matched_ok"

    return {
        "severity": sev,
        "reason": reason,
        "jump_asymmetry": jump_asym,
        "layout_asymmetry": lay_asym,
        "edit_parity_ssim": round(float(ep_ssim), 4) if isinstance(ep_ssim, (int, float)) else None,
        "edit_parity_layout": round(float(ep_lay), 4) if isinstance(ep_lay, (int, float)) else None,
        "atb_jump_ssim": round(float(atb_j_ssim), 4)
        if isinstance(atb_j_ssim, (int, float))
        else None,
        "atb_jump_layout": round(float(atb_j_lay), 4)
        if isinstance(atb_j_lay, (int, float))
        else None,
        "office_jump_ssim": round(float(off_j_ssim), 4)
        if isinstance(off_j_ssim, (int, float))
        else None,
        "office_jump_layout": round(float(off_j_lay), 4)
        if isinstance(off_j_lay, (int, float))
        else None,
    }


def _fmt_num(val: Any) -> str:
    return f"{float(val):.4f}" if isinstance(val, (int, float)) else "-"


def format_edit_mode_audit_markdown(summary: dict[str, Any], *, top_review: int = 20) -> str:
    """Render a draft Markdown report with CDN links and defect-review instructions."""
    app = summary["app"]
    counts = summary.get("severity_counts") or {}
    unsupp = summary.get("unsupported_inventory") or {}
    items = summary.get("ranked_items") or []

    lines = [
        f"# Edit-Mode Paired Audit Report — `{app}`",
        "",
        f"- **Seed**: `{summary.get('seed')}` | **Elements / File**: `{summary.get('elements_per_file')}` | **Skip MS Live**: `{summary.get('skip_ms_live')}`",
        f"- **Files Audited**: `{summary.get('files_audited', 0)}` | **Elements Audited**: `{len(items)}`",
        "- **Severity Counts**: "
        + ", ".join(
            f"`{k}`={counts.get(k, 0)}"
            for k in (
                "CLICK_FAILED",
                "SUSPECT_BROKEN",
                "SUSPECT_MAJOR",
                "MINOR",
                "PASS",
                "UNMATCHED",
            )
        ),
        "",
        "> **Review Instructions**: Open the top suspicious 4-panel (or 2-panel) contact sheets below with `read_file`, classify every confirmed defect using the standard taxonomy (`FONT_SIZE_JUMP`, `ALIGNMENT_SHIFT`, `WRAP_REFLOW`, `ROTATION_OR_VERT_BROKEN`, `COLOR_OR_BG_LOSS`, `CLIPPING_OR_OVERFLOW`, `CLICK_FAILED`, `CARET_OR_SELECTION_OFFSET`), and summarize recurring root causes & TODOs. Attach generated 4-panel PNGs via `_agent-assets` if filing GitHub issues.",
        "",
    ]

    if unsupp:
        lines.extend(
            [
                "## Known Unsupported Edit Types (Excluded from Sampling Budget)",
                "",
                "| Element Kind | Count Found | Note |",
                "|---|---:|---|",
            ]
        )
        for k, v in sorted(unsupp.items()):
            lines.append(
                f"| `{k}` | {v} | Segregated until editor supports direct double-click editing |"
            )
        lines.append("")

    lines.extend(
        [
            f"## Top Ranked Audit Items (Showing top {min(top_review, len(items))} of {len(items)})",
            "",
            "| # | Severity | Kind | Fixture (CDN) | Element | Jump Asym | Layout Asym | Edit Parity (SSIM/Layout) | ATB Jump (SSIM/Layout) | Contact Sheet | Defect Tag |",
            "|---:|---|---|---|---|---:|---:|---|---|---|---|",
        ]
    )

    for rank, item in enumerate(items[:top_review], start=1):
        link = format_doc_markdown_link(item["fixture"], label=Path(item["fixture"]).name)
        sheet = (
            item.get("four_panel_crop_png")
            or item.get("four_panel_full_png")
            or item.get("two_panel_png")
            or "-"
        )
        sheet_md = f"`{sheet}`" if sheet != "-" else "-"
        lines.append(
            f"| {rank} | **`{item['severity']}`** | `{item['kind']}` | {link} | `{item['element_id']}` | "
            f"{_fmt_num(item.get('jump_asymmetry'))} | {_fmt_num(item.get('layout_asymmetry'))} | "
            f"{_fmt_num(item.get('edit_parity_ssim'))} / {_fmt_num(item.get('edit_parity_layout'))} | "
            f"{_fmt_num(item.get('atb_jump_ssim'))} / {_fmt_num(item.get('atb_jump_layout'))} | "
            f"{sheet_md} | *(review)* |"
        )
    lines.append("")
    return "\n".join(lines)


def run_edit_mode_audit(
    app: str,
    fixtures: list[Path],
    *,
    work_root: Path,
    office_exe: Path,
    craft_cli: Path = DEFAULT_CRAFT_CLI,
    project_cany: Path | None = None,
    elements_per_file: int = 4,
    seed: int = 2026,
    kinds: Collection[str] | None = None,
    all_pages: bool = False,
    skip_ms_live: bool = False,
    visible: bool = False,
    top_review: int = 20,
    out_md: Path | None = None,
) -> dict[str, Any]:
    """Execute paired random edit-mode audit across ``fixtures``."""
    profile = get_app_profile(app)
    root = work_root.resolve() / "edit_mode_audit"
    root.mkdir(parents=True, exist_ok=True)

    run_office = (not skip_ms_live) and office_exe.is_file() and BASE_PY.is_file()
    all_items: list[dict[str, Any]] = []
    all_evidence_ids: list[str] = []
    total_unsupported: Counter[str] = Counter()
    file_records: list[dict[str, Any]] = []

    for f_idx, fixture in enumerate(fixtures):
        f_seed = seed + f_idx * 101
        slug = _slugify(fixture.name)
        file_dir = root / slug
        shots_dir = file_dir / "shots"
        shots_dir.mkdir(parents=True, exist_ok=True)

        frec: dict[str, Any] = {
            "fixture": str(fixture),
            "fixture_cdn_url": to_docs_cdn_url(fixture),
            "seed": f_seed,
            "sampled_count": 0,
            "unsupported_inventory": {},
            "error": "",
        }
        if not fixture.is_file():
            frec["error"] = f"missing_fixture:{fixture}"
            file_records.append(frec)
            continue

        atb_copy, office_copy = _prepare_copies(fixture, file_dir)
        try:
            inv = discover_editable_elements(profile.key, atb_copy, all_pages=all_pages)
        except Exception as exc:
            frec["error"] = f"discover_failed:{type(exc).__name__}:{exc}"[:260]
            file_records.append(frec)
            continue

        unsupp = inv.get("unsupported_inventory") or {}
        frec["unsupported_inventory"] = unsupp
        for k, v in unsupp.items():
            total_unsupported[str(k)] += int(v)

        sampled = sample_editable_elements(
            inv.get("elements") or [], count=elements_per_file, seed=f_seed, kinds=kinds
        )
        frec["sampled_count"] = len(sampled)
        if not sampled:
            frec["error"] = "no_matching_editable_elements"
            file_records.append(frec)
            continue

        # 1. Run Office 2010 COM worker FIRST to capture baselines + canvas size.
        office_res: dict[str, Any] = {"canvas_size": [0, 0], "elements": []}
        if run_office:
            off_spec = {
                "office_copy": str(office_copy),
                "shots_dir": str(shots_dir),
                "elements": sampled,
            }
            off_spec_p = file_dir / "office_spec.json"
            off_out_p = file_dir / "office_result.json"
            off_spec_p.write_text(
                json.dumps(off_spec, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            subprocess.run(
                [
                    str(BASE_PY),
                    str(REPO_ROOT / "scripts" / "office_diff" / "edit_mode_office_worker.py"),
                    "--app",
                    profile.key,
                    "--spec",
                    str(off_spec_p),
                    "--out",
                    str(off_out_p),
                ],
                cwd=str(REPO_ROOT),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=300,
            )
            if off_out_p.is_file():
                office_res = json.loads(off_out_p.read_text(encoding="utf-8"))

        # 2. Run ATBOffice strict real-click worker sized to Office canvas (or default).
        target_canvas = office_res.get("canvas_size") if run_office else None
        atb_spec = {
            "atb_copy": str(atb_copy),
            "shots_dir": str(shots_dir),
            "elements": sampled,
            "target_canvas_size": target_canvas if target_canvas and target_canvas[0] > 0 else None,
            "compose_2panel": not run_office,
        }
        atb_spec_p = file_dir / "atb_spec.json"
        atb_out_p = file_dir / "atb_result.json"
        atb_spec_p.write_text(json.dumps(atb_spec, ensure_ascii=False, indent=2), encoding="utf-8")
        atb_cmd = [
            str(ATB_PY),
            "-m",
            "scripts.office_diff.edit_mode_atb_worker",
            "--app",
            profile.key,
            "--spec",
            str(atb_spec_p),
            "--out",
            str(atb_out_p),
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
            json.loads(atb_out_p.read_text(encoding="utf-8"))
            if atb_out_p.is_file()
            else {"elements": [], "error": "atb_worker_no_output"}
        )

        off_by_id = {str(r["element_id"]): r for r in (office_res.get("elements") or [])}
        atb_by_id = {str(r["element_id"]): r for r in (atb_res.get("elements") or [])}
        compose_jobs: list[dict[str, Any]] = []

        for e_idx, el in enumerate(sampled, start=1):
            eid = str(el["element_id"])
            a_rec = atb_by_id.get(eid) or {
                "element_id": eid,
                "kind": el["kind"],
                "click_failed": True,
                "identity_verified": False,
                "reason": atb_res.get("error") or "atb_element_missing",
            }
            o_rec = off_by_id.get(eid) if run_office else None
            if o_rec is None and run_office:
                o_rec = {
                    "element_id": eid,
                    "identity_verified": False,
                    "reason": office_res.get("error") or "office_element_missing",
                }
            ev_ids: list[str] = []

            atb_jump_px = None
            off_jump_px = None
            edit_parity_px = None

            if a_rec.get("identity_verified"):
                ai = Path(
                    a_rec.get("idle_inner_crop_png")
                    or a_rec.get("idle_crop_png")
                    or a_rec.get("idle_full_png")
                    or ""
                )
                ae = Path(
                    a_rec.get("edit_inner_crop_png")
                    or a_rec.get("edit_crop_png")
                    or a_rec.get("edit_full_png")
                    or ""
                )
                if ai.is_file() and ae.is_file():
                    atb_jump_px = compare_pixels_craft(
                        ai, ae, craft_cli=craft_cli, project_cany=project_cany
                    )
                    if atb_jump_px.get("evidence_id"):
                        ev_ids.append(atb_jump_px["evidence_id"])

            if o_rec and o_rec.get("identity_verified"):
                oi = Path(
                    o_rec.get("idle_inner_crop_png")
                    or o_rec.get("idle_crop_png")
                    or o_rec.get("idle_full_png")
                    or ""
                )
                oe = Path(
                    o_rec.get("edit_inner_crop_png")
                    or o_rec.get("edit_crop_png")
                    or o_rec.get("edit_full_png")
                    or ""
                )
                if oi.is_file() and oe.is_file():
                    off_jump_px = compare_pixels_craft(
                        oi, oe, craft_cli=craft_cli, project_cany=project_cany
                    )
                    if off_jump_px.get("evidence_id"):
                        ev_ids.append(off_jump_px["evidence_id"])

                if a_rec.get("identity_verified"):
                    # Prefer element crops; fallback to full canvas when Word lacks GetPoint crop.
                    o_ep = Path(o_rec.get("edit_crop_png") or "")
                    a_ep = Path(a_rec.get("edit_crop_png") or "")
                    if not (o_ep.is_file() and a_ep.is_file()):
                        o_ep = Path(o_rec.get("edit_full_png") or "")
                        a_ep = Path(a_rec.get("edit_full_png") or "")
                    if o_ep.is_file() and a_ep.is_file():
                        edit_parity_px = compare_pixels_craft(
                            o_ep, a_ep, craft_cli=craft_cli, project_cany=project_cany
                        )
                        if edit_parity_px.get("evidence_id"):
                            ev_ids.append(edit_parity_px["evidence_id"])

            ev = evaluate_edit_mode_pair(
                a_rec,
                o_rec,
                edit_parity_px=edit_parity_px,
                atb_jump_px=atb_jump_px,
                office_jump_px=off_jump_px,
            )

            item_rec: dict[str, Any] = {
                "fixture": str(fixture),
                "fixture_cdn_url": to_docs_cdn_url(fixture),
                "element_id": eid,
                "kind": el["kind"],
                "text_snippet": el.get("text_snippet", ""),
                "locator": el.get("locator", {}),
                **ev,
                "atb_matched_name": a_rec.get("matched_name", ""),
                "office_matched_name": (o_rec or {}).get("matched_name", ""),
                "two_panel_png": a_rec.get("two_panel_png", ""),
                "four_panel_full_png": "",
                "four_panel_crop_png": "",
                "evidence_ids": ev_ids,
            }
            all_evidence_ids.extend(ev_ids)

            if run_office and o_rec is not None:
                title = f"{fixture.name} | {eid} ({el['kind']})"
                subtitle = (
                    f"{ev['severity']} ({ev['reason']}) | "
                    f"jump_asym={_fmt_num(ev['jump_asymmetry'])} "
                    f"lay_asym={_fmt_num(ev['layout_asymmetry'])} "
                    f"parity={_fmt_num(ev['edit_parity_ssim'])}/{_fmt_num(ev['edit_parity_layout'])}"
                )
                full_out = shots_dir / f"el_{e_idx:02d}_4panel_full.png"
                compose_jobs.append(
                    {
                        "id": f"{eid}:full",
                        "out_png": str(full_out),
                        "title": title,
                        "subtitle": subtitle,
                        "panel_w": 640,
                        "panel_h": 400,
                        "panels": [
                            ["Office 2010 — Idle", o_rec.get("idle_full_png", "")],
                            ["Office 2010 — Edit Mode", o_rec.get("edit_full_png", "")],
                            ["ATBOffice — Idle", a_rec.get("idle_full_png", "")],
                            ["ATBOffice — Edit Mode", a_rec.get("edit_full_png", "")],
                        ],
                    }
                )
                item_rec["four_panel_full_png"] = str(full_out)

                if o_rec.get("edit_crop_png") and a_rec.get("edit_crop_png"):
                    crop_out = shots_dir / f"el_{e_idx:02d}_4panel_crop.png"
                    compose_jobs.append(
                        {
                            "id": f"{eid}:crop",
                            "out_png": str(crop_out),
                            "title": f"[CROP] {title}",
                            "subtitle": subtitle,
                            "panel_w": 480,
                            "panel_h": 280,
                            "panels": [
                                ["Office 2010 — Idle (Crop)", o_rec.get("idle_crop_png", "")],
                                ["Office 2010 — Edit (Crop)", o_rec.get("edit_crop_png", "")],
                                ["ATBOffice — Idle (Crop)", a_rec.get("idle_crop_png", "")],
                                ["ATBOffice — Edit (Crop)", a_rec.get("edit_crop_png", "")],
                            ],
                        }
                    )
                    item_rec["four_panel_crop_png"] = str(crop_out)

            all_items.append(item_rec)

        if compose_jobs and BASE_PY.is_file():
            manifest_p = file_dir / "compose_4panel.json"
            manifest_p.write_text(
                json.dumps(compose_jobs, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            subprocess.run(
                [
                    str(BASE_PY),
                    str(REPO_ROOT / "scripts" / "office_diff" / "edit_mode_office_worker.py"),
                    "--compose-4panel",
                    str(manifest_p),
                ],
                cwd=str(REPO_ROOT),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=120,
            )

        file_records.append(frec)

    ranked = sorted(
        all_items,
        key=lambda r: (
            SEVERITY_ORDER.get(r["severity"], 9),
            -(r["jump_asymmetry"] if isinstance(r.get("jump_asymmetry"), (int, float)) else -1.0),
            r["fixture"],
            r["element_id"],
        ),
    )
    sev_counts = dict(Counter(r["severity"] for r in ranked))

    summary: dict[str, Any] = {
        "app": profile.key,
        "seed": seed,
        "elements_per_file": elements_per_file,
        "skip_ms_live": not run_office,
        "files_audited": len(file_records),
        "total_elements": len(ranked),
        "severity_counts": sev_counts,
        "unsupported_inventory": dict(sorted(total_unsupported.items())),
        "evidence_ids": all_evidence_ids,
        "files": file_records,
        "ranked_items": ranked,
    }
    sum_path = root / "edit_mode_audit_summary.json"
    sum_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    if out_md is not None:
        out_md.parent.mkdir(parents=True, exist_ok=True)
        out_md.write_text(
            format_edit_mode_audit_markdown(summary, top_review=top_review), encoding="utf-8"
        )
        summary["report_md"] = str(out_md)

    return summary
