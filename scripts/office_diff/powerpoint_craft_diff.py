#!/usr/bin/env python3
# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial
# ruff: noqa: E402, E501
"""PowerPoint 2010 vs. ATBOffice Lectern diff runner powered by craft-anything-cli.

Subcommands:
    ui-audit          Live UIA/window captures + walkthroughs on POWERPNT.EXE and Lectern,
                      plus extract_atboffice_ui/diff_msoffice_ui and edit_actions_pptx.
    corpus-sweep      Open/round-trip all files in tests/docs/full_corpus/powerpoint/ with
                      ZIP/XML checks and craft-anything-cli core-archives-compare.
    tier2-visual-edit Curated ~55-deck live visual comparison (craft-anything-cli +
                      canvas comparator) and Lectern edit -> save -> live POWERPNT.EXE reopen.
    report            Record summary findings into a local .cany project and emit JSON summary.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import csv
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any
from urllib.parse import unquote

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
SRC_ROOT = REPO_ROOT / "src"
if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.office_diff.office_craft_diff import (
    ATB_PY,
    BASE_PY,
    DEFAULT_OFFICE_DIR,
)
from scripts.office_diff.office_craft_diff import DEFAULT_CRAFT_CLI as CRAFT_CLI

POWERPNT_EXE = DEFAULT_OFFICE_DIR / "POWERPNT.EXE"
LECTERN_EXE = Path(
    os.environ.get("LECTERN_EXE")
    or shutil.which("atboffice-lectern")
    or str(Path(ATB_PY).parent / "Scripts" / "atboffice-lectern.exe")
)

CORPUS_DIR = REPO_ROOT / "tests" / "docs" / "full_corpus" / "powerpoint"
WORK_ROOT = REPO_ROOT / "screenshots" / "powerpoint_craft_diff"
DEFAULT_CANY = WORK_ROOT / "powerpoint_diff.cany"
DEFAULT_CORPUS_CSV = REPO_ROOT / "docs" / "clone" / "2026-12-21-powerpoint-corpus-844.csv"
DEFAULT_SUMMARY_JSON = REPO_ROOT / "docs" / "clone" / "2026-12-21-powerpoint-clone-summary.json"
PRIOR_DIFF_MD = REPO_ROOT / "docs" / "clone" / "2026-12-15-msoffice2010-clone.md"

CRITICAL_PART_PREFIXES: tuple[str, ...] = (
    "ppt/media/",
    "ppt/charts/",
    "ppt/diagrams/",
    "ppt/embeddings/",
    "ppt/activeX/",
    "ppt/vbaProject.bin",
    "ppt/slides/slide",
    "ppt/slideMasters/",
    "ppt/slideLayouts/",
    "ppt/theme/",
    "ppt/comments/",
    "ppt/notesSlides/",
)

PPT_EXTENSIONS: tuple[str, ...] = (".pptx", ".potx", ".ppsx", ".pptm", ".ppsm", ".potm")

CORPUS_CSV_FIELDS: tuple[str, ...] = (
    "file",
    "ext",
    "size_bytes",
    "status",
    "error",
    "slide_count",
    "shape_count",
    "text_chars",
    "blank_slide_count",
    "warnings_count",
    "elapsed_ms",
    "roundtrip_ok",
    "roundtrip_error",
    "zip_valid",
    "xml_valid",
    "xml_error",
    "archive_compare_ok",
    "parts_added",
    "parts_removed",
    "parts_changed",
    "parts_moved",
    "parts_unchanged",
    "critical_removed_count",
    "critical_removed",
    "removed_sample",
)


def is_critical_part(part_path: str) -> bool:
    """Return True if an OOXML archive member path represents high-value content."""
    norm = part_path.replace("\\", "/").lstrip("/")
    return any(norm.startswith(prefix) for prefix in CRITICAL_PART_PREFIXES)


def _extract_entry_path(entry: Any) -> str:
    if isinstance(entry, str):
        return entry
    if isinstance(entry, dict):
        for key in ("path", "name", "from", "left", "old_path", "file"):
            val = entry.get(key)
            if val:
                return str(val)
    return str(entry)


def parse_archive_compare_output(payload: dict[str, Any]) -> dict[str, Any]:
    """Parse JSON returned by ``craft-anything-cli core-archives-compare``."""
    res = payload.get("result") if isinstance(payload, dict) else None
    if not isinstance(res, dict):
        return {
            "ok": False,
            "error": "missing_result",
            "added": 0,
            "removed": 0,
            "changed": 0,
            "moved": 0,
            "unchanged": 0,
            "identical": False,
            "critical_removed": [],
            "removed_sample": [],
            "added_sample": [],
        }

    counts = res.get("counts") or {}
    removed_raw = res.get("removed") or []
    added_raw = res.get("added") or []
    removed_paths = [_extract_entry_path(x) for x in removed_raw]
    added_paths = [_extract_entry_path(x) for x in added_raw]
    critical_removed = sorted({p for p in removed_paths if is_critical_part(p)})

    return {
        "ok": True,
        "error": "",
        "evidence_id": str(payload.get("id", "")),
        "added": int(counts.get("added", len(added_paths))),
        "removed": int(counts.get("removed", len(removed_paths))),
        "changed": int(counts.get("changed", len(res.get("changed") or []))),
        "moved": int(counts.get("moved", len(res.get("moved") or []))),
        "unchanged": int(counts.get("unchanged", 0)),
        "identical": bool(res.get("identical", False)),
        "rows_capped": bool(res.get("rows_capped", False)),
        "critical_removed": critical_removed,
        "removed_sample": removed_paths[:20],
        "added_sample": added_paths[:20],
    }


def parse_prior_powerpoint_issues(md_path: Path = PRIOR_DIFF_MD) -> list[dict[str, str]]:
    """Extract P-01..P-18 PowerPoint regression deck references from MSOFFICE2010_DIFF.md."""
    if not md_path.is_file():
        return []
    text = md_path.read_text(encoding="utf-8", errors="replace")
    marker_start = text.find("### 4.3 PowerPoint")
    if marker_start < 0:
        return []
    marker_end = text.find("### 4.4 Cross-App", marker_start)
    section = text[marker_start:] if marker_end < 0 else text[marker_start:marker_end]

    results: list[dict[str, str]] = []
    current_issue = ""
    current_severity = ""
    pat_issue = re.compile(r"^- \*\*(P-\d+)\*\* \| `[^`]+` \| \*\*([^*]+)\*\*")
    pat_file = re.compile(
        r"msoffice2010_(audit|big_files|full_corpus)/([^`(]+?\.(?:pptx|ppsx|potx|pptm))"
    )
    seen: set[tuple[str, str]] = set()
    for line in section.splitlines():
        m_issue = pat_issue.match(line.strip())
        if m_issue:
            current_issue = m_issue.group(1)
            current_severity = m_issue.group(2).strip()
            continue
        for m in pat_file.finditer(line):
            set_name = m.group(1)
            fname = unquote(m.group(2)).strip()
            key = (set_name, fname)
            if key in seen:
                continue
            seen.add(key)
            results.append(
                {
                    "issue": current_issue,
                    "severity": current_severity,
                    "set": set_name,
                    "file": fname,
                }
            )
    return results


def _resolve_prior_deck_path(
    set_name: str, file_name: str, repo_root: Path = REPO_ROOT
) -> Path | None:
    candidates: list[Path] = []
    if set_name == "full_corpus":
        candidates.append(repo_root / "tests" / "docs" / "full_corpus" / "powerpoint" / file_name)
    elif set_name == "big_files":
        candidates.append(repo_root / "tests" / "docs" / "big_files" / "powerpoint" / file_name)
    elif set_name == "audit":
        candidates.extend(
            [
                repo_root / "tests" / "docs" / "powerpoint" / "pptx" / file_name,
                repo_root / "tests" / "docs" / "powerpoint" / "malformed" / file_name,
            ]
        )
    candidates.extend(
        [
            repo_root / "tests" / "docs" / "full_corpus" / "powerpoint" / file_name,
            repo_root / "tests" / "docs" / "powerpoint" / "pptx" / file_name,
            repo_root / "tests" / "docs" / "big_files" / "powerpoint" / file_name,
        ]
    )
    for p in candidates:
        if p.is_file():
            return p
    return None


def _categorize_filename(name: str) -> list[str]:
    low = name.lower()
    cats: list[str] = []
    if "chart" in low or "graph" in low or "scatter" in low or "pie" in low:
        cats.append("chart")
    if "table" in low or "tbl" in low:
        cats.append("table")
    if "smartart" in low or "diagram" in low or "dgm" in low:
        cats.append("smartart")
    if any(k in low for k in ("cjk", "vert", "chinese", "japanese", "korean", "ea")) or re.search(
        r"[\u4e00-\u9fff]", name
    ):
        cats.append("cjk")
    if any(k in low for k in ("3d", "scene3d", "grad", "shadow", "warp", "extrusion")):
        cats.append("gradient_3d")
    if any(k in low for k in ("anim", "trans", "fade", "wipe", "fly")):
        cats.append("animation_transition")
    if any(k in low for k in ("comment", "note", "footer", "header")):
        cats.append("comments_notes")
    return cats


def select_tier2_decks(
    corpus_rows: list[dict[str, Any]],
    prior_refs: list[dict[str, str]],
    repo_root: Path = REPO_ROOT,
    corpus_dir: Path = CORPUS_DIR,
    target_total: int = 55,
) -> list[dict[str, Any]]:
    """Deterministically build the ~55-deck Tier-2 visual & reopen sample."""
    selected: list[dict[str, Any]] = []
    seen_paths: set[str] = set()

    def _add(path: Path, category: str, issue: str = "", set_name: str = "full_corpus") -> bool:
        key = str(path.resolve()).lower()
        if key in seen_paths or not path.is_file():
            return False
        seen_paths.add(key)
        selected.append(
            {
                "file": path.name,
                "path": str(path),
                "ext": path.suffix.lower(),
                "set": set_name,
                "category": category,
                "prior_issue": issue,
            }
        )
        return True

    # 1. Include all existing prior P-01..P-18 decks (one unique path per deck).
    for ref in prior_refs:
        resolved = _resolve_prior_deck_path(ref["set"], ref["file"], repo_root)
        if resolved is not None:
            _add(resolved, f"prior:{ref['issue']}", issue=ref["issue"], set_name=ref["set"])

    # 2. Index Tier-1 corpus rows for deterministic stratified picks.
    rows_sorted = sorted(corpus_rows, key=lambda r: str(r.get("file", "")))
    by_ext: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_cat: dict[str, list[dict[str, Any]]] = defaultdict(list)
    critical_drops: list[dict[str, Any]] = []
    failures: list[dict[str, Any]] = []
    dense_candidates: list[dict[str, Any]] = []

    for r in rows_sorted:
        fname = str(r.get("file", ""))
        ext = str(r.get("ext", "")).lower()
        by_ext[ext].append(r)
        for cat in _categorize_filename(fname):
            by_cat[cat].append(r)
        if int(r.get("critical_removed_count") or 0) > 0:
            critical_drops.append(r)
        if str(r.get("status", "")) not in ("ok", ""):
            failures.append(r)
        if str(r.get("status", "")) == "ok":
            dense_candidates.append(r)

    def _pick_from_rows(items: list[dict[str, Any]], label: str, quota: int) -> None:
        added = 0
        for r in items:
            if len(selected) >= target_total or added >= quota:
                break
            p = corpus_dir / str(r["file"])
            if _add(p, label):
                added += 1

    # Always sample non-.pptx extensions, Tier-1 failures, and critical drops first.
    _pick_from_rows(by_ext.get(".potx", []), "ext:potx", 3)
    _pick_from_rows(by_ext.get(".ppsx", []), "ext:ppsx", 3)
    _pick_from_rows(by_ext.get(".pptm", []), "ext:pptm", 3)
    _pick_from_rows(by_ext.get(".ppsm", []), "ext:ppsm", 1)
    _pick_from_rows(by_ext.get(".potm", []), "ext:potm", 1)
    _pick_from_rows(
        sorted(
            critical_drops, key=lambda r: (-int(r.get("critical_removed_count") or 0), r["file"])
        ),
        "tier1:critical_drop",
        5,
    )
    _pick_from_rows(failures, "tier1:open_failure", 3)

    # Stratified feature categories.
    for cat in (
        "chart",
        "table",
        "smartart",
        "cjk",
        "gradient_3d",
        "animation_transition",
        "comments_notes",
    ):
        _pick_from_rows(by_cat.get(cat, []), f"cat:{cat}", 3)

    # Dense decks (highest shape count among valid files).
    dense_sorted = sorted(
        dense_candidates,
        key=lambda r: (-int(r.get("shape_count") or 0), -int(r.get("slide_count") or 0), r["file"]),
    )
    _pick_from_rows(dense_sorted, "cat:dense", 4)

    # Top off to target_total deterministically from valid .pptx files if room remains.
    if len(selected) < target_total:
        _pick_from_rows(dense_candidates, "cat:fill_valid", target_total - len(selected))

    return selected


def compute_shippability_verdict(
    ui_p0_blockers: int,
    ui_score_pct: float,
    tier2_broken_count: int,
    reopen_repair_or_fail_count: int,
    critical_drop_file_count: int = 0,
) -> tuple[str, list[str]]:
    """Compute strict shippability verdict using atb-clone-diff rules."""
    reasons: list[str] = []
    if ui_p0_blockers > 0:
        reasons.append(f"{ui_p0_blockers} P0 UI/toolbar must-have blocker(s)")
    if ui_score_pct < 80.0:
        reasons.append(f"UI parity score {ui_score_pct:.2f}% < 80.0%")
    if tier2_broken_count > 0:
        reasons.append(f"{tier2_broken_count} Tier-2 BROKEN visual render(s)")
    if reopen_repair_or_fail_count > 0:
        reasons.append(
            f"{reopen_repair_or_fail_count} edit-reopen repair/failure(s) in POWERPNT.EXE"
        )
    if critical_drop_file_count > 0:
        reasons.append(f"{critical_drop_file_count} Tier-1 file(s) dropped critical OOXML parts")
    verdict = "NOT SHIPPABLE" if reasons else "SHIPPABLE"
    return verdict, reasons


def run_craft_json(args: list[str], timeout: int = 60, allow_run: bool = False) -> dict[str, Any]:
    """Invoke craft-anything-cli and parse its JSON response."""
    cmd = [str(CRAFT_CLI)]
    if allow_run:
        cmd.append("--allow-run")
    cmd.extend(["--output-format", "json", *args])
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )
    stdout = proc.stdout.strip()
    if not stdout:
        raise RuntimeError(
            f"craft-anything-cli returned empty output (rc={proc.returncode}): {proc.stderr.strip()[:500]}"
        )
    try:
        data = json.loads(stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(
            f"craft-anything-cli invalid JSON (rc={proc.returncode}): {stdout[:400]} | stderr={proc.stderr.strip()[:300]}"
        ) from exc
    if proc.returncode != 0 and "error" in data:
        raise RuntimeError(f"craft-anything-cli error: {data.get('error')}")
    return data


def _kill_pids(pids: list[int]) -> None:
    for pid in pids:
        if not pid:
            continue
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(pid)],
            capture_output=True,
            text=True,
            timeout=10,
        )


def _create_multi_object_fixture(out_pptx: Path, out_png: Path) -> Path:
    """Create a synthetic multi-object PPTX fixture (text, shape, table, chart, picture, comment, note)."""
    import base64

    from PySide6.QtGui import QColor, QImage

    from atboffice.modules.presentation.chart.model import ChartData
    from atboffice.modules.presentation.io.pptx_writer import write_pptx
    from atboffice.modules.presentation.models.comment import Comment
    from atboffice.modules.presentation.models.presentation import Presentation
    from atboffice.modules.presentation.models.shape import Fill, Line, Shape
    from atboffice.modules.presentation.models.text import Paragraph, TextBody, TextRun
    from atboffice.modules.presentation.tools import table_ops

    img = QImage(80, 50, QImage.Format.Format_RGB32)
    img.fill(QColor(68, 114, 196))
    img.save(str(out_png), "PNG")
    b64_png = base64.b64encode(out_png.read_bytes()).decode("ascii")

    pres = Presentation.create_new()
    s0 = pres.slides[0]
    s0.notes = "Multi-object audit fixture speaker notes."
    author = pres.get_or_create_author("Auditor")
    s0.comments.append(
        Comment(id="cm_1", author_id=author.id, text="Audit fixture comment", x=40.0, y=40.0, idx=1)
    )

    tb = Shape(
        id="sh_title",
        type="text",
        geom="rect",
        x=40.0,
        y=24.0,
        w=640.0,
        h=60.0,
        name="AuditTitle",
        text=TextBody(
            paragraphs=[
                Paragraph(
                    runs=[
                        TextRun(
                            text="ATBOffice PowerPoint 2010 UI Audit Fixture",
                            size=24.0,
                            bold=True,
                        )
                    ]
                )
            ]
        ),
    )
    rect = Shape(
        id="sh_rect",
        type="shape",
        geom="roundRect",
        x=40.0,
        y=105.0,
        w=180.0,
        h=90.0,
        name="AuditShape",
        fill=Fill(type="solid", color="#4472C4"),
        line=Line(color="#1F4E79", width=1.5),
        text=TextBody(
            paragraphs=[Paragraph(runs=[TextRun(text="Sample Shape", size=14.0, color="#FFFFFF")])]
        ),
    )
    pic = Shape(
        id="sh_pic",
        type="image",
        geom="rect",
        x=250.0,
        y=105.0,
        w=140.0,
        h=90.0,
        name="AuditPicture",
        media=f"data:image/png;base64,{b64_png}",
    )
    tbl_data = table_ops.new_table(3, 3, 350.0, 140.0)
    for r in range(3):
        for c in range(3):
            tbl_data["rows"][r]["cells"][c]["tx"].paragraphs[0].runs = [
                TextRun(text=f"R{r + 1}C{c + 1}", size=12.0)
            ]
    tbl = Shape(
        id="sh_tbl",
        type="table",
        geom="rect",
        x=40.0,
        y=220.0,
        w=350.0,
        h=140.0,
        name="AuditTable",
        tbl=tbl_data,
    )
    chart_data = ChartData.create_sample("col")
    chart_data.title = "Quarterly Sales"
    chart = Shape(
        id="sh_chart",
        type="chart",
        geom="rect",
        x=420.0,
        y=105.0,
        w=270.0,
        h=255.0,
        name="AuditChart",
        chart=chart_data.to_dict(),
    )
    s0.shapes = [tb, rect, pic, tbl, chart]
    out_pptx.parent.mkdir(parents=True, exist_ok=True)
    write_pptx(pres, out_pptx, format="pptx")
    return out_pptx


def _set_ui_style(style: str) -> str:
    """Switch ATBOffice theme/ui_style setting and return the previous value."""
    from PySide6.QtCore import QSettings

    qs = QSettings("ATBOffice", "ATBOffice")
    prev = str(qs.value("theme/ui_style", "classic"))
    qs.setValue("theme/ui_style", style)
    qs.sync()
    return prev


def _run_live_walkthrough(
    cmd: list[str],
    steps: list[dict[str, str]],
    out_dir: Path,
    prefix: str,
    wait_secs: int = 12,
    max_nodes: int = 1500,
    env: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Launch an app, read its UIA tree via craft-anything-cli, run walkthrough steps, then terminate."""
    out_dir.mkdir(parents=True, exist_ok=True)
    proc = subprocess.Popen(cmd, env=env)
    result: dict[str, Any] = {"prefix": prefix, "pid": proc.pid, "cmd": cmd}
    try:
        time.sleep(wait_secs)
        tree_before = run_craft_json(
            [
                "runtime-ui-read",
                "--pid",
                str(proc.pid),
                "--accessibility",
                "--max-nodes",
                str(max_nodes),
            ],
            timeout=60,
            allow_run=True,
        )
        (out_dir / f"{prefix}_ui_before.json").write_text(
            json.dumps(tree_before, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        nodes = (
            (tree_before.get("result") or {}).get("nodes")
            or (tree_before.get("result") or {}).get("elements")
            or []
        )
        result["read_ok"] = True
        result["read_summary"] = str(tree_before.get("summary", ""))
        result["read_node_count"] = len(nodes) if isinstance(nodes, list) else 0

        if steps:
            wt = run_craft_json(
                [
                    "runtime-ui-walkthrough-record",
                    "--pid",
                    str(proc.pid),
                    "--duration-ms",
                    "30000",
                    "--max-nodes",
                    str(max_nodes),
                    "--steps",
                    json.dumps(steps, ensure_ascii=False),
                ],
                timeout=90,
                allow_run=True,
            )
            (out_dir / f"{prefix}_walkthrough.json").write_text(
                json.dumps(wt, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            step_results = (wt.get("result") or {}).get("steps") or []
            result["walkthrough_ok"] = True
            result["walkthrough_summary"] = str(wt.get("summary", ""))
            result["walkthrough_steps"] = step_results
    except Exception as exc:
        result["error"] = str(exc)
    finally:
        _kill_pids([proc.pid])
        time.sleep(0.8)
    return result


def cmd_ui_audit(args: argparse.Namespace) -> int:
    ui_dir = WORK_ROOT / "ui"
    ui_dir.mkdir(parents=True, exist_ok=True)
    fixture_dir = WORK_ROOT / "fixtures"
    fixture_dir.mkdir(parents=True, exist_ok=True)
    fixture_pptx = fixture_dir / "multi_object_audit.pptx"
    fixture_png = fixture_dir / "audit_sample.png"
    _create_multi_object_fixture(fixture_pptx, fixture_png)

    # Known PowerPoint-2010-valid deck for live POWERPNT.EXE UI inspection (do not use
    # multi_object_audit.pptx here since PowerPoint 2010 rejects it — preserved as P0 evidence).
    ppt_valid_src = CORPUS_DIR / "libreoffice__013f5b55cf5b__tdf106867.pptx"
    ppt_valid_copy = fixture_dir / "ppt2010_valid_ui_audit.pptx"
    if ppt_valid_src.is_file():
        shutil.copy2(ppt_valid_src, ppt_valid_copy)

    summary: dict[str, Any] = {
        "fixture": str(fixture_pptx),
        "ppt_valid_fixture": str(ppt_valid_copy),
        "captures": {},
        "walkthroughs": {},
    }

    # 1. Capture live POWERPNT.EXE via craft-anything-cli native-window-capture
    if not args.skip_live:
        ppt_target = ppt_valid_copy if ppt_valid_copy.is_file() else fixture_pptx
        print("[ui-audit] native-window-capture POWERPNT.EXE...")
        try:
            ppt_cap = run_craft_json(
                [
                    "native-window-capture",
                    "--program",
                    str(POWERPNT_EXE),
                    "--args",
                    json.dumps([str(ppt_target)]),
                    "--output",
                    str(ui_dir / "powerpoint_craft_live.png"),
                    "--ui-tree",
                    str(ui_dir / "powerpoint_craft_ui_tree.json"),
                    "--wait-secs",
                    "16",
                ],
                timeout=90,
                allow_run=True,
            )
            summary["captures"]["powerpoint"] = {"ok": True, "summary": ppt_cap.get("summary", "")}
        except Exception as exc:
            summary["captures"]["powerpoint"] = {"ok": False, "error": str(exc)}

        # 2. Capture & walkthrough Lectern in Ribbon mode, then Classic mode (restoring user setting!)
        orig_style = _set_ui_style("ribbon")
        lectern_env = dict(os.environ)
        lectern_env["PYTHONPATH"] = str(SRC_ROOT)
        try:
            for mode, steps in (
                (
                    "ribbon",
                    [
                        {"action": "press", "element": "Insert"},
                        {"action": "press", "element": "Design"},
                        {"action": "press", "element": "Transition"},
                        {"action": "press", "element": "Animation"},
                        {"action": "press", "element": "Slide Show"},
                        {"action": "press", "element": "Reviewing"},
                        {"action": "press", "element": "View"},
                        {"action": "press", "element": "Home"},
                    ],
                ),
                (
                    "classic",
                    [
                        {"action": "press", "element": "Formats"},
                        {"action": "press", "element": "View"},
                        {"action": "press", "element": "Insert"},
                    ],
                ),
            ):
                _set_ui_style(mode)
                print(f"[ui-audit] native-window-capture Lectern ({mode})...")
                try:
                    cap = run_craft_json(
                        [
                            "native-window-capture",
                            "--program",
                            str(ATB_PY),
                            "--args",
                            json.dumps(["-m", "atboffice", "lectern", str(fixture_pptx)]),
                            "--output",
                            str(ui_dir / f"lectern_{mode}_craft_live.png"),
                            "--ui-tree",
                            str(ui_dir / f"lectern_{mode}_craft_ui_tree.json"),
                            "--wait-secs",
                            "12",
                        ],
                        timeout=90,
                        allow_run=True,
                    )
                    summary["captures"][f"lectern_{mode}"] = {
                        "ok": True,
                        "summary": cap.get("summary", ""),
                    }
                except Exception as exc:
                    summary["captures"][f"lectern_{mode}"] = {"ok": False, "error": str(exc)}

                print(f"[ui-audit] runtime-ui-walkthrough-record Lectern ({mode})...")
                # The window captured above may have saved a style of its own (#917).
                _set_ui_style(mode)
                summary["walkthroughs"][f"lectern_{mode}"] = _run_live_walkthrough(
                    [str(ATB_PY), "-m", "atboffice", "lectern", str(fixture_pptx)],
                    steps,
                    ui_dir,
                    f"lectern_{mode}",
                    wait_secs=14,
                    env=lectern_env,
                )
        finally:
            _set_ui_style(orig_style)

        # 3. Live walkthrough on POWERPNT.EXE switching main Ribbon tabs
        print("[ui-audit] runtime-ui-walkthrough-record POWERPNT.EXE...")
        summary["walkthroughs"]["powerpoint"] = _run_live_walkthrough(
            [str(POWERPNT_EXE), str(ppt_target)],
            [
                {"action": "press", "element": "插入"},
                {"action": "press", "element": "设计"},
                {"action": "press", "element": "切换"},
                {"action": "press", "element": "动画"},
                {"action": "press", "element": "幻灯片放映"},
                {"action": "press", "element": "审阅"},
                {"action": "press", "element": "视图"},
                {"action": "press", "element": "开始"},
            ],
            ui_dir,
            "powerpoint",
            wait_secs=16,
            max_nodes=2500,
        )

    # 4. Run updated extract_atboffice_ui.py (lectern) + diff_msoffice_ui.py + edit_actions_pptx.py
    ev_dir = WORK_ROOT / "ui_evidence"
    ev_dir.mkdir(parents=True, exist_ok=True)
    # Seed existing MS Office 2010 & ATBOffice sibling evidence JSONs so diff_msoffice_ui.py runs cleanly.
    existing_ev_dir = REPO_ROOT / "docs" / "clone" / "evidence" / "msoffice2010_ui"
    for seed_name in (
        "msoffice_word.json",
        "msoffice_excel.json",
        "msoffice_powerpoint.json",
        "atboffice_quire.json",
        "atboffice_ledger.json",
        "action_suites_report.json",
    ):
        seed_path = existing_ev_dir / seed_name
        if seed_path.is_file():
            shutil.copy2(seed_path, ev_dir / seed_name)
    if args.refresh_ms_uia and BASE_PY.is_file():
        print(
            "[ui-audit] Refreshing live MS Office 2010 PowerPoint UIA dump via extract_msoffice_ui.py..."
        )
        proc = subprocess.run(
            [
                str(BASE_PY),
                str(REPO_ROOT / "scripts" / "office_diff" / "extract_msoffice_ui.py"),
                "--apps",
                "powerpoint",
                "--out-dir",
                str(ev_dir),
                "--screenshots-dir",
                str(ui_dir / "msoffice_tabs"),
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=300,
        )
        summary["extract_msoffice_ui_rc"] = proc.returncode
        summary["extract_msoffice_ui_tail"] = (proc.stdout + "\n" + proc.stderr)[-800:]

    print("[ui-audit] Running extract_atboffice_ui.py --apps lectern...")
    env = dict(os.environ)
    env["QT_QPA_PLATFORM"] = "offscreen"
    env["PYTHONPATH"] = f"{SRC_ROOT};{REPO_ROOT / 'scripts'}"
    proc_atb = subprocess.run(
        [
            str(ATB_PY),
            str(REPO_ROOT / "scripts" / "office_diff" / "extract_atboffice_ui.py"),
            "--apps",
            "lectern",
            "--out-dir",
            str(ev_dir),
            "--screenshots-dir",
            str(ui_dir / "atboffice_tabs"),
        ],
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=180,
    )
    summary["extract_atboffice_ui_rc"] = proc_atb.returncode
    summary["extract_atboffice_ui_tail"] = (proc_atb.stdout + "\n" + proc_atb.stderr)[-800:]

    print("[ui-audit] Running diff_msoffice_ui.py (PowerPoint)...")
    if (ev_dir / "msoffice_powerpoint.json").is_file() and (
        ev_dir / "atboffice_lectern.json"
    ).is_file():
        proc_diff = subprocess.run(
            [
                str(ATB_PY),
                str(REPO_ROOT / "scripts" / "office_diff" / "diff_msoffice_ui.py"),
                "--evidence-dir",
                str(ev_dir),
                "--out-summary",
                str(WORK_ROOT / "ui_score_summary.json"),
                "--out-csv",
                str(WORK_ROOT / "ui_matrix.csv"),
            ],
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )
        summary["diff_msoffice_ui_rc"] = proc_diff.returncode
        summary["diff_msoffice_ui_tail"] = (proc_diff.stdout + "\n" + proc_diff.stderr)[-800:]

    print("[ui-audit] Running scripts/edit_actions_pptx.py...")
    suite_out = WORK_ROOT / "action_suite"
    suite_out.mkdir(parents=True, exist_ok=True)
    proc_suite = subprocess.run(
        [
            str(ATB_PY),
            str(REPO_ROOT / "scripts" / "edit_actions_pptx.py"),
            "--out-dir",
            str(suite_out),
            "--report-json",
            str(WORK_ROOT / "edit_actions_pptx_report.json"),
        ],
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=180,
    )
    summary["edit_actions_pptx_rc"] = proc_suite.returncode
    summary["edit_actions_pptx_tail"] = (proc_suite.stdout + "\n" + proc_suite.stderr)[-1000:]

    out_json = WORK_ROOT / "ui_audit_summary.json"
    out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[ui-audit] Wrote {out_json}")
    return 0


def _corpus_worker_main() -> int:
    """Long-lived JSONL worker: reads {path, tmp_dir}, opens/saves/checks XML, prints JSONL."""
    import lxml.etree as LET

    from atboffice.model.formats import WriteOptions
    from atboffice.modules.presentation.io.adapters import read_presentation, reader_for, writer_for
    from atboffice.modules.presentation.io.pptx_writer import write_pptx

    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        req = json.loads(line)
        if req.get("cmd") == "quit":
            break
        src = Path(req["path"])
        tmp_dir = Path(req["tmp_dir"])
        row: dict[str, Any] = {
            "file": src.name,
            "ext": src.suffix.lower(),
            "size_bytes": src.stat().st_size if src.exists() else 0,
            "status": "unknown",
            "error": "",
            "slide_count": 0,
            "shape_count": 0,
            "text_chars": 0,
            "blank_slide_count": 0,
            "warnings_count": 0,
            "elapsed_ms": 0,
            "roundtrip_ok": False,
            "roundtrip_error": "",
            "zip_valid": False,
            "xml_valid": False,
            "xml_error": "",
            "saved_path": "",
        }
        t0 = time.perf_counter()
        try:
            adapter = reader_for(src)
            if adapter is None:
                row["status"] = "unsupported_ext"
                row["error"] = f"No Presentation reader adapter for {src.suffix.lower()}"
            else:
                res = read_presentation(src)
                pres = res.model
                slides = getattr(pres, "slides", []) or []
                row["status"] = "ok"
                row["slide_count"] = len(slides)
                row["warnings_count"] = len(getattr(pres, "warnings", []) or [])
                total_shapes = 0
                total_chars = 0
                blank_slides = 0
                for sl in slides:
                    shapes = getattr(sl, "shapes", []) or []
                    total_shapes += len(shapes)
                    if not shapes:
                        blank_slides += 1
                    for sh in shapes:
                        tb = getattr(sh, "text", None)
                        if tb is not None:
                            for p in getattr(tb, "paragraphs", []) or []:
                                for run in getattr(p, "runs", []) or []:
                                    total_chars += len(getattr(run, "text", "") or "")
                row["shape_count"] = total_shapes
                row["text_chars"] = total_chars
                row["blank_slide_count"] = blank_slides

                # Round-trip save
                out_file = tmp_dir / f"rt_{abs(hash(src.name)) % 1000000}_{src.name}"
                try:
                    wadapter = writer_for(out_file)
                    if wadapter is not None:
                        wadapter.write(
                            pres, out_file, WriteOptions(extras={"format": src.suffix.lower()})
                        )
                    else:
                        write_pptx(pres, out_file, format=src.suffix.lower().lstrip("."))
                    row["roundtrip_ok"] = out_file.is_file() and out_file.stat().st_size > 0
                    row["saved_path"] = str(out_file)
                except Exception as exc:
                    row["roundtrip_error"] = f"{type(exc).__name__}: {exc}"[:300]

                # Validate ZIP & XML well-formedness
                if row["roundtrip_ok"]:
                    try:
                        with zipfile.ZipFile(out_file, "r") as zf:
                            bad = zf.testzip()
                            if bad is not None:
                                row["zip_valid"] = False
                                row["xml_error"] = f"Bad CRC member: {bad}"
                            else:
                                row["zip_valid"] = True
                                xml_ok = True
                                for info in zf.infolist():
                                    if info.filename.lower().endswith((".xml", ".rels")):
                                        raw = zf.read(info.filename)
                                        try:
                                            LET.fromstring(raw)
                                        except Exception as xexc:
                                            xml_ok = False
                                            row["xml_error"] = f"{info.filename}: {xexc}"[:300]
                                            break
                                row["xml_valid"] = xml_ok
                    except Exception as zexc:
                        row["zip_valid"] = False
                        row["xml_error"] = f"{type(zexc).__name__}: {zexc}"[:300]
        except Exception as exc:
            msg = f"{type(exc).__name__}: {exc}"[:300]
            low = msg.lower()
            if "encrypt" in low or "password" in low or "cipher" in low:
                row["status"] = "encrypted"
            elif "badzip" in low or "zip" in low or "xml" in low or "corrupt" in low:
                row["status"] = "corrupt_or_invalid"
            else:
                row["status"] = "open_error"
            row["error"] = msg
        row["elapsed_ms"] = int((time.perf_counter() - t0) * 1000)
        sys.stdout.write(json.dumps(row, ensure_ascii=False) + "\n")
        sys.stdout.flush()
    return 0


def _compare_archive_pair(orig: Path, saved: Path, timeout: int = 25) -> dict[str, Any]:
    try:
        payload = run_craft_json(
            [
                "core-archives-compare",
                "--left",
                str(orig),
                "--right",
                str(saved),
                "--max-rows",
                "100",
            ],
            timeout=timeout,
            allow_run=False,
        )
        return parse_archive_compare_output(payload)
    except Exception as exc:
        return {"ok": False, "error": str(exc)[:300], "critical_removed": [], "removed_sample": []}


def _run_corpus_batch_on_worker(
    files: list[Path], tmp_dir: Path, timeout_per_file: int
) -> list[dict[str, Any]]:
    """Run a batch of files through one persistent Python worker, respawning on crash/timeout."""
    results: list[dict[str, Any]] = []
    worker: subprocess.Popen[str] | None = None

    def _spawn() -> subprocess.Popen[str]:
        env = dict(os.environ)
        env["QT_QPA_PLATFORM"] = "offscreen"
        env["PYTHONPATH"] = str(SRC_ROOT)
        return subprocess.Popen(
            [str(ATB_PY), str(Path(__file__).resolve()), "_worker"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
        )

    def _stop() -> None:
        nonlocal worker
        if worker is None:
            return
        try:
            if worker.stdin:
                worker.stdin.write(json.dumps({"cmd": "quit"}) + "\n")
                worker.stdin.flush()
            worker.wait(timeout=3)
        except Exception:
            worker.kill()
        worker = None

    try:
        worker = _spawn()
        for src in files:
            if worker is None or worker.poll() is not None:
                worker = _spawn()
            req = json.dumps({"path": str(src), "tmp_dir": str(tmp_dir)}, ensure_ascii=False)
            assert worker.stdin is not None and worker.stdout is not None
            try:
                worker.stdin.write(req + "\n")
                worker.stdin.flush()
                fut_out: list[str] = []

                def _read_line() -> None:
                    assert worker is not None and worker.stdout is not None
                    fut_out.append(worker.stdout.readline())

                with concurrent.futures.ThreadPoolExecutor(max_workers=1) as ex:
                    f = ex.submit(_read_line)
                    f.result(timeout=timeout_per_file)
                line = fut_out[0].strip() if fut_out else ""
                if not line:
                    raise RuntimeError("Worker exited without output (crash)")
                row = json.loads(line)
            except concurrent.futures.TimeoutError:
                _kill_pids([worker.pid])
                worker = None
                row = {
                    "file": src.name,
                    "ext": src.suffix.lower(),
                    "size_bytes": src.stat().st_size if src.exists() else 0,
                    "status": "timeout",
                    "error": f"Exceeded {timeout_per_file}s timeout",
                    "roundtrip_ok": False,
                    "zip_valid": False,
                    "xml_valid": False,
                }
            except Exception as exc:
                if worker is not None:
                    _kill_pids([worker.pid])
                worker = None
                row = {
                    "file": src.name,
                    "ext": src.suffix.lower(),
                    "size_bytes": src.stat().st_size if src.exists() else 0,
                    "status": "crash",
                    "error": str(exc)[:300],
                    "roundtrip_ok": False,
                    "zip_valid": False,
                    "xml_valid": False,
                }

            saved_path_str = row.pop("saved_path", "")
            if row.get("roundtrip_ok") and saved_path_str:
                saved_path = Path(saved_path_str)
                cmp_res = _compare_archive_pair(src, saved_path, timeout=25)
                row["archive_compare_ok"] = cmp_res["ok"]
                row["parts_added"] = cmp_res.get("added", 0)
                row["parts_removed"] = cmp_res.get("removed", 0)
                row["parts_changed"] = cmp_res.get("changed", 0)
                row["parts_moved"] = cmp_res.get("moved", 0)
                row["parts_unchanged"] = cmp_res.get("unchanged", 0)
                crit = cmp_res.get("critical_removed", [])
                row["critical_removed_count"] = len(crit)
                row["critical_removed"] = ";".join(crit[:15])
                row["removed_sample"] = ";".join(cmp_res.get("removed_sample", [])[:15])
                try:
                    saved_path.unlink(missing_ok=True)
                except OSError:
                    pass
            else:
                row["archive_compare_ok"] = False
                row["parts_added"] = 0
                row["parts_removed"] = 0
                row["parts_changed"] = 0
                row["parts_moved"] = 0
                row["parts_unchanged"] = 0
                row["critical_removed_count"] = 0
                row["critical_removed"] = ""
                row["removed_sample"] = ""
            results.append(row)
    finally:
        _stop()
    return results


def cmd_corpus_sweep(args: argparse.Namespace) -> int:
    files = sorted(
        p for p in CORPUS_DIR.iterdir() if p.is_file() and p.suffix.lower() in PPT_EXTENSIONS
    )
    if args.limit > 0:
        files = files[: args.limit]
    print(f"[corpus-sweep] Found {len(files)} PowerPoint corpus files in {CORPUS_DIR}")

    tmp_dir = Path(tempfile.mkdtemp(prefix="atb-ppt-sweep-"))
    n_workers = max(1, min(args.workers, len(files) or 1))
    chunks: list[list[Path]] = [files[i::n_workers] for i in range(n_workers)]
    all_rows: list[dict[str, Any]] = []
    t0 = time.perf_counter()
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=n_workers) as pool:
            futs = [
                pool.submit(_run_corpus_batch_on_worker, ch, tmp_dir, args.timeout) for ch in chunks
            ]
            for fut in concurrent.futures.as_completed(futs):
                batch_rows = fut.result()
                all_rows.extend(batch_rows)
                print(
                    f"[corpus-sweep] Progress: {len(all_rows)}/{len(files)} completed ({time.perf_counter() - t0:.1f}s)"
                )
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    all_rows.sort(key=lambda r: r["file"])
    DEFAULT_CORPUS_CSV.parent.mkdir(parents=True, exist_ok=True)
    with DEFAULT_CORPUS_CSV.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=CORPUS_CSV_FIELDS)
        writer.writeheader()
        for r in all_rows:
            writer.writerow({k: r.get(k, "") for k in CORPUS_CSV_FIELDS})

    by_ext: dict[str, dict[str, int]] = defaultdict(lambda: Counter())  # type: ignore[assignment]
    status_counts = Counter()
    crit_prefix_counts = Counter()
    crit_files = 0
    rt_ok = 0
    xml_ok = 0
    for r in all_rows:
        st = str(r.get("status", ""))
        ext = str(r.get("ext", ""))
        status_counts[st] += 1
        by_ext[ext][st] += 1
        by_ext[ext]["total"] += 1
        if r.get("roundtrip_ok"):
            rt_ok += 1
            by_ext[ext]["roundtrip_ok"] += 1
        if r.get("xml_valid"):
            xml_ok += 1
        if int(r.get("critical_removed_count") or 0) > 0:
            crit_files += 1
            by_ext[ext]["critical_drop_files"] += 1
            for part in str(r.get("critical_removed", "")).split(";"):
                if not part:
                    continue
                prefix = "/".join(part.split("/")[:2])
                crit_prefix_counts[prefix] += 1

    summary = {
        "total_files": len(all_rows),
        "elapsed_secs": round(time.perf_counter() - t0, 2),
        "status_counts": dict(status_counts),
        "roundtrip_ok": rt_ok,
        "xml_valid": xml_ok,
        "critical_drop_files": crit_files,
        "critical_drop_prefixes": dict(crit_prefix_counts.most_common()),
        "by_ext": {ext: dict(cnt) for ext, cnt in sorted(by_ext.items())},
        "csv_path": str(DEFAULT_CORPUS_CSV),
    }
    WORK_ROOT.mkdir(parents=True, exist_ok=True)
    sum_path = WORK_ROOT / "corpus_sweep_summary.json"
    sum_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[corpus-sweep] Wrote {DEFAULT_CORPUS_CSV} and {sum_path}")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


def _load_corpus_csv(csv_path: Path) -> list[dict[str, Any]]:
    if not csv_path.is_file():
        return []
    with csv_path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def _apply_lectern_edits_and_save(src: Path, dst: Path) -> dict[str, Any]:
    """Open ``src`` via Lectern Control layer, perform edits, save to ``dst``, and verify round-trip."""
    from atboffice.control.commands import get_command_bus
    from atboffice.control.session import get_session_manager
    from atboffice.model.formats import WriteOptions
    from atboffice.modules.presentation.commands.session import LecternSession
    from atboffice.modules.presentation.io.adapters import read_presentation, writer_for

    t0 = time.perf_counter()
    res = read_presentation(src)
    pres = res.model
    orig_slides = len(pres.slides)
    if orig_slides == 0:
        raise ValueError("Presentation has 0 slides")

    sm = get_session_manager()
    bus = get_command_bus()
    session = sm.add(LecternSession(model=pres, path=src))
    sid = session.session_id
    edits_run: list[dict[str, Any]] = []
    try:
        # 1. Insert rectangle shape
        r1 = bus.execute(
            sid,
            "lectern.shape.insert",
            {
                "slide": 0,
                "type": "shape",
                "geom": "rect",
                "x": 36.0,
                "y": 36.0,
                "w": 160.0,
                "h": 42.0,
                "text": "ATB Edit Check",
                "name": "ATBEditCheckRect",
            },
            origin="script",
        )
        edits_run.append({"cmd": "lectern.shape.insert", "ok": r1.ok, "error": str(r1.error or "")})
        # 2. Set speaker notes
        r2 = bus.execute(
            sid,
            "lectern.notes.set",
            {"slide": 0, "text": "ATBOffice Lectern round-trip edit check note."},
            origin="script",
        )
        edits_run.append({"cmd": "lectern.notes.set", "ok": r2.ok, "error": str(r2.error or "")})
        # 3. Add review comment
        r3 = bus.execute(
            sid,
            "lectern.comment.add",
            {
                "slide": 0,
                "text": "ATBOffice Lectern edit verification comment",
                "author": "ATBAudit",
            },
            origin="script",
        )
        edits_run.append({"cmd": "lectern.comment.add", "ok": r3.ok, "error": str(r3.error or "")})
        # 4. Set transition with duration
        r4 = bus.execute(
            sid,
            "lectern.transition.set",
            {"slides": [0], "type": "fade", "speed": "med", "duration_ms": 750, "click": True},
            origin="script",
        )
        edits_run.append(
            {"cmd": "lectern.transition.set", "ok": r4.ok, "error": str(r4.error or "")}
        )

        dst.parent.mkdir(parents=True, exist_ok=True)
        wadapter = writer_for(dst)
        if wadapter is None:
            raise RuntimeError(f"No writer adapter for {dst.suffix}")
        wadapter.write(pres, dst, WriteOptions(extras={"format": dst.suffix.lower()}))
        return {
            "ok": all(e["ok"] for e in edits_run) and dst.is_file(),
            "orig_slides": orig_slides,
            "saved_slides": len(pres.slides),
            "edits": edits_run,
            "elapsed_ms": int((time.perf_counter() - t0) * 1000),
        }
    finally:
        sm.close(sid)


def _reopen_in_powerpoint_com(files: list[dict[str, Any]], out_json: Path) -> list[dict[str, Any]]:
    """Invoke BASE_PY with win32com + ModalDialogWatchdog to open saved decks in real POWERPNT.EXE."""
    helper_code = r"""
import json, sys, time, subprocess
from pathlib import Path
import pythoncom, win32com.client, win32gui, win32con
sys.path.insert(0, str(Path(sys.argv[1])))
from capture_msoffice import ModalDialogWatchdog, _launch_office_app, _quit_office_app, _find_main_hwnd, _capture_hwnd_printwindow, enable_dpi_awareness

enable_dpi_awareness()
items = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
out_path = Path(sys.argv[3])
shots_dir = Path(sys.argv[4])
shots_dir.mkdir(parents=True, exist_ok=True)
results = []

for it in items:
    fpath = Path(it["saved_path"])
    rec = dict(it)
    if not fpath.is_file():
        rec["reopen_status"] = "missing_saved_file"
        results.append(rec)
        continue
    pythoncom.CoInitialize()
    app = None
    pids = []
    pres = None
    watchdog = None
    t0 = time.perf_counter()
    try:
        app, pids = _launch_office_app("powerpoint")
        watchdog = ModalDialogWatchdog(pids)
        watchdog.start()
        pres = app.Presentations.Open(str(fpath), ReadOnly=True, Untitled=False, WithWindow=True)
        time.sleep(1.5)
        dialogs = list(getattr(watchdog, "dismissed", []) or [])
        repair_hit = any(any(k in str(d).lower() for k in ("修复", "repair", "problem", "损坏", "corrupt", "发现", "内容")) for d in dialogs)
        slide_count = int(pres.Slides.Count)
        rec["reopen_slide_count"] = slide_count
        rec["dialogs_seen"] = dialogs
        if repair_hit:
            rec["reopen_status"] = "repair_dialog_detected"
        elif it.get("expected_slides") is not None and slide_count != int(it["expected_slides"]):
            rec["reopen_status"] = "slide_count_mismatch"
        else:
            rec["reopen_status"] = "clean_open"
        hwnd = _find_main_hwnd("powerpoint", app, pids)
        if hwnd:
            try:
                img = _capture_hwnd_printwindow(hwnd)
                png = shots_dir / f"{fpath.stem}_reopened.png"
                img.save(png, "PNG")
                rec["reopen_png"] = str(png)
            except Exception as cap_exc:
                rec["capture_error"] = str(cap_exc)
    except Exception as exc:
        rec["reopen_status"] = "com_error"
        rec["com_error"] = str(exc)[:400]
        if watchdog is not None:
            rec["dialogs_seen"] = list(getattr(watchdog, "dismissed", []) or [])
    finally:
        if watchdog is not None:
            try:
                watchdog.stop()
            except Exception:
                pass
        try:
            if pres is not None:
                pres.Close()
        except Exception:
            pass
        try:
            _quit_office_app("powerpoint", app, pids)
        except Exception:
            pass
        pythoncom.CoUninitialize()
        rec["reopen_ms"] = int((time.perf_counter() - t0) * 1000)
    results.append(rec)
    print(f"[reopen] {rec['file']} -> {rec['reopen_status']} ({rec.get('reopen_slide_count')} slides, dialogs={len(rec.get('dialogs_seen', []))})")

out_path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
"""
    tmp_in = out_json.with_suffix(".in.json")
    tmp_in.write_text(json.dumps(files, ensure_ascii=False, indent=2), encoding="utf-8")
    shots_dir = WORK_ROOT / "tier2" / "reopen_shots"
    proc = subprocess.run(
        [
            str(BASE_PY),
            "-c",
            helper_code,
            str(REPO_ROOT / "scripts" / "office_diff"),
            str(tmp_in),
            str(out_json),
            str(shots_dir),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=600,
    )
    print(proc.stdout[-2000:])
    if proc.returncode != 0:
        print(proc.stderr[-1000:], file=sys.stderr)
    if out_json.is_file():
        return json.loads(out_json.read_text(encoding="utf-8"))
    return []


def cmd_tier2_visual_edit(args: argparse.Namespace) -> int:
    corpus_rows = _load_corpus_csv(DEFAULT_CORPUS_CSV)
    prior_refs = parse_prior_powerpoint_issues(PRIOR_DIFF_MD)
    manifest = select_tier2_decks(corpus_rows, prior_refs, target_total=args.target_total)
    if args.limit > 0:
        manifest = manifest[: args.limit]
    WORK_ROOT.mkdir(parents=True, exist_ok=True)
    manifest_path = WORK_ROOT / "tier2_manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[tier2] Selected {len(manifest)} decks -> {manifest_path}")

    # 1. Canvas capture via ATBOffice capture.py + diff against existing MS Office 2010 canvas baselines
    canvas_dir = WORK_ROOT / "tier2" / "canvas"
    atb_canvas_dir = canvas_dir / "atboffice"
    ms_canvas_dir = canvas_dir / "msoffice"
    diff_dir = canvas_dir / "diff"
    for d in (atb_canvas_dir, ms_canvas_dir, diff_dir):
        d.mkdir(parents=True, exist_ok=True)

    from scripts.office_diff.models import DocumentTarget

    visual_results: list[dict[str, Any]] = []
    # Reuse existing MS Office 2010 canvas PNG baselines if present
    existing_ms_roots = [
        REPO_ROOT / "screenshots" / "msoffice2010_audit" / "msoffice" / "powerpoint",
        REPO_ROOT / "screenshots" / "msoffice2010_big_files" / "msoffice" / "powerpoint",
        REPO_ROOT / "screenshots" / "msoffice2010_full_corpus" / "msoffice" / "powerpoint",
    ]
    missing_ms_targets: list[dict[str, Any]] = []

    for idx, entry in enumerate(manifest, start=1):
        fname = entry["file"]
        src = Path(entry["path"])
        ms_png = ms_canvas_dir / f"{fname}.png"
        if not ms_png.is_file():
            for root in existing_ms_roots:
                cand = root / f"{fname}.png"
                if cand.is_file():
                    shutil.copy2(cand, ms_png)
                    break
        if (
            not ms_png.is_file()
            and src.suffix.lower() in (".pptx", ".potx", ".ppsx", ".pptm")
            and "cve-" not in fname.lower()
        ):
            missing_ms_targets.append({"file": fname, "path": str(src), "app": "powerpoint"})

    # Capture any missing MS Office 2010 canvas baselines via BASE_PY capture_msoffice helper
    if missing_ms_targets and not args.skip_ms_live:
        print(
            f"[tier2] Capturing {len(missing_ms_targets)} new MS Office 2010 canvas baselines via COM..."
        )
        cap_code = r"""
import json, sys, time
from pathlib import Path
import pythoncom, win32gui
sys.path.insert(0, str(Path(sys.argv[1])))
from capture_msoffice import (
    ModalDialogWatchdog, _launch_office_app, _quit_office_app,
    _find_main_hwnd, _find_canvas_hwnd, _capture_hwnd_printwindow, _position_window, enable_dpi_awareness
)
enable_dpi_awareness()
targets = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
out_dir = Path(sys.argv[3])
out_dir.mkdir(parents=True, exist_ok=True)
for t in targets:
    pythoncom.CoInitialize()
    app, pids, pres, wd = None, [], None, None
    try:
        app, pids = _launch_office_app("powerpoint")
        wd = ModalDialogWatchdog(pids)
        wd.start()
        pres = app.Presentations.Open(t["path"], ReadOnly=True, Untitled=False, WithWindow=True)
        hwnd = _find_main_hwnd("powerpoint", app, pids)
        if hwnd:
            _position_window(hwnd, 1280, 800)
            time.sleep(1.2)
            canvas = _find_canvas_hwnd(hwnd, "powerpoint") or hwnd
            img = _capture_hwnd_printwindow(canvas)
            img.save(out_dir / f"{t['file']}.png", "PNG")
            print(f"[ms-cap] OK {t['file']} ({img.size[0]}x{img.size[1]})")
    except Exception as exc:
        print(f"[ms-cap] FAIL {t['file']}: {exc}")
    finally:
        if wd:
            try: wd.stop()
            except Exception: pass
        if pres:
            try: pres.Close()
            except Exception: pass
        try: _quit_office_app("powerpoint", app, pids)
        except Exception: pass
        pythoncom.CoUninitialize()
"""
        t_in = WORK_ROOT / "tier2_missing_ms.json"
        t_in.write_text(
            json.dumps(missing_ms_targets, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        proc = subprocess.run(
            [
                str(BASE_PY),
                "-c",
                cap_code,
                str(REPO_ROOT / "scripts" / "office_diff"),
                str(t_in),
                str(ms_canvas_dir),
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=900,
        )
        print(proc.stdout[-2000:])

    # Capture ATBOffice canvas PNGs via isolated subprocesses (resuming existing PNGs, 4 workers)
    from PySide6.QtGui import QImage

    from scripts.office_diff.capture import run_isolated_capture

    records_by_file: dict[str, dict[str, Any]] = {}
    to_capture: list[tuple[int, dict[str, Any], Path, tuple[int, int]]] = []
    for idx, entry in enumerate(manifest, start=1):
        fname = entry["file"]
        src = Path(entry["path"])
        ms_png = ms_canvas_dir / f"{fname}.png"
        atb_png = atb_canvas_dir / "powerpoint" / f"{fname}.png"
        vp = (1280, 800)
        if ms_png.is_file():
            mimg = QImage(str(ms_png))
            if not mimg.isNull() and mimg.width() > 100 and mimg.height() > 100:
                vp = (mimg.width(), mimg.height())
        if atb_png.is_file() and atb_png.stat().st_size > 0:
            records_by_file[fname] = {
                "file": fname,
                "path": str(src),
                "category": entry["category"],
                "prior_issue": entry["prior_issue"],
                "atb_status": "captured",
                "atb_error": "",
                "ms_png_exists": ms_png.is_file(),
                "atb_png": str(atb_png),
                "ms_png": str(ms_png) if ms_png.is_file() else "",
            }
        else:
            to_capture.append((idx, entry, ms_png, vp))

    print(
        f"[tier2] ATBOffice canvas: {len(records_by_file)} resumed, {len(to_capture)} to capture (4 workers)",
        flush=True,
    )

    def _cap_one(item: tuple[int, dict[str, Any], Path, tuple[int, int]]) -> dict[str, Any]:
        idx, entry, ms_png, vp = item
        fname = entry["file"]
        src = Path(entry["path"])
        target = DocumentTarget(
            file=fname,
            path=src,
            app="powerpoint",
            format=src.suffix.lower().lstrip("."),
            expected_status="ok",
            is_supported=src.suffix.lower() in (".pptx", ".potx", ".ppsx", ".pptm"),
        )
        cap = run_isolated_capture(
            target, atb_canvas_dir, timeout=60, canvas_only=True, viewport_size=vp
        )
        atb_png = atb_canvas_dir / "powerpoint" / f"{fname}.png"
        print(f"[tier2-cap] ({idx}/{len(manifest)}) {cap.status} {fname}", flush=True)
        return {
            "file": fname,
            "path": str(src),
            "category": entry["category"],
            "prior_issue": entry["prior_issue"],
            "atb_status": cap.status,
            "atb_error": cap.error or "",
            "ms_png_exists": ms_png.is_file(),
            "atb_png": str(atb_png) if atb_png.is_file() else "",
            "ms_png": str(ms_png) if ms_png.is_file() else "",
        }

    if to_capture:
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            for rec in pool.map(_cap_one, to_capture):
                records_by_file[rec["file"]] = rec

    visual_results = [records_by_file[e["file"]] for e in manifest]

    # Vectorized numpy/PIL batch scoring & diff heatmap generation via BASE_PY (<5s total)
    pairs = [
        {
            "file": r["file"],
            "ms_png": r["ms_png"],
            "atb_png": r["atb_png"],
            "diff_png": str(diff_dir / f"{r['file']}_diff.png"),
        }
        for r in visual_results
        if r.get("atb_status") == "captured" and r.get("ms_png") and r.get("atb_png")
    ]
    if pairs:
        print(f"[tier2-score] Scoring {len(pairs)} pairs via BASE_PY numpy...", flush=True)
        score_code = r"""
import json, sys
from pathlib import Path
import numpy as np
from PIL import Image

pairs = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
out_path = Path(sys.argv[2])
results = {}
for p in pairs:
    try:
        im_a = Image.open(p["ms_png"]).convert("RGB")
        im_b = Image.open(p["atb_png"]).convert("RGB")
        if im_a.size != im_b.size:
            im_b = im_b.resize(im_a.size, Image.BILINEAR)
        a = np.asarray(im_a, dtype=np.float32)
        b = np.asarray(im_b, dtype=np.float32)
        diff = np.abs(a - b)
        mae = float(diff.mean())
        mae_sim = max(0.0, 1.0 - mae / 255.0)
        # Foreground mask: non-near-white pixels (or differing by >25 from slide background median)
        bg_a = np.median(a.reshape(-1, 3), axis=0)
        bg_b = np.median(b.reshape(-1, 3), axis=0)
        fg_a = np.linalg.norm(a - bg_a, axis=2) > 22.0
        fg_b = np.linalg.norm(b - bg_b, axis=2) > 22.0
        fg_union = fg_a | fg_b
        if int(fg_union.sum()) > 0:
            fg_match = (diff.mean(axis=2) <= 32.0) & fg_union
            fg_score = float(fg_match.sum()) / float(fg_union.sum())
        else:
            fg_score = 1.0 if mae <= 10.0 else 0.0
        # Coarse RGB histogram cosine similarity (16 bins per channel)
        ha = np.concatenate([np.histogram(a[:, :, c], bins=16, range=(0, 256))[0] for c in range(3)]).astype(np.float64)
        hb = np.concatenate([np.histogram(b[:, :, c], bins=16, range=(0, 256))[0] for c in range(3)]).astype(np.float64)
        denom = float(np.linalg.norm(ha) * np.linalg.norm(hb))
        ch = float(np.dot(ha, hb) / denom) if denom > 0 else 1.0
        # Save compact diff heatmap PNG (side-by-side: MS | ATB | heatmap)
        heat = np.clip(diff.mean(axis=2) * 3.0, 0, 255).astype(np.uint8)
        rgb_heat = np.stack([heat, np.zeros_like(heat), 255 - heat], axis=2)
        dp = Path(p["diff_png"])
        if not dp.is_file():
            Image.fromarray(rgb_heat).save(dp, "PNG")
        results[p["file"]] = {
            "fg_score": round(fg_score, 4),
            "mae_sim": round(mae_sim, 4),
            "color_hist": round(ch, 4),
            "diff_png": str(dp),
        }
    except Exception as exc:
        results[p["file"]] = {"diff_error": str(exc)[:200]}
out_path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
print(f"[tier2-score] Scored {len(results)} pairs.")
"""
        sc_in = WORK_ROOT / "tier2_score_in.json"
        sc_out = WORK_ROOT / "tier2_score_out.json"
        sc_in.write_text(json.dumps(pairs, ensure_ascii=False, indent=2), encoding="utf-8")
        sc_proc = subprocess.run(
            [str(BASE_PY), "-c", score_code, str(sc_in), str(sc_out)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )
        print(sc_proc.stdout.strip(), flush=True)
        if sc_out.is_file():
            sc_map = json.loads(sc_out.read_text(encoding="utf-8"))
            for r in visual_results:
                if r["file"] in sc_map:
                    r.update(sc_map[r["file"]])

    # 2. Craft-anything-cli live native-window-capture on a representative 12-deck subset (full window + UIA)
    craft_live_results: list[dict[str, Any]] = []
    if not args.skip_ms_live:
        live_sample = [e for e in manifest if e["ext"] in (".pptx", ".potx", ".ppsx", ".pptm")][:12]
        live_ppt_dir = WORK_ROOT / "tier2" / "craft_live" / "powerpoint"
        live_lec_dir = WORK_ROOT / "tier2" / "craft_live" / "lectern"
        live_ppt_dir.mkdir(parents=True, exist_ok=True)
        live_lec_dir.mkdir(parents=True, exist_ok=True)
        for idx, entry in enumerate(live_sample, start=1):
            fname = entry["file"]
            src = Path(entry["path"])
            stem = Path(fname).stem[:60]
            print(
                f"[tier2-live] ({idx}/{len(live_sample)}) craft-anything native-window-capture {fname}",
                flush=True,
            )
            lr: dict[str, Any] = {"file": fname, "category": entry["category"]}
            for label, exe, wait_s, out_sub in (
                ("powerpoint", POWERPNT_EXE, 8, live_ppt_dir),
                ("lectern", LECTERN_EXE, 7, live_lec_dir),
            ):
                out_png = out_sub / f"{idx:02d}_{stem}.png"
                if out_png.is_file() and out_png.stat().st_size > 0:
                    lr[f"{label}_ok"] = True
                    lr[f"{label}_summary"] = "resumed"
                    continue
                try:
                    c_out = run_craft_json(
                        [
                            "native-window-capture",
                            "--program",
                            str(ATB_PY) if label == "lectern" else str(exe),
                            "--args",
                            json.dumps(
                                ["-m", "atboffice", "lectern", str(src)]
                                if label == "lectern"
                                else [str(src)]
                            ),
                            "--output",
                            str(out_png),
                            "--ui-tree",
                            str(out_sub / f"{idx:02d}_{stem}.uia.json"),
                            "--wait-secs",
                            str(11 if label == "lectern" else wait_s + 2),
                        ],
                        timeout=75,
                        allow_run=True,
                    )
                    lr[f"{label}_ok"] = True
                    lr[f"{label}_summary"] = str(c_out.get("summary", ""))
                except Exception as exc:
                    lr[f"{label}_ok"] = False
                    lr[f"{label}_error"] = str(exc)[:250]
            craft_live_results.append(lr)

    # 3. Edit -> Save -> core-archives-compare -> Reopen in live POWERPNT.EXE (~14 decks)
    edit_dir = WORK_ROOT / "tier2" / "edited"
    edit_dir.mkdir(parents=True, exist_ok=True)
    edit_candidates: list[dict[str, Any]] = []
    # Include edit_actions_pptx.py output first if present
    suite_pptx = WORK_ROOT / "action_suite" / "action_suite.pptx"
    if suite_pptx.is_file():
        edit_candidates.append(
            {
                "file": "action_suite.pptx",
                "saved_path": str(suite_pptx),
                "source": "edit_actions_pptx.py",
                "expected_slides": None,
                "edit_ok": True,
                "archive_compare_ok": False,
                "critical_removed": [],
            }
        )
    # Pick diverse valid real corpus decks for edit-and-reopen
    picked_edit: list[dict[str, Any]] = []
    want_cats = (
        "prior:P-02",
        "prior:P-03",
        "prior:P-07",
        "prior:P-09",
        "prior:P-12",
        "prior:P-14",
        "ext:potx",
        "ext:ppsx",
        "ext:pptm",
        "cat:chart",
        "cat:table",
        "cat:comments_notes",
        "cat:animation_transition",
    )
    used_edit: set[str] = set()
    for wc in want_cats:
        for e in manifest:
            if e["file"] in used_edit:
                continue
            if e["category"] == wc and e["ext"] in (".pptx", ".potx", ".ppsx", ".pptm"):
                used_edit.add(e["file"])
                picked_edit.append(e)
                break
    # Apply edits in Lectern
    for idx, entry in enumerate(picked_edit, start=1):
        src = Path(entry["path"])
        dst = edit_dir / f"edited_{idx:02d}_{entry['file']}"
        print(f"[tier2-edit] ({idx}/{len(picked_edit)}) Editing {entry['file']} -> {dst.name}")
        erec: dict[str, Any] = {
            "file": entry["file"],
            "category": entry["category"],
            "source": str(src),
            "saved_path": str(dst),
        }
        try:
            eres = _apply_lectern_edits_and_save(src, dst)
            erec["edit_ok"] = eres["ok"]
            erec["expected_slides"] = eres["saved_slides"]
            erec["edits"] = eres["edits"]
            cmp_res = _compare_archive_pair(src, dst, timeout=25)
            erec["archive_compare_ok"] = cmp_res["ok"]
            erec["parts_removed"] = cmp_res.get("removed", 0)
            erec["critical_removed"] = cmp_res.get("critical_removed", [])
        except Exception as exc:
            erec["edit_ok"] = False
            erec["edit_error"] = f"{type(exc).__name__}: {exc}"[:300]
        edit_candidates.append(erec)

    reopen_results: list[dict[str, Any]] = []
    if not args.skip_ms_live:
        to_reopen = [e for e in edit_candidates if e.get("edit_ok")]
        reopen_results = _reopen_in_powerpoint_com(to_reopen, WORK_ROOT / "tier2_edit_reopen.json")
    else:
        (WORK_ROOT / "tier2_edit_reopen.json").write_text(
            json.dumps(edit_candidates, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    (WORK_ROOT / "tier2_visual_results.json").write_text(
        json.dumps(visual_results, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (WORK_ROOT / "tier2_craft_live_results.json").write_text(
        json.dumps(craft_live_results, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(
        f"[tier2] Done. visual={len(visual_results)}, craft_live={len(craft_live_results)}, reopen={len(reopen_results)}"
    )
    return 0


def cmd_report(args: argparse.Namespace) -> int:
    def _load(p: Path) -> Any:
        return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}

    ui_score = _load(WORK_ROOT / "ui_score_summary.json")
    ui_audit = _load(WORK_ROOT / "ui_audit_summary.json")
    suite = _load(WORK_ROOT / "edit_actions_pptx_report.json")
    corpus = _load(WORK_ROOT / "corpus_sweep_summary.json")
    visual = _load(WORK_ROOT / "tier2_visual_results.json") or []
    reopen = _load(WORK_ROOT / "tier2_edit_reopen.json") or []
    craft_live = _load(WORK_ROOT / "tier2_craft_live_results.json") or []

    ppt_ui = (ui_score.get("apps") or {}).get("powerpoint") or {}
    ui_pct = float(ppt_ui.get("score_pct", 0.0))
    ui_p0 = len(ppt_ui.get("p0_blockers") or [])
    reopen_bad = sum(1 for r in reopen if r.get("reopen_status") not in ("clean_open", None))
    crit_drops = int(corpus.get("critical_drop_files", 0))
    verdict, reasons = compute_shippability_verdict(
        ui_p0_blockers=ui_p0,
        ui_score_pct=ui_pct,
        tier2_broken_count=args.broken_count,
        reopen_repair_or_fail_count=reopen_bad,
        critical_drop_file_count=crit_drops,
    )

    summary = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "verdict": verdict,
        "verdict_reasons": reasons,
        "ui_parity": ppt_ui,
        "ui_audit_live": ui_audit,
        "edit_actions_suite": {
            "ok": suite.get("ok"),
            "steps_passed": suite.get("steps_passed"),
            "steps_total": suite.get("steps_total"),
            "roundtrip_passed": suite.get("roundtrip_passed"),
            "roundtrip_total": suite.get("roundtrip_total"),
            "fallback_toasts": suite.get("fallback_toasts"),
        },
        "corpus_844": corpus,
        "tier2_visual_count": len(visual),
        "tier2_craft_live_count": len(craft_live),
        "tier2_edit_reopen_summary": dict(
            Counter(r.get("reopen_status", "unknown") for r in reopen)
        ),
    }
    DEFAULT_SUMMARY_JSON.parent.mkdir(parents=True, exist_ok=True)
    DEFAULT_SUMMARY_JSON.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    # Initialize & write a brief into local .cany project via craft-anything-cli
    try:
        DEFAULT_CANY.parent.mkdir(parents=True, exist_ok=True)
        run_craft_json(
            [
                "--project",
                str(DEFAULT_CANY),
                "core-brief-write",
                "--purpose",
                "Compare ATBOffice Lectern (post-v1.2.0 MVC refactor) against Microsoft PowerPoint 2010 (Office14).",
                "--question",
                f"Parity verdict: {verdict}. UI {ui_pct:.2f}% ({ui_p0} P0 blockers), corpus {corpus.get('total_files', 0)} files ({crit_drops} critical-drop files), edit-reopen failures={reopen_bad}, Tier-2 BROKEN={args.broken_count}.",
            ],
            timeout=30,
        )
    except Exception as exc:
        print(f"[report] Note: .cany brief write skipped: {exc}")

    print(f"[report] Wrote {DEFAULT_SUMMARY_JSON} | Verdict: {verdict}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="PowerPoint 2010 vs Lectern craft-anything-cli diff runner"
    )
    sub = parser.add_subparsers(dest="subcommand", required=True)

    p_ui = sub.add_parser("ui-audit")
    p_ui.add_argument("--skip-live", action="store_true")
    p_ui.add_argument("--refresh-ms-uia", action="store_true")
    p_ui.set_defaults(func=cmd_ui_audit)

    p_sw = sub.add_parser("corpus-sweep")
    p_sw.add_argument("--workers", type=int, default=4)
    p_sw.add_argument("--timeout", type=int, default=25)
    p_sw.add_argument("--limit", type=int, default=0)
    p_sw.set_defaults(func=cmd_corpus_sweep)

    p_t2 = sub.add_parser("tier2-visual-edit")
    p_t2.add_argument("--target-total", type=int, default=55)
    p_t2.add_argument("--limit", type=int, default=0)
    p_t2.add_argument("--skip-ms-live", action="store_true")
    p_t2.set_defaults(func=cmd_tier2_visual_edit)

    p_rp = sub.add_parser("report")
    p_rp.add_argument("--broken-count", type=int, default=0)
    p_rp.set_defaults(func=cmd_report)

    p_wk = sub.add_parser("_worker")
    p_wk.set_defaults(func=lambda _args: _corpus_worker_main())
    return parser


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(line_buffering=True)
    parser = build_parser()
    args = parser.parse_args()
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
