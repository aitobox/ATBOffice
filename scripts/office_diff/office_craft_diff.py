#!/usr/bin/env python3
# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial
# ruff: noqa: E402, E501
"""Generalized Microsoft Office 2010 vs. ATBOffice diff runner powered by craft-anything-cli.

Supports all three apps via ``--app word|excel|powerpoint``:
    ui-audit          Live UIA/window captures + walkthroughs on Origin Office and ATBOffice
                      (Ribbon & Classic), plus extract_atboffice_ui/diff_msoffice_ui and
                      edit_actions_{docx,xlsx,pptx}.py.
    corpus-sweep      Parallel headless open/round-trip sweep across tests/docs/full_corpus/<app>/
                      with ZIP/XML checks and craft-anything-cli core-archives-compare.
    tier2-visual-edit Curated ~55-file visual comparison (Origin Office vs. ATBOffice + numpy/PIL
                      scoring) and ATBOffice edit -> save -> live Origin Office COM reopen check.
    report            Emit docs/clone/YYYY-MM-DD-<app>-clone-summary.json and write a .cany brief.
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
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import unquote

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
SRC_ROOT = REPO_ROOT / "src"
if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.office_diff.asset_links import to_docs_cdn_url
from scripts.office_diff.freshness import (  # noqa: E402
    code_fingerprint,
    is_fresh,
    unreadable_parts,
    write_stamp,
)


def _detect_base_python() -> Path:
    env = os.environ.get("BASE_PY")
    if env:
        return Path(env)
    exe = Path(sys.executable)
    if exe.parent.parent.name.lower() == "envs":
        cand = exe.parent.parent.parent / ("python.exe" if os.name == "nt" else "python")
        if cand.is_file():
            return cand
    found = shutil.which("python")
    return Path(found) if found else exe


def _detect_office_dir() -> Path:
    env = os.environ.get("OFFICE_DIR")
    if env:
        return Path(env)
    candidates = (
        Path(r"C:\Program Files (x86)\Microsoft Office\Office14"),
        Path(r"C:\Program Files\Microsoft Office\Office14"),
    )
    for cand in candidates:
        if cand.is_dir():
            return cand
    return candidates[0]


DEFAULT_CRAFT_CLI = Path(
    os.environ.get("CRAFT_CLI") or shutil.which("craft-anything-cli") or "craft-anything-cli.exe"
)
DEFAULT_OFFICE_DIR = _detect_office_dir()
BASE_PY = _detect_base_python()
ATB_PY = Path(os.environ.get("ATB_PY") or sys.executable)
PRIOR_DIFF_MD = REPO_ROOT / "docs" / "clone" / "2026-12-15-msoffice2010-clone.md"

#: Name of the file that says which code made a directory's results.
STAMP_NAME = ".{}_code_stamp"

CORPUS_CSV_FIELDS: tuple[str, ...] = (
    "app",
    "file",
    "ext",
    "size_bytes",
    "status",
    "error",
    "unit_count",
    "object_count",
    "text_chars",
    "blank_unit_count",
    "warnings_count",
    "elapsed_ms",
    "roundtrip_ok",
    "roundtrip_error",
    "zip_valid",
    "xml_valid",
    "xml_error",
    "archive_compare_mode",
    "archive_compare_ok",
    "archive_compare_error",
    "parts_added",
    "parts_removed",
    "parts_changed",
    "parts_moved",
    "parts_unchanged",
    "critical_removed_count",
    "critical_removed",
    "source_corrupt_parts",
    "removed_sample",
)


@dataclass(frozen=True)
class AppProfile:
    """Static configuration describing one Office 2010 <-> ATBOffice editor pair."""

    key: str
    display_name: str
    atb_name: str
    atb_cli_arg: str
    office_exe_name: str
    com_prog_id: str
    corpus_subdir: str
    primary_ext: str
    all_extensions: tuple[str, ...]
    ooxml_extensions: tuple[str, ...]
    critical_part_prefixes: tuple[str, ...]
    edit_actions_script: str
    prior_section_start: str
    prior_section_end: str
    prior_issue_prefix: str
    feature_keywords: dict[str, tuple[str, ...]]
    ribbon_tabs_en: tuple[str, ...]
    ribbon_tabs_zh: tuple[str, ...]
    classic_menus_en: tuple[str, ...]
    unit_label: str


APP_PROFILES: dict[str, AppProfile] = {
    "word": AppProfile(
        key="word",
        display_name="Word",
        atb_name="Quire",
        atb_cli_arg="quire",
        office_exe_name="WINWORD.EXE",
        com_prog_id="Word.Application",
        corpus_subdir="word",
        primary_ext=".docx",
        all_extensions=(".docx", ".dotx", ".docm", ".dotm", ".doc", ".dot"),
        ooxml_extensions=(".docx", ".dotx", ".docm", ".dotm"),
        critical_part_prefixes=(
            "word/media/",
            "word/charts/",
            "word/diagrams/",
            "word/embeddings/",
            "word/activeX/",
            "word/vbaProject.bin",
            "word/document.xml",
            "word/styles.xml",
            "word/numbering.xml",
            "word/header",
            "word/footer",
            "word/comments.xml",
            "word/footnotes.xml",
            "word/endnotes.xml",
            "word/theme/",
        ),
        edit_actions_script="scripts/edit_actions_docx.py",
        prior_section_start="### 4.1 Word",
        prior_section_end="### 4.2 Excel",
        prior_issue_prefix="W",
        feature_keywords={
            "table": ("table", "tbl", "grid"),
            "math_omml": ("math", "omml", "eqn", "equation", "nary"),
            "comment_track": ("comment", "redline", "track", "revision", "accept", "reject"),
            "header_footer": ("header", "footer", "hf", "footnote", "endnote"),
            "image_drawing": ("image", "img", "pic", "draw", "shape", "wordart", "textbox", "ole"),
            "cjk_rtl": ("cjk", "rtl", "bidi", "arabic", "hebrew", "chinese", "japanese"),
            "list_bullet": ("bullet", "list", "num", "numbering", "outline"),
            "style_border": ("style", "border", "theme", "gradient", "shading", "dstrike"),
        },
        ribbon_tabs_en=(
            "Home",
            "Insert",
            "Page Layout",
            "References",
            "Mailings",
            "Review",
            "View",
        ),
        ribbon_tabs_zh=("开始", "插入", "页面布局", "引用", "邮件", "审阅", "视图"),
        classic_menus_en=("Format", "Insert", "Tools", "Table", "View"),
        unit_label="paragraphs",
    ),
    "excel": AppProfile(
        key="excel",
        display_name="Excel",
        atb_name="Ledger",
        atb_cli_arg="ledger",
        office_exe_name="EXCEL.EXE",
        com_prog_id="Excel.Application",
        corpus_subdir="excel",
        primary_ext=".xlsx",
        all_extensions=(".xlsx", ".xltx", ".xlsm", ".xltm"),
        ooxml_extensions=(".xlsx", ".xltx", ".xlsm", ".xltm"),
        critical_part_prefixes=(
            "xl/media/",
            "xl/charts/",
            "xl/drawings/",
            "xl/diagrams/",
            "xl/embeddings/",
            "xl/activeX/",
            "xl/vbaProject.bin",
            "xl/workbook.xml",
            "xl/worksheets/sheet",
            "xl/styles.xml",
            "xl/sharedStrings.xml",
            "xl/pivotTables/",
            "xl/pivotCache/",
            "xl/tables/",
            "xl/slicers/",
            "xl/timelines/",
            "xl/comments",
            "xl/theme/",
        ),
        edit_actions_script="scripts/edit_actions_xlsx.py",
        prior_section_start="### 4.2 Excel",
        prior_section_end="### 4.3 PowerPoint",
        prior_issue_prefix="X",
        feature_keywords={
            "chart": ("chart", "graph", "pie", "scatter", "bar", "line", "spark"),
            "formula": ("formula", "func", "calc", "sum", "vlookup", "array", "named"),
            "pivot": ("pivot", "pt", "slicer"),
            "conditional_fmt": ("cond", "cf", "format", "style", "border", "gradient", "fill"),
            "merge_wrap": ("merge", "wrap", "align", "span", "width", "height"),
            "cjk": ("cjk", "chinese", "japanese", "korean", "ea"),
            "comment": ("comment", "note", "hyperlink", "link"),
            "freeze_filter": ("freeze", "filter", "sort", "table", "autofilter", "validation"),
        },
        ribbon_tabs_en=("Home", "Insert", "Page Layout", "Formulas", "Data", "Review", "View"),
        ribbon_tabs_zh=("开始", "插入", "页面布局", "公式", "数据", "审阅", "视图"),
        classic_menus_en=("Format", "Insert", "Data", "Tools", "View"),
        unit_label="sheets",
    ),
    "powerpoint": AppProfile(
        key="powerpoint",
        display_name="PowerPoint",
        atb_name="Lectern",
        atb_cli_arg="lectern",
        office_exe_name="POWERPNT.EXE",
        com_prog_id="PowerPoint.Application",
        corpus_subdir="powerpoint",
        primary_ext=".pptx",
        all_extensions=(".pptx", ".potx", ".ppsx", ".pptm", ".ppsm", ".potm"),
        ooxml_extensions=(".pptx", ".potx", ".ppsx", ".pptm", ".ppsm", ".potm"),
        critical_part_prefixes=(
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
        ),
        edit_actions_script="scripts/edit_actions_pptx.py",
        prior_section_start="### 4.3 PowerPoint",
        prior_section_end="### 4.4 Cross-App",
        prior_issue_prefix="P",
        feature_keywords={
            "chart": ("chart", "graph", "scatter", "pie"),
            "table": ("table", "tbl"),
            "smartart": ("smartart", "diagram", "dgm"),
            "cjk": ("cjk", "vert", "chinese", "japanese", "korean", "ea"),
            "gradient_3d": ("3d", "scene3d", "grad", "shadow", "warp", "extrusion"),
            "animation_transition": ("anim", "trans", "fade", "wipe", "fly"),
            "comments_notes": ("comment", "note", "footer", "header"),
        },
        ribbon_tabs_en=(
            "Home",
            "Insert",
            "Design",
            "Transitions",
            "Animations",
            "Slide Show",
            "Review",
            "View",
        ),
        ribbon_tabs_zh=("开始", "插入", "设计", "切换", "动画", "幻灯片放映", "审阅", "视图"),
        classic_menus_en=("Format", "View", "Insert"),
        unit_label="slides",
    ),
}


def get_app_profile(app: str) -> AppProfile:
    """Return the AppProfile for ``word``, ``excel``, or ``powerpoint``."""
    key = app.strip().lower()
    if key not in APP_PROFILES:
        valid = ", ".join(sorted(APP_PROFILES))
        raise ValueError(f"Unsupported app {app!r}; expected one of: {valid}")
    return APP_PROFILES[key]


def is_critical_part(app: str, part_path: str) -> bool:
    """Return True if an OOXML archive member path represents high-value content for ``app``."""
    profile = get_app_profile(app)
    norm = part_path.replace("\\", "/").lstrip("/")
    return any(norm.startswith(prefix) for prefix in profile.critical_part_prefixes)


def _extract_entry_path(entry: Any) -> str:
    if isinstance(entry, str):
        return entry
    if isinstance(entry, dict):
        for key in ("path", "name", "from", "left", "old_path", "file"):
            val = entry.get(key)
            if val:
                return str(val)
    return str(entry)


def parse_archive_compare_output(app: str, payload: dict[str, Any]) -> dict[str, Any]:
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
            "rows_capped": False,
            "critical_removed": [],
            "removed_sample": [],
            "added_sample": [],
        }

    counts = res.get("counts") or {}
    removed_raw = res.get("removed") or []
    added_raw = res.get("added") or []
    removed_paths = [_extract_entry_path(x) for x in removed_raw]
    added_paths = [_extract_entry_path(x) for x in added_raw]
    critical_removed = sorted({p for p in removed_paths if is_critical_part(app, p)})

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


def parse_prior_issues(app: str, md_path: Path = PRIOR_DIFF_MD) -> list[dict[str, str]]:
    """Extract prior ``W-*``, ``X-*``, or ``P-*`` regression files from ``MSOFFICE2010_DIFF.md``."""
    profile = get_app_profile(app)
    if not md_path.is_file():
        return []
    text = md_path.read_text(encoding="utf-8", errors="replace")
    marker_start = text.find(profile.prior_section_start)
    if marker_start < 0:
        return []
    marker_end = text.find(profile.prior_section_end, marker_start)
    section = text[marker_start:] if marker_end < 0 else text[marker_start:marker_end]

    prefix = re.escape(profile.prior_issue_prefix)
    exts_alt = "|".join(re.escape(ext.lstrip(".")) for ext in profile.all_extensions)
    pat_issue = re.compile(rf"^- \*\*({prefix}-\d+)\*\* \| `[^`]+` \| \*\*([^*]+)\*\*")
    pat_file = re.compile(rf"msoffice2010_(audit|big_files|full_corpus)/([^`(]+?\.(?:{exts_alt}))")

    results: list[dict[str, str]] = []
    current_issue = ""
    current_severity = ""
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


def _resolve_prior_path(
    profile: AppProfile, set_name: str, file_name: str, repo_root: Path
) -> Path | None:
    ext_folder = profile.primary_ext.lstrip(".")
    candidates: list[Path] = []
    if set_name == "full_corpus":
        candidates.append(
            repo_root / "tests" / "docs" / "full_corpus" / profile.corpus_subdir / file_name
        )
    elif set_name == "big_files":
        candidates.append(
            repo_root / "tests" / "docs" / "big_files" / profile.corpus_subdir / file_name
        )
    elif set_name == "audit":
        candidates.extend(
            [
                repo_root / "tests" / "docs" / profile.corpus_subdir / ext_folder / file_name,
                repo_root / "tests" / "docs" / profile.corpus_subdir / "malformed" / file_name,
            ]
        )
    candidates.extend(
        [
            repo_root / "tests" / "docs" / "full_corpus" / profile.corpus_subdir / file_name,
            repo_root / "tests" / "docs" / profile.corpus_subdir / ext_folder / file_name,
            repo_root / "tests" / "docs" / "big_files" / profile.corpus_subdir / file_name,
        ]
    )
    for p in candidates:
        if p.is_file():
            return p
    return None


def _categorize_filename(profile: AppProfile, name: str) -> list[str]:
    low = name.lower()
    cats: list[str] = []
    for cat, keywords in profile.feature_keywords.items():
        if any(k in low for k in keywords):
            cats.append(cat)
        elif cat.startswith("cjk") and re.search(r"[\u4e00-\u9fff]", name):
            cats.append(cat)
    return cats


def select_tier2_targets(
    app: str,
    corpus_rows: list[dict[str, Any]],
    prior_refs: list[dict[str, str]],
    repo_root: Path = REPO_ROOT,
    corpus_dir: Path | None = None,
    target_total: int = 55,
) -> list[dict[str, Any]]:
    """Deterministically build the stratified Tier-2 visual & reopen sample for ``app``."""
    profile = get_app_profile(app)
    base_corpus = (
        corpus_dir
        if corpus_dir is not None
        else repo_root / "tests" / "docs" / "full_corpus" / profile.corpus_subdir
    )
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

    # 1. Include all prior W-*/X-*/P-* regression docs first.
    for ref in prior_refs:
        if len(selected) >= target_total:
            break
        resolved = _resolve_prior_path(profile, ref["set"], ref["file"], repo_root)
        if resolved is not None:
            _add(resolved, f"prior:{ref['issue']}", issue=ref["issue"], set_name=ref["set"])

    # 2. Index Tier-1 corpus rows for deterministic stratified picks.
    rows_sorted = sorted(corpus_rows, key=lambda r: str(r.get("file", "")))
    by_ext: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_cat: dict[str, list[dict[str, Any]]] = defaultdict(list)
    critical_drops: list[dict[str, Any]] = []
    failures: list[dict[str, Any]] = []
    valid_candidates: list[dict[str, Any]] = []

    for r in rows_sorted:
        fname = str(r.get("file", ""))
        ext = str(r.get("ext", "")).lower()
        by_ext[ext].append(r)
        for cat in _categorize_filename(profile, fname):
            by_cat[cat].append(r)
        if int(r.get("critical_removed_count") or 0) > 0:
            critical_drops.append(r)
        if str(r.get("status", "")) not in ("ok", ""):
            failures.append(r)
        if str(r.get("status", "")) == "ok":
            valid_candidates.append(r)

    def _pick_from_rows(items: list[dict[str, Any]], label: str, quota: int) -> None:
        added = 0
        for r in items:
            if len(selected) >= target_total or added >= quota:
                break
            p = base_corpus / str(r["file"])
            if _add(p, label):
                added += 1

    # Always sample non-primary extensions, critical OOXML drops, and Tier-1 failures.
    for ext in profile.all_extensions:
        if ext != profile.primary_ext:
            _pick_from_rows(by_ext.get(ext, []), f"ext:{ext.lstrip('.')}", 3)

    _pick_from_rows(
        sorted(
            critical_drops,
            key=lambda r: (-int(r.get("critical_removed_count") or 0), str(r.get("file", ""))),
        ),
        "tier1:critical_drop",
        5,
    )
    _pick_from_rows(failures, "tier1:open_failure", 3)

    for cat in profile.feature_keywords:
        _pick_from_rows(by_cat.get(cat, []), f"cat:{cat}", 3)

    dense_sorted = sorted(
        valid_candidates,
        key=lambda r: (
            -int(r.get("object_count") or 0),
            -int(r.get("unit_count") or 0),
            str(r.get("file", "")),
        ),
    )
    _pick_from_rows(dense_sorted, "cat:dense", 4)

    if len(selected) < target_total:
        _pick_from_rows(dense_sorted, "cat:fill_valid", target_total - len(selected))

    return selected


def compute_shippability_verdict(
    app: str,
    ui_p0_blockers: int,
    ui_score_pct: float,
    tier2_broken_count: int,
    reopen_repair_or_fail_count: int,
    critical_drop_file_count: int = 0,
    crud_step_fail_count: int = 0,
    edit_mode_distortion_count: int = 0,
) -> tuple[str, list[str]]:
    """Compute strict shippability verdict across all parity gates."""
    profile = get_app_profile(app)
    reasons: list[str] = []
    if ui_p0_blockers > 0:
        reasons.append(f"{ui_p0_blockers} P0 UI/toolbar must-have blocker(s)")
    if ui_score_pct < 80.0:
        reasons.append(f"UI parity score {ui_score_pct:.2f}% < 80.0%")
    if tier2_broken_count > 0:
        reasons.append(f"{tier2_broken_count} Tier-2 BROKEN visual render(s)")
    if reopen_repair_or_fail_count > 0:
        reasons.append(
            f"{reopen_repair_or_fail_count} edit-reopen repair/failure(s) in {profile.office_exe_name}"
        )
    if critical_drop_file_count > 0:
        reasons.append(f"{critical_drop_file_count} Tier-1 file(s) dropped critical OOXML parts")
    if crud_step_fail_count > 0:
        reasons.append(f"{crud_step_fail_count} interactive CRUD step failure(s)")
    if edit_mode_distortion_count > 0:
        reasons.append(f"{edit_mode_distortion_count} edit-mode distortion(s)")
    verdict = "NOT SHIPPABLE" if reasons else "SHIPPABLE"
    return verdict, reasons


def run_craft_json(
    args: list[str],
    *,
    craft_cli: Path = DEFAULT_CRAFT_CLI,
    timeout: int = 60,
    allow_run: bool = False,
    clean_room: bool = True,
    stdin_text: str | None = None,
    project_cany: Path | None = None,
) -> dict[str, Any]:
    """Invoke ``craft-anything-cli`` and parse its JSON response."""
    cmd = [str(craft_cli)]
    if clean_room:
        cmd.append("--clean-room")
    if allow_run:
        cmd.append("--allow-run")
    if project_cany is not None:
        cmd.extend(["--project", str(project_cany)])
    cmd.extend(["--output-format", "json", *args])
    proc = subprocess.run(
        cmd,
        input=stdin_text,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )
    stdout = proc.stdout.strip()
    if not stdout:
        raise RuntimeError(
            f"craft-anything-cli returned empty output (rc={proc.returncode}): "
            f"{proc.stderr.strip()[:500]}"
        )
    try:
        data = json.loads(stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(
            f"craft-anything-cli invalid JSON (rc={proc.returncode}): {stdout[:400]} | "
            f"stderr={proc.stderr.strip()[:300]}"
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


def _zip_signature(path: Path) -> dict[str, int] | None:
    """Return ``{member_name: crc32}`` for a ZIP package, or None if not a valid ZIP."""
    try:
        with zipfile.ZipFile(path, "r") as zf:
            return {info.filename: info.CRC for info in zf.infolist() if not info.is_dir()}
    except Exception:
        return None


def _compare_archive_pair(
    app: str,
    orig: Path,
    saved: Path,
    *,
    craft_cli: Path = DEFAULT_CRAFT_CLI,
    mode: str = "all",
    timeout: int = 25,
    project_cany: Path | None = None,
) -> dict[str, Any]:
    if mode == "changed":
        sig_orig = _zip_signature(orig)
        sig_saved = _zip_signature(saved)
        if sig_orig is not None and sig_saved is not None and sig_orig == sig_saved:
            return {
                "ok": True,
                "error": "",
                "added": 0,
                "removed": 0,
                "changed": 0,
                "moved": 0,
                "unchanged": len(sig_orig),
                "identical": True,
                "critical_removed": [],
                "removed_sample": [],
                "added_sample": [],
            }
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
            craft_cli=craft_cli,
            timeout=timeout,
            allow_run=False,
            clean_room=False,
            project_cany=project_cany,
        )
        return parse_archive_compare_output(app, payload)
    except Exception as exc:
        return {
            "ok": False,
            "error": str(exc)[:300],
            "critical_removed": [],
            "removed_sample": [],
        }


def _set_ui_style(style: str) -> str:
    """Switch ATBOffice theme/ui_style setting and return the previous value."""
    from PySide6.QtCore import QSettings

    qs = QSettings("ATBOffice", "ATBOffice")
    prev = str(qs.value("theme/ui_style", "classic"))
    qs.setValue("theme/ui_style", style)
    qs.sync()
    return prev


def _once_window_is_open(
    proc: Any, call: Callable[[], dict[str, Any]], *, timeout: float = 20.0, step: float = 1.0
) -> dict[str, Any]:
    """The result of ``call``, tried again while the program has no window yet.

    Qt may realize its window after the fixed wait on a busy machine, and the craft CLI
    then fails with "Process <pid> has no windows open" (#930). Other errors, and a program
    that ended, are not waited for.
    """
    deadline = time.monotonic() + timeout
    while True:
        try:
            return call()
        except Exception as exc:
            waiting = "no windows open" in str(exc).lower() and proc.poll() is None
            if not waiting or time.monotonic() + step > deadline:
                raise
            time.sleep(step)


def _run_live_walkthrough(
    cmd: list[str],
    steps: list[dict[str, Any]],
    out_dir: Path,
    label: str,
    *,
    craft_cli: Path,
    wait_secs: int = 12,
    max_nodes: int = 1500,
    env: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Launch ``cmd``, drive UIA walkthrough steps via craft-anything-cli, and kill only spawned PID."""
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env=env,
    )
    before = out_dir / f"{label}_ui_before.json"
    before.unlink(missing_ok=True)  # a failed run must not leave an older tree behind
    try:
        time.sleep(wait_secs)
        ui_before = ""
        try:
            tree = _once_window_is_open(
                proc,
                lambda: run_craft_json(
                    [
                        "runtime-ui-read",
                        "--pid",
                        str(proc.pid),
                        "--accessibility",
                        "--max-nodes",
                        str(max_nodes),
                    ],
                    craft_cli=craft_cli,
                    timeout=60,
                    allow_run=True,
                ),
            )
            before.write_text(json.dumps(tree, ensure_ascii=False, indent=2), encoding="utf-8")
            ui_before = str(before)
        except Exception as exc:
            print(f"[ui-audit] No UI tree for {label}: {str(exc)[:300]}", file=sys.stderr)
        res = run_craft_json(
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
            craft_cli=craft_cli,
            timeout=120,
            allow_run=True,
        )
        (out_dir / f"{label}_walkthrough.json").write_text(
            json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        return {"ok": True, "summary": res.get("summary", ""), "ui_before": ui_before}
    except Exception as exc:
        return {"ok": False, "error": str(exc)[:300]}
    finally:
        _kill_pids([proc.pid])


def _corpus_worker_main(app: str) -> int:
    """Long-lived JSONL worker: opens, measures, round-trip saves, and validates ZIP/XML."""
    import lxml.etree as LET

    from atboffice.model.formats import ReadOptions, WriteOptions

    profile = get_app_profile(app)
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
            "app": profile.key,
            "file": src.name,
            "ext": src.suffix.lower(),
            "size_bytes": src.stat().st_size if src.exists() else 0,
            "status": "unknown",
            "error": "",
            "unit_count": 0,
            "object_count": 0,
            "text_chars": 0,
            "blank_unit_count": 0,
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
            ext = src.suffix.lower()
            out_file = tmp_dir / f"rt_{abs(hash(src.name)) % 1000000}_{src.name}"

            if profile.key == "word":
                from atboffice.modules.writer.io.adapters import (
                    read_document,
                    reader_for,
                    write_document,
                    writer_for,
                )

                head = src.read_bytes()[:512] if src.is_file() else b""
                if reader_for(src, head) is None:
                    row["status"] = "unsupported_ext"
                    row["error"] = f"No Writer reader adapter for {ext}"
                else:
                    res = read_document(src, ReadOptions(path=src))
                    doc = res.model
                    main_story = getattr(doc, "main", None)
                    blocks = (
                        getattr(main_story, "blocks", None)
                        if main_story is not None
                        else getattr(doc, "blocks", []) or []
                    )
                    if blocks is None:
                        blocks = getattr(doc, "paragraphs", []) or []
                    row["status"] = "ok"
                    row["unit_count"] = len(blocks)
                    row["warnings_count"] = len(res.warnings or [])
                    text_chars = 0
                    obj_count = 0
                    blank_units = 0
                    for blk in blocks:
                        if hasattr(blk, "runs"):
                            runs = getattr(blk, "runs", None) or []
                            para_len = 0
                            non_text_runs = 0
                            for run in runs:
                                rtxt = getattr(run, "text", None)
                                if isinstance(rtxt, str):
                                    para_len += len(rtxt)
                                else:
                                    non_text_runs += 1
                            text_chars += para_len
                            obj_count += non_text_runs
                            if para_len == 0 and non_text_runs == 0:
                                blank_units += 1
                            elif (
                                not "".join(
                                    getattr(r, "text", "")
                                    for r in runs
                                    if isinstance(getattr(r, "text", None), str)
                                ).strip()
                                and non_text_runs == 0
                            ):
                                blank_units += 1
                        elif hasattr(blk, "rows"):
                            obj_count += 1
                            for trow in getattr(blk, "rows", None) or []:
                                for cell in getattr(trow, "cells", None) or []:
                                    for cblk in getattr(cell, "blocks", None) or []:
                                        for run in getattr(cblk, "runs", None) or []:
                                            rtxt = getattr(run, "text", None)
                                            if isinstance(rtxt, str):
                                                text_chars += len(rtxt)
                        else:
                            obj_count += 1
                    row["object_count"] = obj_count
                    row["text_chars"] = text_chars
                    row["blank_unit_count"] = blank_units
                    if writer_for(out_file) is not None and ext in profile.ooxml_extensions:
                        try:
                            write_document(doc, out_file, WriteOptions(preserve_unknown=True))
                            row["roundtrip_ok"] = out_file.is_file() and out_file.stat().st_size > 0
                            row["saved_path"] = str(out_file)
                        except Exception as exc:
                            row["roundtrip_error"] = f"{type(exc).__name__}: {exc}"[:300]
                    else:
                        row["roundtrip_error"] = f"No writer adapter for {ext}"

            elif profile.key == "excel":
                from atboffice.modules.spreadsheet.io.adapters import (
                    read_workbook,
                    write_workbook,
                    writer_for,
                )

                res = read_workbook(src, ReadOptions(path=src))
                wb = res.model
                sheets = getattr(wb, "sheets", []) or []
                row["status"] = "ok"
                row["unit_count"] = len(sheets)
                row["warnings_count"] = len(res.warnings or [])
                cell_count = 0
                text_chars = 0
                blank_sheets = 0
                for sh in sheets:
                    cells = getattr(sh, "cells", None)
                    if isinstance(cells, dict):
                        cell_count += len(cells)
                        if not cells:
                            blank_sheets += 1
                        for cell in cells.values():
                            val = getattr(cell, "value", None)
                            if val is not None:
                                text_chars += len(str(val))
                    elif cells is None:
                        blank_sheets += 1
                row["object_count"] = cell_count
                row["text_chars"] = text_chars
                row["blank_unit_count"] = blank_sheets
                if writer_for(out_file) is not None and ext in profile.ooxml_extensions:
                    try:
                        # CRITICAL: pass source_opc so Excel unknown OOXML parts survive round-trip.
                        write_workbook(
                            wb,
                            out_file,
                            WriteOptions(preserve_unknown=True, extras={"source_opc": src}),
                        )
                        row["roundtrip_ok"] = out_file.is_file() and out_file.stat().st_size > 0
                        row["saved_path"] = str(out_file)
                    except Exception as exc:
                        row["roundtrip_error"] = f"{type(exc).__name__}: {exc}"[:300]
                else:
                    row["roundtrip_error"] = f"No writer adapter for {ext}"

            else:
                from atboffice.modules.presentation.io.adapters import (
                    read_presentation,
                    reader_for,
                    writer_for,
                )

                if reader_for(src) is None:
                    row["status"] = "unsupported_ext"
                    row["error"] = f"No Presentation reader adapter for {ext}"
                else:
                    res = read_presentation(src)
                    pres = res.model
                    slides = getattr(pres, "slides", []) or []
                    row["status"] = "ok"
                    row["unit_count"] = len(slides)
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
                    row["object_count"] = total_shapes
                    row["text_chars"] = total_chars
                    row["blank_unit_count"] = blank_slides
                    wadapter = writer_for(out_file)
                    if wadapter is not None:
                        try:
                            wadapter.write(pres, out_file, WriteOptions(extras={"format": ext}))
                            row["roundtrip_ok"] = out_file.is_file() and out_file.stat().st_size > 0
                            row["saved_path"] = str(out_file)
                        except Exception as exc:
                            row["roundtrip_error"] = f"{type(exc).__name__}: {exc}"[:300]
                    else:
                        row["roundtrip_error"] = f"No writer adapter for {ext}"

            # Validate ZIP & XML well-formedness on OOXML round-trip outputs.
            if row["roundtrip_ok"] and ext in profile.ooxml_extensions:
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
            if "unsupported" in low and "cannot open" in low:
                row["status"] = "unsupported_ext"
            elif "encrypt" in low or "password" in low or "cipher" in low:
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


def _run_corpus_batch_on_worker(
    profile: AppProfile,
    files: list[Path],
    tmp_dir: Path,
    timeout_per_file: int,
    *,
    craft_cli: Path,
    archive_compare_mode: str,
) -> list[dict[str, Any]]:
    """Run a batch of files through one persistent worker subprocess, respawning on crash/timeout."""
    results: list[dict[str, Any]] = []
    worker: subprocess.Popen[str] | None = None

    def _spawn() -> subprocess.Popen[str]:
        env = dict(os.environ)
        env["QT_QPA_PLATFORM"] = "offscreen"
        env["PYTHONPATH"] = str(SRC_ROOT)
        return subprocess.Popen(
            [str(ATB_PY), str(Path(__file__).resolve()), "--app", profile.key, "_worker"],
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
                    "app": profile.key,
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
                    "app": profile.key,
                    "file": src.name,
                    "ext": src.suffix.lower(),
                    "size_bytes": src.stat().st_size if src.exists() else 0,
                    "status": "crash",
                    "error": str(exc)[:300],
                    "roundtrip_ok": False,
                    "zip_valid": False,
                    "xml_valid": False,
                }

            row["archive_compare_mode"] = archive_compare_mode
            saved_path_str = row.pop("saved_path", "")
            if (
                row.get("roundtrip_ok")
                and saved_path_str
                and src.suffix.lower() in profile.ooxml_extensions
            ):
                saved_path = Path(saved_path_str)
                cmp_res = _compare_archive_pair(
                    profile.key,
                    src,
                    saved_path,
                    craft_cli=craft_cli,
                    mode=archive_compare_mode,
                    timeout=25,
                )
                row["archive_compare_ok"] = cmp_res["ok"]
                row["archive_compare_error"] = cmp_res.get("error", "")
                row["parts_added"] = cmp_res.get("added", 0)
                row["parts_removed"] = cmp_res.get("removed", 0)
                row["parts_changed"] = cmp_res.get("changed", 0)
                row["parts_moved"] = cmp_res.get("moved", 0)
                row["parts_unchanged"] = cmp_res.get("unchanged", 0)
                crit = cmp_res.get("critical_removed", [])
                damaged = unreadable_parts(src) if crit else set()
                row["source_corrupt_parts"] = ";".join(sorted(damaged)[:15])
                crit = [part for part in crit if part not in damaged]
                row["critical_removed_count"] = len(crit)
                row["critical_removed"] = ";".join(crit[:15])
                row["removed_sample"] = ";".join(cmp_res.get("removed_sample", [])[:15])
                try:
                    saved_path.unlink(missing_ok=True)
                except OSError:
                    pass
            else:
                row["archive_compare_ok"] = False
                row["archive_compare_error"] = ""
                row["parts_added"] = 0
                row["parts_removed"] = 0
                row["parts_changed"] = 0
                row["parts_moved"] = 0
                row["parts_unchanged"] = 0
                row["critical_removed_count"] = 0
                row["critical_removed"] = ""
                row["source_corrupt_parts"] = ""
                row["removed_sample"] = ""
            results.append(row)
    finally:
        _stop()
    return results


def _resolve_run_date(args: argparse.Namespace) -> str:
    raw = str(getattr(args, "date", "") or "").strip()
    return raw if raw else time.strftime("%Y-%m-%d")


def default_output_paths(
    app: str, docs_dir: Path | None = None, run_date: str | None = None
) -> dict[str, Path]:
    """Return default dated deliverable paths under ``docs/clone/`` for ``app``."""
    profile = get_app_profile(app)
    date_str = run_date or time.strftime("%Y-%m-%d")
    base = docs_dir if docs_dir is not None else REPO_ROOT / "docs" / "clone"
    return {
        "diff_md": base / f"{date_str}-{profile.key}-clone.md",
        "todo_md": base / f"{date_str}-{profile.key}-todo.md",
        "summary_json": base / f"{date_str}-{profile.key}-clone-summary.json",
    }


def _resolve_paths(args: argparse.Namespace, profile: AppProfile) -> dict[str, Path]:
    docs_dir = Path(args.docs_dir) if args.docs_dir else REPO_ROOT / "docs" / "clone"
    corpus_dir = (
        Path(args.corpus_dir)
        if args.corpus_dir
        else REPO_ROOT / "tests" / "docs" / "full_corpus" / profile.corpus_subdir
    )
    work_root = (
        Path(args.work_root)
        if args.work_root
        else REPO_ROOT / "screenshots" / f"{profile.key}_craft_diff"
    )
    office_dir = Path(args.office_dir) if args.office_dir else DEFAULT_OFFICE_DIR
    craft_cli = Path(args.craft_cli) if args.craft_cli else DEFAULT_CRAFT_CLI
    out_paths = default_output_paths(profile.key, docs_dir, _resolve_run_date(args))
    return {
        "docs_dir": docs_dir,
        "corpus_dir": corpus_dir,
        "work_root": work_root,
        "office_exe": office_dir / profile.office_exe_name,
        "craft_cli": craft_cli,
        "cany_path": work_root / f"{profile.key}_diff.cany",
        "diff_md": out_paths["diff_md"],
        "todo_md": out_paths["todo_md"],
        "summary_json": out_paths["summary_json"],
    }


def _find_latest_corpus_csv(docs_dir: Path, app: str) -> Path | None:
    matches = [
        *docs_dir.glob(f"*-{app}-corpus-*.csv"),
        *docs_dir.glob(f"{app}_craft_corpus_*.csv"),
    ]
    if not matches:
        return None
    matches.sort(key=lambda p: (p.stat().st_mtime, p.name))
    return matches[-1]


def run_edit_suite(profile: AppProfile, work_root: Path) -> dict[str, Any]:
    """Run the app's edit-action suite into ``work_root/action_suite``.

    The file of an earlier run is deleted first, so a suite that fails leaves none to be
    taken for its result.
    """
    script = REPO_ROOT / profile.edit_actions_script
    if not script.is_file():
        return {}
    print(f"[suite:{profile.key}] Running {profile.edit_actions_script}...")
    out_dir = work_root / "action_suite"
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = out_dir / STAMP_NAME.format(profile.key)
    for old in (out_dir / f"action_suite{profile.primary_ext}", stamp):
        old.unlink(missing_ok=True)
    fingerprint = code_fingerprint(REPO_ROOT)
    env = dict(os.environ)
    env["QT_QPA_PLATFORM"] = "offscreen"
    env["PYTHONPATH"] = f"{SRC_ROOT}{os.pathsep}{REPO_ROOT / 'scripts'}"
    if not ATB_PY.is_file():
        return {"edit_actions_rc": None, "edit_actions_tail": f"{ATB_PY} not found"}
    proc = subprocess.run(
        [
            str(ATB_PY),
            str(script),
            "--out-dir",
            str(out_dir),
            "--report-json",
            str(work_root / f"{script.stem}_report.json"),
        ],
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=240,
    )
    if proc.returncode == 0:
        write_stamp(stamp, fingerprint)
    return {
        "edit_actions_rc": proc.returncode,
        "edit_actions_tail": (proc.stdout + "\n" + proc.stderr)[-1000:],
    }


def cmd_ui_audit(args: argparse.Namespace) -> int:
    profile = get_app_profile(args.app)
    paths = _resolve_paths(args, profile)
    work_root = paths["work_root"]
    ui_dir = work_root / "ui"
    ev_dir = work_root / "ui_evidence"
    ui_dir.mkdir(parents=True, exist_ok=True)
    ev_dir.mkdir(parents=True, exist_ok=True)

    summary: dict[str, Any] = {
        "app": profile.key,
        "atb_app": profile.atb_cli_arg,
        "office_exe": str(paths["office_exe"]),
        "captures": {},
        "walkthroughs": {},
    }

    # Pick a valid sample doc for live UI inspection.
    sample_doc: Path | None = None
    corpus_dir = paths["corpus_dir"]
    if corpus_dir.is_dir():
        candidates = sorted(
            p
            for p in corpus_dir.iterdir()
            if p.is_file() and p.suffix.lower() == profile.primary_ext
        )
        if candidates:
            sample_doc = candidates[0]
    summary["sample_doc"] = str(sample_doc) if sample_doc else ""

    if not args.skip_live and sample_doc is not None:
        print(f"[ui-audit:{profile.key}] native-window-capture {profile.office_exe_name}...")
        try:
            cap = run_craft_json(
                [
                    "native-window-capture",
                    "--program",
                    str(paths["office_exe"]),
                    "--args",
                    json.dumps([str(sample_doc)]),
                    "--output",
                    str(ui_dir / f"{profile.key}_craft_live.png"),
                    "--ui-tree",
                    str(ui_dir / f"{profile.key}_craft_ui_tree.json"),
                    "--wait-secs",
                    "16",
                ],
                craft_cli=paths["craft_cli"],
                timeout=90,
                allow_run=True,
            )
            summary["captures"][profile.key] = {"ok": True, "summary": cap.get("summary", "")}
        except Exception as exc:
            summary["captures"][profile.key] = {"ok": False, "error": str(exc)[:300]}

        orig_style = _set_ui_style("ribbon")
        atb_env = dict(os.environ)
        atb_env["PYTHONPATH"] = str(SRC_ROOT)
        try:
            for mode, tabs in (
                ("ribbon", profile.ribbon_tabs_en),
                ("classic", profile.classic_menus_en),
            ):
                _set_ui_style(mode)
                print(
                    f"[ui-audit:{profile.key}] native-window-capture {profile.atb_name} ({mode})..."
                )
                try:
                    cap = run_craft_json(
                        [
                            "native-window-capture",
                            "--program",
                            str(ATB_PY),
                            "--args",
                            json.dumps(["-m", "atboffice", profile.atb_cli_arg, str(sample_doc)]),
                            "--output",
                            str(ui_dir / f"{profile.atb_cli_arg}_{mode}_craft_live.png"),
                            "--ui-tree",
                            str(ui_dir / f"{profile.atb_cli_arg}_{mode}_craft_ui_tree.json"),
                            "--wait-secs",
                            "12",
                        ],
                        craft_cli=paths["craft_cli"],
                        timeout=90,
                        allow_run=True,
                    )
                    summary["captures"][f"{profile.atb_cli_arg}_{mode}"] = {
                        "ok": True,
                        "summary": cap.get("summary", ""),
                    }
                except Exception as exc:
                    summary["captures"][f"{profile.atb_cli_arg}_{mode}"] = {
                        "ok": False,
                        "error": str(exc)[:300],
                    }

                steps = [{"action": "press", "element": t} for t in tabs]
                # The window captured above may have saved a style of its own (#917).
                _set_ui_style(mode)
                summary["walkthroughs"][f"{profile.atb_cli_arg}_{mode}"] = _run_live_walkthrough(
                    [str(ATB_PY), "-m", "atboffice", profile.atb_cli_arg, str(sample_doc)],
                    steps,
                    ui_dir,
                    f"{profile.atb_cli_arg}_{mode}",
                    craft_cli=paths["craft_cli"],
                    wait_secs=14,
                    env=atb_env,
                )
        finally:
            _set_ui_style(orig_style)

        ms_steps = [{"action": "press", "element": t} for t in profile.ribbon_tabs_zh]
        summary["walkthroughs"][profile.key] = _run_live_walkthrough(
            [str(paths["office_exe"]), str(sample_doc)],
            ms_steps,
            ui_dir,
            profile.key,
            craft_cli=paths["craft_cli"],
            wait_secs=16,
            max_nodes=2500,
        )

    # Seed sibling evidence JSONs so diff_msoffice_ui.py can score cleanly.
    existing_ev_dir = REPO_ROOT / "docs" / "clone" / "evidence" / "msoffice2010_ui"
    target_atb_json = f"atboffice_{profile.atb_cli_arg}.json"
    for seed_name in (
        "msoffice_word.json",
        "msoffice_excel.json",
        "msoffice_powerpoint.json",
        "atboffice_quire.json",
        "atboffice_ledger.json",
        "atboffice_lectern.json",
        "action_suites_report.json",
    ):
        if seed_name == target_atb_json:
            continue
        seed_path = existing_ev_dir / seed_name
        if seed_path.is_file():
            shutil.copy2(seed_path, ev_dir / seed_name)

    if args.refresh_ms_uia and BASE_PY.is_file():
        print(f"[ui-audit:{profile.key}] Refreshing live Office 2010 UIA dump...")
        proc = subprocess.run(
            [
                str(BASE_PY),
                str(REPO_ROOT / "scripts" / "office_diff" / "extract_msoffice_ui.py"),
                "--apps",
                profile.key,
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

    env = dict(os.environ)
    env["QT_QPA_PLATFORM"] = "offscreen"
    env["PYTHONPATH"] = f"{SRC_ROOT};{REPO_ROOT / 'scripts'}"

    print(
        f"[ui-audit:{profile.key}] Running extract_atboffice_ui.py --apps {profile.atb_cli_arg}..."
    )
    proc_atb = subprocess.run(
        [
            str(ATB_PY),
            str(REPO_ROOT / "scripts" / "office_diff" / "extract_atboffice_ui.py"),
            "--apps",
            profile.atb_cli_arg,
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

    ms_ev = ev_dir / f"msoffice_{profile.key}.json"
    atb_ev = ev_dir / target_atb_json
    if ms_ev.is_file() and atb_ev.is_file():
        print(f"[ui-audit:{profile.key}] Running diff_msoffice_ui.py...")
        proc_diff = subprocess.run(
            [
                str(ATB_PY),
                str(REPO_ROOT / "scripts" / "office_diff" / "diff_msoffice_ui.py"),
                "--evidence-dir",
                str(ev_dir),
                "--out-summary",
                str(work_root / "ui_score_summary.json"),
                "--out-csv",
                str(work_root / "ui_matrix.csv"),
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

    summary.update(run_edit_suite(profile, work_root))

    out_json = work_root / "ui_audit_summary.json"
    out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[ui-audit:{profile.key}] Wrote {out_json}")
    return 0


def cmd_corpus_sweep(args: argparse.Namespace) -> int:
    profile = get_app_profile(args.app)
    paths = _resolve_paths(args, profile)
    corpus_dir = paths["corpus_dir"]
    files = sorted(
        p
        for p in corpus_dir.iterdir()
        if p.is_file() and p.suffix.lower() in profile.all_extensions
    )
    if args.limit > 0:
        files = files[: args.limit]
    print(
        f"[corpus-sweep:{profile.key}] Found {len(files)} {profile.display_name} files in "
        f"{corpus_dir} (archive_compare={args.archive_compare})"
    )

    tmp_dir = Path(tempfile.mkdtemp(prefix=f"atb-{profile.key}-sweep-"))
    n_workers = max(1, min(args.workers, len(files) or 1))
    chunks: list[list[Path]] = [files[i::n_workers] for i in range(n_workers)]
    all_rows: list[dict[str, Any]] = []
    t0 = time.perf_counter()
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=n_workers) as pool:
            futs = [
                pool.submit(
                    _run_corpus_batch_on_worker,
                    profile,
                    ch,
                    tmp_dir,
                    args.timeout,
                    craft_cli=paths["craft_cli"],
                    archive_compare_mode=args.archive_compare,
                )
                for ch in chunks
            ]
            for fut in concurrent.futures.as_completed(futs):
                batch_rows = fut.result()
                all_rows.extend(batch_rows)
                print(
                    f"[corpus-sweep:{profile.key}] Progress: {len(all_rows)}/{len(files)} "
                    f"completed ({time.perf_counter() - t0:.1f}s)"
                )
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    all_rows.sort(key=lambda r: str(r.get("file", "")))
    run_date = _resolve_run_date(args)
    out_csv = (
        Path(args.out_csv)
        if args.out_csv
        else paths["docs_dir"] / f"{run_date}-{profile.key}-corpus-{len(all_rows)}.csv"
    )
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    with out_csv.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=CORPUS_CSV_FIELDS)
        writer.writeheader()
        for r in all_rows:
            writer.writerow({k: r.get(k, "") for k in CORPUS_CSV_FIELDS})

    by_ext: dict[str, Counter[str]] = defaultdict(Counter)
    status_counts: Counter[str] = Counter()
    crit_prefix_counts: Counter[str] = Counter()
    crit_files = 0
    source_corrupt = sorted(str(r.get("file")) for r in all_rows if r.get("source_corrupt_parts"))
    rt_ok = 0
    xml_ok = 0
    ac_ok = 0
    ac_failed = 0
    for r in all_rows:
        st = str(r.get("status", ""))
        ext = str(r.get("ext", ""))
        status_counts[st] += 1
        by_ext[ext][st] += 1
        by_ext[ext]["total"] += 1
        if r.get("roundtrip_ok"):
            rt_ok += 1
            by_ext[ext]["roundtrip_ok"] += 1
            if r.get("archive_compare_ok"):
                ac_ok += 1
            else:
                ac_failed += 1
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
        "app": profile.key,
        "total_files": len(all_rows),
        "elapsed_secs": round(time.perf_counter() - t0, 2),
        "archive_compare_mode": args.archive_compare,
        "status_counts": dict(status_counts),
        "roundtrip_ok": rt_ok,
        "archive_compare_ok": ac_ok,
        "archive_compare_failed": ac_failed,
        "xml_valid": xml_ok,
        "critical_drop_files": crit_files,
        # Parts missing from these were already unreadable in the source file (#841).
        "source_corrupt_files": source_corrupt,
        "critical_drop_prefixes": dict(crit_prefix_counts.most_common()),
        "by_ext": {ext: dict(cnt) for ext, cnt in sorted(by_ext.items())},
        "csv_path": str(out_csv),
    }
    out_summary = (
        Path(args.out_summary)
        if args.out_summary
        else paths["work_root"] / "corpus_sweep_summary.json"
    )
    out_summary.parent.mkdir(parents=True, exist_ok=True)
    out_summary.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[corpus-sweep:{profile.key}] Wrote {out_csv} and {out_summary}")
    return 0


def _load_corpus_csv(csv_path: Path | None) -> list[dict[str, Any]]:
    if csv_path is None or not csv_path.is_file():
        return []
    with csv_path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def _apply_atboffice_edits_and_save(profile: AppProfile, src: Path, dst: Path) -> dict[str, Any]:
    """Open ``src`` via the app's Control layer, apply minimal edits, and save to ``dst``."""
    from atboffice.control.commands import get_command_bus
    from atboffice.control.session import get_session_manager
    from atboffice.model.formats import ReadOptions, WriteOptions

    t0 = time.perf_counter()
    sm = get_session_manager()
    bus = get_command_bus()
    edits_run: list[dict[str, Any]] = []
    dst.parent.mkdir(parents=True, exist_ok=True)

    if profile.key == "word":
        from atboffice.modules.writer.commands.session import QuireSession
        from atboffice.modules.writer.io.adapters import read_document, write_document

        res = read_document(src, ReadOptions(path=src))
        doc = res.model
        orig_units = len(
            getattr(getattr(doc, "main", None), "blocks", None) or getattr(doc, "blocks", []) or []
        )
        session = sm.add(QuireSession(model=doc, path=src))
        sid = session.session_id
        try:
            r1 = bus.execute(
                sid,
                "quire.text.insert",
                {"text": "ATBOffice Quire round-trip edit check.", "at_end": True},
                origin="script",
            )
            edits_run.append(
                {"cmd": "quire.text.insert", "ok": r1.ok, "error": str(r1.error or "")}
            )
            write_document(doc, dst, WriteOptions(preserve_unknown=True))
            saved_units = len(
                getattr(getattr(doc, "main", None), "blocks", None)
                or getattr(doc, "blocks", [])
                or []
            )
            return {
                "ok": all(e["ok"] for e in edits_run) and dst.is_file(),
                "orig_units": orig_units,
                "saved_units": saved_units,
                "edits": edits_run,
                "elapsed_ms": int((time.perf_counter() - t0) * 1000),
            }
        finally:
            sm.close(sid)

    if profile.key == "excel":
        from atboffice.modules.spreadsheet.commands.session import LedgerSession
        from atboffice.modules.spreadsheet.io.adapters import read_workbook, write_workbook

        res = read_workbook(src, ReadOptions(path=src))
        wb = res.model
        orig_units = len(getattr(wb, "sheets", []) or [])
        session = sm.add(LedgerSession(model=wb, path=src))
        sid = session.session_id
        try:
            r1 = bus.execute(
                sid,
                "ledger.cell.set_values",
                {"range": "Z1", "values": [["ATB Edit Check", 42]]},
                origin="script",
            )
            edits_run.append(
                {"cmd": "ledger.cell.set_values", "ok": r1.ok, "error": str(r1.error or "")}
            )
            r2 = bus.execute(
                sid,
                "ledger.cell.set_formulas",
                {"range": "AB1", "formulas": [["=AA1*2"]]},
                origin="script",
            )
            edits_run.append(
                {"cmd": "ledger.cell.set_formulas", "ok": r2.ok, "error": str(r2.error or "")}
            )
            r3 = bus.execute(
                sid,
                "ledger.comment.set",
                {
                    "cell": "Z1",
                    "text": "ATBOffice Ledger edit verification comment",
                    "author": "ATBAudit",
                },
                origin="script",
            )
            edits_run.append(
                {"cmd": "ledger.comment.set", "ok": r3.ok, "error": str(r3.error or "")}
            )
            write_workbook(
                wb,
                dst,
                WriteOptions(preserve_unknown=True, extras={"source_opc": src}),
            )
            saved_units = len(getattr(wb, "sheets", []) or [])
            return {
                "ok": all(e["ok"] for e in edits_run) and dst.is_file(),
                "orig_units": orig_units,
                "saved_units": saved_units,
                "edits": edits_run,
                "elapsed_ms": int((time.perf_counter() - t0) * 1000),
            }
        finally:
            sm.close(sid)

    from atboffice.modules.presentation.commands.session import LecternSession
    from atboffice.modules.presentation.io.adapters import read_presentation, writer_for

    res = read_presentation(src)
    pres = res.model
    orig_units = len(pres.slides)
    if orig_units == 0:
        raise ValueError("Presentation has 0 slides")
    session = sm.add(LecternSession(model=pres, path=src))
    sid = session.session_id
    try:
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
        r2 = bus.execute(
            sid,
            "lectern.notes.set",
            {"slide": 0, "text": "ATBOffice Lectern round-trip edit check note."},
            origin="script",
        )
        edits_run.append({"cmd": "lectern.notes.set", "ok": r2.ok, "error": str(r2.error or "")})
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
        wadapter = writer_for(dst)
        if wadapter is None:
            raise RuntimeError(f"No writer adapter for {dst.suffix}")
        wadapter.write(pres, dst, WriteOptions(extras={"format": dst.suffix.lower()}))
        return {
            "ok": all(e["ok"] for e in edits_run) and dst.is_file(),
            "orig_units": orig_units,
            "saved_units": len(pres.slides),
            "edits": edits_run,
            "elapsed_ms": int((time.perf_counter() - t0) * 1000),
        }
    finally:
        sm.close(sid)


def _reopen_in_office_com(
    profile: AppProfile, files: list[dict[str, Any]], out_json: Path, shots_dir: Path
) -> list[dict[str, Any]]:
    """Invoke ``BASE_PY`` with win32com + ``ModalDialogWatchdog`` to reopen saved files in Origin Office."""
    helper_code = r"""
import json, sys, time
from pathlib import Path
import pythoncom
sys.path.insert(0, str(Path(sys.argv[1])))
from capture_msoffice import (
    ModalDialogWatchdog,
    _launch_office_app,
    _quit_office_app,
    _find_main_hwnd,
    _capture_hwnd_printwindow,
    enable_dpi_awareness,
)

enable_dpi_awareness()
app_key = sys.argv[2]
items = json.loads(Path(sys.argv[3]).read_text(encoding="utf-8"))
out_path = Path(sys.argv[4])
shots_dir = Path(sys.argv[5])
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
    doc_obj = None
    watchdog = None
    t0 = time.perf_counter()
    try:
        app, pids = _launch_office_app(app_key)
        watchdog = ModalDialogWatchdog(pids)
        watchdog.start()
        if app_key == "word":
            try:
                app.DisplayAlerts = 0
                app.AutomationSecurity = 3
            except Exception:
                pass
            doc_obj = app.Documents.Open(
                str(fpath),
                ConfirmConversions=False,
                ReadOnly=True,
                AddToRecentFiles=False,
            )
            unit_count = int(doc_obj.Paragraphs.Count)
        elif app_key == "excel":
            try:
                app.DisplayAlerts = False
                app.AskToUpdateLinks = False
                app.AutomationSecurity = 3
            except Exception:
                pass
            doc_obj = app.Workbooks.Open(
                str(fpath),
                UpdateLinks=0,
                ReadOnly=True,
                IgnoreReadOnlyRecommended=True,
                CorruptLoad=0,
            )
            unit_count = int(doc_obj.Worksheets.Count)
        else:
            try:
                app.AutomationSecurity = 3
            except Exception:
                pass
            doc_obj = app.Presentations.Open(
                str(fpath),
                ReadOnly=True,
                Untitled=False,
                WithWindow=True,
            )
            unit_count = int(doc_obj.Slides.Count)

        time.sleep(1.5)
        dialogs = list(getattr(watchdog, "dismissed", []) or [])
        repair_hit = any(
            any(k in str(d).lower() for k in ("修复", "repair", "problem", "损坏", "corrupt", "发现", "内容"))
            for d in dialogs
        )
        rec["reopen_unit_count"] = unit_count
        rec["dialogs_seen"] = dialogs
        if repair_hit:
            rec["reopen_status"] = "repair_dialog_detected"
        elif (
            app_key in ("excel", "powerpoint")
            and it.get("expected_units") is not None
            and unit_count != int(it["expected_units"])
        ):
            rec["reopen_status"] = "unit_count_mismatch"
        else:
            rec["reopen_status"] = "clean_open"

        hwnd = _find_main_hwnd(app_key, app, pids)
        if hwnd:
            try:
                img = _capture_hwnd_printwindow(hwnd)
                png = shots_dir / f"{fpath.stem}_reopened.png"
                img.save(png, "PNG")
                rec["reopen_png"] = str(png)
            except Exception as cap_exc:
                rec["capture_error"] = str(cap_exc)[:200]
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
            if doc_obj is not None:
                if app_key in ("word", "excel"):
                    doc_obj.Close(SaveChanges=False)
                else:
                    doc_obj.Close()
        except Exception:
            pass
        try:
            _quit_office_app(app_key, app, pids)
        except Exception:
            pass
        pythoncom.CoUninitialize()
        rec["reopen_ms"] = int((time.perf_counter() - t0) * 1000)
    results.append(rec)
    print(f"[reopen:{app_key}] {rec['file']} -> {rec['reopen_status']} (units={rec.get('reopen_unit_count')}, dialogs={len(rec.get('dialogs_seen', []))})")

out_path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
"""
    tmp_in = out_json.with_suffix(".in.json")
    tmp_in.write_text(json.dumps(files, ensure_ascii=False, indent=2), encoding="utf-8")
    proc = subprocess.run(
        [
            str(BASE_PY),
            "-c",
            helper_code,
            str(REPO_ROOT / "scripts" / "office_diff"),
            profile.key,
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


def seed_ms_baselines(
    manifest: list[dict[str, Any]], ms_canvas_dir: Path, roots: list[Path]
) -> list[dict[str, Any]]:
    """Copy known Office baselines next to the manifest's files and drop unusable ones.

    A picture of an empty Office window (a slide show that opened no editing window) is no
    baseline. Returns the entries that had only such a picture, to be captured again.
    """
    from PySide6.QtGui import QImage

    from scripts.office_diff.comparator import is_empty_office_window

    rejected: list[dict[str, Any]] = []
    for entry in manifest:
        name = f"{entry['file']}.png"
        ms_png = ms_canvas_dir / name
        bad = False
        if ms_png.is_file():
            if not is_empty_office_window(QImage(str(ms_png))):
                continue
            ms_png.unlink()  # our copy; the capture it came from stays
            bad = True
        for cand in (root / name for root in roots):
            if not cand.is_file():
                continue
            if is_empty_office_window(QImage(str(cand))):
                bad = True
                continue
            shutil.copy2(cand, ms_png)
            break
        if bad and not ms_png.is_file():
            rejected.append(entry)
    return rejected


def recapture_ms_baselines(
    app: str, entries: list[dict[str, Any]], ms_canvas_dir: Path, work_dir: Path
) -> list[str]:
    """Capture ``entries`` in live Office again; returns the files that now have a baseline."""
    if not entries or not BASE_PY.is_file():
        return []
    work_dir.mkdir(parents=True, exist_ok=True)
    targets = work_dir / "targets.json"
    targets.write_text(
        json.dumps(
            [{"file": e["file"], "app": app, "path": str(e["path"])} for e in entries],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    script = REPO_ROOT / "scripts" / "office_diff" / "capture_msoffice.py"
    subprocess.run(
        [str(BASE_PY), str(script), "--app", app, "--targets-json", str(targets)]
        + ["--out", str(work_dir)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120 + 30 * len(entries),
    )
    seed_ms_baselines(entries, ms_canvas_dir, [work_dir / app])
    return [e["file"] for e in entries if (ms_canvas_dir / f"{e['file']}.png").is_file()]


def drop_stale_captures(manifest: list[dict[str, Any]], atb_dir: Path, diff_dir: Path) -> None:
    """Delete the cached ATBOffice pictures and heat maps of ``manifest``'s files.

    A file that cannot be captured now is then reported so, instead of showing its old picture.
    """
    for entry in manifest:
        (atb_dir / f"{entry['file']}.png").unlink(missing_ok=True)
        (diff_dir / f"{entry['file']}_diff.png").unlink(missing_ok=True)


def drop_outdated_captures(atb_dir: Path, diff_dir: Path, stamp: Path, fingerprint: str) -> int:
    """Delete every cached ATBOffice picture and heat map that other code made.

    Returns how many pictures went. The Office baselines do not depend on our code.
    """
    if is_fresh(stamp, fingerprint):
        return 0
    pictures = list(atb_dir.glob("*.png"))
    for old in [*pictures, *diff_dir.glob("*_diff.png")]:
        old.unlink(missing_ok=True)
    return len(pictures)


def cmd_tier2_visual_edit(args: argparse.Namespace) -> int:
    profile = get_app_profile(args.app)
    paths = _resolve_paths(args, profile)
    work_root = paths["work_root"]
    work_root.mkdir(parents=True, exist_ok=True)

    corpus_csv = _find_latest_corpus_csv(paths["docs_dir"], profile.key)
    corpus_rows = _load_corpus_csv(corpus_csv)
    prior_refs = parse_prior_issues(profile.key, PRIOR_DIFF_MD)
    manifest = select_tier2_targets(
        profile.key,
        corpus_rows,
        prior_refs,
        corpus_dir=paths["corpus_dir"],
        target_total=args.target_total,
    )
    if args.limit > 0:
        manifest = manifest[: args.limit]
    manifest_path = work_root / "tier2_manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[tier2:{profile.key}] Selected {len(manifest)} files -> {manifest_path}")

    canvas_dir = work_root / "tier2" / "canvas"
    atb_canvas_dir = canvas_dir / "atboffice"
    ms_canvas_dir = canvas_dir / "msoffice"
    diff_dir = canvas_dir / "diff"
    for d in (atb_canvas_dir, ms_canvas_dir, diff_dir):
        d.mkdir(parents=True, exist_ok=True)

    # Seed existing MS Office 2010 baseline PNGs if available.
    existing_ms_roots = [
        REPO_ROOT / "screenshots" / "msoffice2010_audit" / "msoffice" / profile.corpus_subdir,
        REPO_ROOT / "screenshots" / "msoffice2010_big_files" / "msoffice" / profile.corpus_subdir,
        REPO_ROOT / "screenshots" / "msoffice2010_full_corpus" / "msoffice" / profile.corpus_subdir,
    ]
    rejected = seed_ms_baselines(manifest, ms_canvas_dir, existing_ms_roots)
    if rejected and not args.skip_ms_live:
        recapture_ms_baselines(
            profile.key, rejected, ms_canvas_dir, work_root / "tier2" / "ms_recapture"
        )
    for entry in rejected:
        ok = (ms_canvas_dir / f"{entry['file']}.png").is_file()
        print(
            f"[tier2:{profile.key}] Empty Office baseline {entry['file']}: "
            + ("captured again" if ok else "left out")
        )

    atb_app_dir = atb_canvas_dir / profile.corpus_subdir
    fingerprint = code_fingerprint(REPO_ROOT)
    capture_stamp = atb_app_dir / STAMP_NAME.format(profile.key)
    outdated = drop_outdated_captures(atb_app_dir, diff_dir, capture_stamp, fingerprint)
    if outdated:
        print(f"[tier2:{profile.key}] The code changed: rendering {outdated} pictures again")
    if args.refresh_atb:
        drop_stale_captures(manifest, atb_app_dir, diff_dir)
    write_stamp(capture_stamp, fingerprint)

    from scripts.office_diff.capture import run_isolated_capture
    from scripts.office_diff.models import DocumentTarget

    records_by_file: dict[str, dict[str, Any]] = {}
    to_capture: list[tuple[int, dict[str, Any], Path]] = []
    for idx, entry in enumerate(manifest, start=1):
        fname = entry["file"]
        src = Path(entry["path"])
        ms_png = ms_canvas_dir / f"{fname}.png"
        atb_png = atb_canvas_dir / profile.corpus_subdir / f"{fname}.png"
        if atb_png.is_file() and atb_png.stat().st_size > 0:
            records_by_file[fname] = {
                "file": fname,
                "path": str(src),
                "cdn_url": to_docs_cdn_url(src),
                "category": entry["category"],
                "prior_issue": entry["prior_issue"],
                "atb_status": "captured",
                "atb_error": "",
                "ms_png_exists": ms_png.is_file(),
                "atb_png": str(atb_png),
                "ms_png": str(ms_png) if ms_png.is_file() else "",
            }
        else:
            to_capture.append((idx, entry, ms_png))

    def _cap_one(item: tuple[int, dict[str, Any], Path]) -> dict[str, Any]:
        idx, entry, ms_png = item
        fname = entry["file"]
        src = Path(entry["path"])
        target = DocumentTarget(
            file=fname,
            path=src,
            app=profile.key,
            format=src.suffix.lower().lstrip("."),
            expected_status="ok",
            is_supported=src.suffix.lower() in profile.ooxml_extensions,
        )
        cap = run_isolated_capture(
            target,
            atb_canvas_dir,
            timeout=60,
            # Excel's picture is of its whole workbook window. Without Ledger's own scroll
            # bars and tabs a row more fits, and a sheet opens scrolled elsewhere (#968).
            region="workspace" if profile.key == "excel" else "canvas",
            viewport_size=(1280, 720),
            # Same size as the Office picture. Lectern fits the slide to its window instead.
            baseline_dir=ms_canvas_dir if profile.key == "excel" else None,
        )
        atb_png = atb_canvas_dir / profile.corpus_subdir / f"{fname}.png"
        print(f"[tier2-cap:{profile.key}] ({idx}/{len(manifest)}) {cap.status} {fname}")
        # A picture of another size at the same scale still compares over the common part.
        captured = "captured" if cap.status == "size_mismatch" else cap.status
        return {
            "file": fname,
            "path": str(src),
            "cdn_url": to_docs_cdn_url(src),
            "category": entry["category"],
            "prior_issue": entry["prior_issue"],
            "atb_status": captured,
            "atb_error": cap.error or "",
            "ms_png_exists": ms_png.is_file(),
            "atb_png": str(atb_png) if atb_png.is_file() else "",
            "ms_png": str(ms_png) if ms_png.is_file() else "",
        }

    if to_capture:
        n_workers = max(1, min(args.workers, len(to_capture)))
        with concurrent.futures.ThreadPoolExecutor(max_workers=n_workers) as pool:
            for rec in pool.map(_cap_one, to_capture):
                records_by_file[rec["file"]] = rec

    visual_results = [records_by_file[e["file"]] for e in manifest]

    # Vectorized numpy/PIL scoring via BASE_PY.
    pairs = [
        {
            "file": r["file"],
            "ms_png": r["ms_png"],
            "atb_png": r["atb_png"],
            "diff_png": str(diff_dir / f"{r['file']}_diff.png"),
            "same_scale": profile.key == "excel",
        }
        for r in visual_results
        if r.get("atb_status") == "captured" and r.get("ms_png") and r.get("atb_png")
    ]
    if pairs and BASE_PY.is_file():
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
            if p.get("same_scale"):  # the part both show, pixel for pixel
                box = (0, 0, min(im_a.width, im_b.width), min(im_a.height, im_b.height))
                im_a, im_b = im_a.crop(box), im_b.crop(box)
            else:
                im_b = im_b.resize(im_a.size, Image.BILINEAR)
        a = np.asarray(im_a, dtype=np.float32)
        b = np.asarray(im_b, dtype=np.float32)
        diff = np.abs(a - b)
        mae = float(diff.mean())
        mae_sim = max(0.0, 1.0 - mae / 255.0)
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
        ha = np.concatenate([np.histogram(a[:, :, c], bins=16, range=(0, 256))[0] for c in range(3)]).astype(np.float64)
        hb = np.concatenate([np.histogram(b[:, :, c], bins=16, range=(0, 256))[0] for c in range(3)]).astype(np.float64)
        denom = float(np.linalg.norm(ha) * np.linalg.norm(hb))
        ch = float(np.dot(ha, hb) / denom) if denom > 0 else 1.0
        heat = np.clip(diff.mean(axis=2) * 3.0, 0, 255).astype(np.uint8)
        rgb_heat = np.stack([heat, np.zeros_like(heat), 255 - heat], axis=2)
        dp = Path(p["diff_png"])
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
"""
        sc_in = work_root / "tier2_score_in.json"
        sc_out = work_root / "tier2_score_out.json"
        sc_in.write_text(json.dumps(pairs, ensure_ascii=False, indent=2), encoding="utf-8")
        subprocess.run(
            [str(BASE_PY), "-c", score_code, str(sc_in), str(sc_out)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )
        if sc_out.is_file():
            sc_map = json.loads(sc_out.read_text(encoding="utf-8"))
            for r in visual_results:
                if r["file"] in sc_map:
                    r.update(sc_map[r["file"]])

    # Edit -> Save -> core-archives-compare -> live Origin Office COM reopen.
    edit_dir = work_root / "tier2" / "edited"
    edit_dir.mkdir(parents=True, exist_ok=True)
    edit_candidates: list[dict[str, Any]] = []
    suite_file = work_root / "action_suite" / f"action_suite{profile.primary_ext}"
    suite_stamp = suite_file.parent / STAMP_NAME.format(profile.key)
    if suite_file.is_file() and (args.refresh_atb or not is_fresh(suite_stamp, fingerprint)):
        print(f"[tier2:{profile.key}] {suite_file.name} is from other code")
        run_edit_suite(profile, work_root)
    if suite_file.is_file():
        edit_candidates.append(
            {
                "file": suite_file.name,
                "saved_path": str(suite_file),
                "source": profile.edit_actions_script,
                "expected_units": None,
                "edit_ok": True,
                "archive_compare_ok": False,
                "critical_removed": [],
            }
        )

    picked_edit = [e for e in manifest if e["ext"] in profile.ooxml_extensions][: args.edit_count]
    for idx, entry in enumerate(picked_edit, start=1):
        src = Path(entry["path"])
        dst = edit_dir / f"edited_{idx:02d}_{entry['file']}"
        print(f"[tier2-edit:{profile.key}] ({idx}/{len(picked_edit)}) Editing {entry['file']}...")
        erec: dict[str, Any] = {
            "file": entry["file"],
            "category": entry["category"],
            "source": str(src),
            "source_cdn_url": to_docs_cdn_url(src),
            "saved_path": str(dst),
        }
        try:
            eres = _apply_atboffice_edits_and_save(profile, src, dst)
            erec["edit_ok"] = eres["ok"]
            erec["expected_units"] = eres["saved_units"]
            erec["edits"] = eres["edits"]
            cmp_res = _compare_archive_pair(
                profile.key, src, dst, craft_cli=paths["craft_cli"], mode="all", timeout=25
            )
            erec["archive_compare_ok"] = cmp_res["ok"]
            erec["parts_removed"] = cmp_res.get("removed", 0)
            erec["critical_removed"] = cmp_res.get("critical_removed", [])
        except Exception as exc:
            erec["edit_ok"] = False
            erec["edit_error"] = f"{type(exc).__name__}: {exc}"[:300]
        edit_candidates.append(erec)

    reopen_results: list[dict[str, Any]] = []
    reopen_json = work_root / "tier2_edit_reopen.json"
    if not args.skip_ms_live and BASE_PY.is_file():
        to_reopen = [e for e in edit_candidates if e.get("edit_ok")]
        reopen_results = _reopen_in_office_com(
            profile, to_reopen, reopen_json, work_root / "tier2" / "reopen_shots"
        )
    else:
        reopen_json.write_text(
            json.dumps(edit_candidates, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    (work_root / "tier2_visual_results.json").write_text(
        json.dumps(visual_results, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"[tier2:{profile.key}] Done. visual={len(visual_results)}, reopen={len(reopen_results)}")
    return 0


def suite_counts(suite: dict[str, Any]) -> dict[str, int | None]:
    """Passed and total steps and round-trip checks of an edit-action suite report.

    The suites write the results as lists; a report that already carries the counters
    keeps them. A count is None when the report has neither (#873).
    """
    out: dict[str, int | None] = {}
    for prefix, key in (("steps", "steps"), ("roundtrip", "roundtrip_checks")):
        results = suite.get(key)
        rows = results if isinstance(results, list) else None
        passed = suite.get(f"{prefix}_passed")
        total = suite.get(f"{prefix}_total")
        if passed is None and rows is not None:
            passed = sum(1 for r in rows if isinstance(r, dict) and r.get("status") == "PASS")
        if total is None and rows is not None:
            total = len(rows)
        out[f"{prefix}_passed"], out[f"{prefix}_total"] = passed, total
    return out


def cmd_report(args: argparse.Namespace) -> int:
    from scripts.office_diff.paired_actions import paired_reopen_failures

    profile = get_app_profile(args.app)
    paths = _resolve_paths(args, profile)
    work_root = paths["work_root"]

    def _load(p: Path) -> Any:
        return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}

    ui_score = _load(work_root / "ui_score_summary.json")
    ui_audit = _load(work_root / "ui_audit_summary.json")
    suite = _load(work_root / f"{Path(profile.edit_actions_script).stem}_report.json")
    corpus = _load(work_root / "corpus_sweep_summary.json")
    visual = _load(work_root / "tier2_visual_results.json") or []
    reopen = _load(work_root / "tier2_edit_reopen.json") or []
    paired = _load(work_root / "paired_actions" / "paired_actions_summary.json")
    crud = _load(work_root / "interactive_crud" / "interactive_crud_summary.json")
    gaps = _load(work_root / "feature_gaps_summary.json")

    app_ui = (ui_score.get("apps") or {}).get(profile.key) or {}
    ui_pct = float(app_ui.get("score_pct", 0.0))
    ui_p0 = len(app_ui.get("p0_blockers") or [])
    reopen_bad = sum(1 for r in reopen if r.get("reopen_status") not in ("clean_open", None))
    paired_reopen_bad = paired_reopen_failures(paired)
    reopen_bad += len(paired_reopen_bad)
    crud_reopen_bad = int(crud.get("reopen_failures", 0)) if crud else 0
    reopen_bad += crud_reopen_bad
    crit_drops = int(corpus.get("critical_drop_files", 0))
    crud_crit_drops = int(crud.get("critical_drops", 0)) if crud else 0
    crit_drops += crud_crit_drops
    crud_step_fails = int(crud.get("step_failures", 0)) if crud else 0
    crud_distortions = int(crud.get("edit_mode_distortions", 0)) if crud else 0
    verdict, reasons = compute_shippability_verdict(
        profile.key,
        ui_p0_blockers=ui_p0,
        ui_score_pct=ui_pct,
        tier2_broken_count=args.broken_count,
        reopen_repair_or_fail_count=reopen_bad,
        critical_drop_file_count=crit_drops,
        crud_step_fail_count=crud_step_fails,
        edit_mode_distortion_count=crud_distortions,
    )

    summary = {
        "app": profile.key,
        "atb_app": profile.atb_name,
        "office_exe": profile.office_exe_name,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "verdict": verdict,
        "verdict_reasons": reasons,
        "ui_parity": app_ui,
        "ui_audit_live": ui_audit,
        "edit_actions_suite": {
            "ok": suite.get("ok"),
            **suite_counts(suite),
            "fallback_toasts": suite.get("fallback_toasts"),
        },
        "corpus": corpus,
        "tier2_broken_count": args.broken_count,
        "tier2_visual_count": len(visual),
        "reopen_repair_or_fail_count": reopen_bad,
        "tier2_edit_reopen_summary": dict(
            Counter(r.get("reopen_status", "unknown") for r in reopen)
        ),
        "paired_actions": {
            "total": paired.get("total", 0),
            "passed": paired.get("passed", 0),
            "failed": paired.get("failed", 0),
            "reopen_failures": paired_reopen_bad,
        }
        if paired
        else {},
        "interactive_crud": {
            "status": crud.get("status", "EXECUTED"),
            "total": crud.get("total", 0),
            "passed": crud.get("passed", 0),
            "failed": crud.get("failed", 0),
            "step_failures": crud_step_fails,
            "edit_mode_distortions": crud_distortions,
            "reopen_failures": crud_reopen_bad,
            "critical_drops": crud_crit_drops,
        }
        if crud
        else {"status": "SKIPPED"},
        "feature_gaps_ui_counts": gaps.get("ui_gap_counts", {}) if gaps else {},
        "output_paths": {
            "diff_md": str(paths["diff_md"]),
            "todo_md": str(paths["todo_md"]),
            "summary_json": str(paths["summary_json"]),
        },
    }
    paths["summary_json"].parent.mkdir(parents=True, exist_ok=True)
    paths["summary_json"].write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    try:
        paths["cany_path"].parent.mkdir(parents=True, exist_ok=True)
        run_craft_json(
            [
                "--project",
                str(paths["cany_path"]),
                "core-brief-write",
                "--purpose",
                f"Compare ATBOffice {profile.atb_name} against Microsoft {profile.display_name} 2010 ({profile.office_exe_name}).",
                "--question",
                f"Parity verdict: {verdict}. UI {ui_pct:.2f}% ({ui_p0} P0 blockers), "
                f"corpus {corpus.get('total_files', 0)} files ({crit_drops} critical-drop files), "
                f"edit-reopen failures={reopen_bad}, Tier-2 BROKEN={args.broken_count}.",
            ],
            craft_cli=paths["craft_cli"],
            timeout=30,
        )
    except Exception as exc:
        print(f"[report:{profile.key}] Note: .cany brief write skipped: {exc}")

    print(f"[report:{profile.key}] Wrote {paths['summary_json']} | Verdict: {verdict}")
    return 0


def cmd_paired_actions(args: argparse.Namespace) -> int:
    from scripts.office_diff.paired_actions import load_scenarios, run_paired_scenarios

    profile = get_app_profile(args.app)
    paths = _resolve_paths(args, profile)
    scenarios = load_scenarios(profile.key, tier=args.tier, scenario_id=args.scenario)
    if not scenarios:
        print(
            f"[paired-actions:{profile.key}] No matching scenarios "
            f"(tier={args.tier!r}, scenario={args.scenario!r})"
        )
        return 1
    summary = run_paired_scenarios(
        profile.key,
        scenarios,
        work_root=paths["work_root"],
        office_exe=paths["office_exe"],
        craft_cli=paths["craft_cli"],
        project_cany=paths["cany_path"],
        skip_ms_live=args.skip_ms_live,
    )
    print(
        f"[paired-actions:{profile.key}] {summary['passed']}/{summary['total']} passed "
        f"(skip_ms_live={args.skip_ms_live})"
    )
    return 0


def cmd_interactive_crud(args: argparse.Namespace) -> int:
    from scripts.office_diff.interactive_crud import (
        discover_crud_scenario,
        load_crud_scenarios,
        run_interactive_crud,
    )

    profile = get_app_profile(args.app)
    paths = _resolve_paths(args, profile)

    scenarios: list[dict[str, Any]]
    if args.file:
        fixture = Path(args.file)
        if not fixture.is_absolute():
            fixture = REPO_ROOT / fixture
        scenarios = [discover_crud_scenario(profile.key, fixture, max_elements=args.max_elements)]
    elif args.probe_limit and args.probe_limit > 0:
        corpus_dir = paths["corpus_dir"]
        cands = sorted(
            p
            for p in corpus_dir.iterdir()
            if p.is_file() and p.suffix.lower() in profile.ooxml_extensions
        )[: args.probe_limit]
        scenarios = [
            discover_crud_scenario(profile.key, p, max_elements=args.max_elements) for p in cands
        ]
    else:
        scenarios = load_crud_scenarios(profile.key, tier=args.tier, scenario_id=args.scenario)

    if args.export_scenario:
        out_sc = Path(args.export_scenario)
        out_sc.parent.mkdir(parents=True, exist_ok=True)
        out_sc.write_text(json.dumps(scenarios, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"[interactive-crud:{profile.key}] Exported {len(scenarios)} scenario(s) -> {out_sc}")

    if not scenarios:
        print(
            f"[interactive-crud:{profile.key}] No matching scenarios "
            f"(tier={args.tier!r}, scenario={args.scenario!r})"
        )
        return 1

    summary = run_interactive_crud(
        profile.key,
        scenarios,
        work_root=paths["work_root"],
        office_exe=paths["office_exe"],
        craft_cli=paths["craft_cli"],
        project_cany=paths["cany_path"],
        skip_ms_live=args.skip_ms_live,
        visible=args.visible,
        edit_mode_min_ssim=args.edit_mode_min_ssim,
        edit_mode_min_layout=args.edit_mode_min_layout,
    )
    print(
        f"[interactive-crud:{profile.key}] {summary['passed']}/{summary['total']} passed, "
        f"step_failures={summary['step_failures']}, "
        f"edit_mode_distortions={summary['edit_mode_distortions']} "
        f"(skip_ms_live={args.skip_ms_live})"
    )
    return 0


def cmd_edit_mode_audit(args: argparse.Namespace) -> int:
    from scripts.office_diff.edit_mode_audit import (
        run_edit_mode_audit,
        select_corpus_audit_files,
    )

    profile = get_app_profile(args.app)
    paths = _resolve_paths(args, profile)
    if args.file:
        fx = Path(args.file)
        if not fx.is_absolute():
            fx = REPO_ROOT / fx
        fixtures = [fx]
    else:
        fixtures = select_corpus_audit_files(
            profile.key,
            paths["corpus_dir"],
            sample_files=args.sample_files,
            seed=args.seed,
        )
    if not fixtures:
        print(f"[edit-mode-audit:{profile.key}] No candidate fixtures found")
        return 1

    kinds = [k.strip() for k in args.kinds.split(",") if k.strip()] if args.kinds else None
    out_md = (
        Path(args.out_md)
        if args.out_md
        else paths["docs_dir"] / f"{_resolve_run_date(args)}-{profile.key}-edit-mode-audit.md"
    )
    summary = run_edit_mode_audit(
        profile.key,
        fixtures,
        work_root=paths["work_root"],
        office_exe=paths["office_exe"],
        craft_cli=paths["craft_cli"],
        project_cany=paths["cany_path"],
        elements_per_file=args.elements_per_file,
        seed=args.seed,
        kinds=kinds,
        all_pages=args.all_pages,
        skip_ms_live=args.skip_ms_live,
        visible=args.visible,
        top_review=args.top_review,
        out_md=out_md,
    )
    sc = summary.get("severity_counts") or {}
    print(
        f"[edit-mode-audit:{profile.key}] files={summary['files_audited']}, "
        f"elements={summary['total_elements']}, counts={sc}, report={out_md}"
    )
    return 0


def cmd_feature_gaps(args: argparse.Namespace) -> int:
    from scripts.office_diff.feature_gaps import (
        load_ui_gaps,
        rank_feature_gaps,
        scan_corpus_features,
    )

    profile = get_app_profile(args.app)
    paths = _resolve_paths(args, profile)
    ui_matrix = Path(args.ui_matrix) if args.ui_matrix else paths["work_root"] / "ui_matrix.csv"
    corpus_scan = scan_corpus_features(profile.key, paths["corpus_dir"], limit=args.limit)
    ui_gaps = load_ui_gaps(ui_matrix, profile.key)
    result = rank_feature_gaps(profile.key, corpus_scan, ui_gaps)
    out_json = (
        Path(args.out_json) if args.out_json else paths["work_root"] / "feature_gaps_summary.json"
    )
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(
        f"[feature-gaps:{profile.key}] Scanned {result['total_ooxml_scanned']} OOXML files -> "
        f"{out_json}"
    )
    return 0


def cmd_round_ledger(args: argparse.Namespace) -> int:
    from scripts.office_diff.round_ledger import (
        compare_evidence_bundles,
        compute_round_delta,
        export_evidence_bundle,
        format_round_delta_markdown,
        record_finding,
        write_handoff,
    )

    profile = get_app_profile(args.app)
    paths = _resolve_paths(args, profile)
    work_root = paths["work_root"]
    rounds_dir = work_root / "rounds"
    rounds_dir.mkdir(parents=True, exist_ok=True)

    current_summary = (
        json.loads(paths["summary_json"].read_text(encoding="utf-8"))
        if paths["summary_json"].is_file()
        else {}
    )
    if args.broken_count >= 0:
        current_summary["tier2_broken_count"] = args.broken_count

    prev_summary = (
        json.loads(Path(args.prev_summary).read_text(encoding="utf-8"))
        if args.prev_summary and Path(args.prev_summary).is_file()
        else None
    )

    paired = (
        json.loads(
            (work_root / "paired_actions" / "paired_actions_summary.json").read_text(
                encoding="utf-8"
            )
        )
        if (work_root / "paired_actions" / "paired_actions_summary.json").is_file()
        else {}
    )
    ev_ids = list(paired.get("evidence_ids") or [])
    cany_path = paths["cany_path"]
    if ev_ids and cany_path.parent.is_dir():
        try:
            record_finding(
                cany_path,
                f"Round {args.round} ({profile.key}): verdict={current_summary.get('verdict', 'UNKNOWN')}, "
                f"paired={paired.get('passed', 0)}/{paired.get('total', 0)}.",
                ev_ids[:10],
                confidence="derived",
                craft_cli=paths["craft_cli"],
            )
        except Exception as exc:
            print(f"[round-ledger:{profile.key}] Note: finding record skipped: {exc}")

    bundle_path = rounds_dir / f"round_{args.round}_evidence.json"
    bundle_diff: dict[str, Any] | None = None
    try:
        export_evidence_bundle(cany_path, bundle_path, craft_cli=paths["craft_cli"])
        if args.prev_bundle and Path(args.prev_bundle).is_file():
            bundle_diff = compare_evidence_bundles(
                Path(args.prev_bundle), bundle_path, craft_cli=paths["craft_cli"]
            )
    except Exception as exc:
        print(f"[round-ledger:{profile.key}] Note: evidence bundle step skipped: {exc}")

    delta = compute_round_delta(current_summary, prev_summary, bundle_diff=bundle_diff)
    delta_md = format_round_delta_markdown(args.round, delta)
    delta_json_path = rounds_dir / f"round_{args.round}_delta.json"
    delta_md_path = rounds_dir / f"round_{args.round}_delta.md"
    delta_json_path.write_text(json.dumps(delta, ensure_ascii=False, indent=2), encoding="utf-8")
    delta_md_path.write_text(delta_md, encoding="utf-8")

    try:
        write_handoff(
            cany_path,
            f"Completed round {args.round} for {profile.key}. Next: review {delta_md_path} and "
            f"append next focus:<topic> scenarios to scripts/office_diff/scenarios/{profile.key}.json.",
            craft_cli=paths["craft_cli"],
        )
    except Exception as exc:
        print(f"[round-ledger:{profile.key}] Note: handoff write skipped: {exc}")

    print(f"[round-ledger:{profile.key}] Wrote {delta_md_path} and {delta_json_path}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Generalized MS Office 2010 vs ATBOffice craft-anything-cli diff runner"
    )
    parser.add_argument(
        "--app",
        required=True,
        choices=sorted(APP_PROFILES),
        help="Target Office component (word, excel, or powerpoint)",
    )
    parser.add_argument("--office-dir", default="", help="Override Office14 directory")
    parser.add_argument("--craft-cli", default="", help="Override craft-anything-cli.exe path")
    parser.add_argument("--corpus-dir", default="", help="Override corpus directory")
    parser.add_argument("--work-root", default="", help="Override untracked scratch directory")
    parser.add_argument("--docs-dir", default="", help="Override docs/clone output directory")
    parser.add_argument(
        "--date",
        default="",
        help="Override YYYY-MM-DD prefix for default output docs (defaults to today)",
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
    p_sw.add_argument("--archive-compare", choices=("all", "changed"), default="all")
    p_sw.add_argument("--out-csv", default="")
    p_sw.add_argument("--out-summary", default="")
    p_sw.set_defaults(func=cmd_corpus_sweep)

    p_t2 = sub.add_parser("tier2-visual-edit")
    p_t2.add_argument("--target-total", type=int, default=55)
    p_t2.add_argument("--limit", type=int, default=0)
    p_t2.add_argument("--workers", type=int, default=4)
    p_t2.add_argument("--edit-count", type=int, default=10)
    p_t2.add_argument("--skip-ms-live", action="store_true")
    p_t2.add_argument(
        "--refresh-atb",
        "--force-recapture",
        action="store_true",
        help="Render every ATBOffice picture and the action suite again, even when the "
        "code has not changed since they were made",
    )
    p_t2.set_defaults(func=cmd_tier2_visual_edit)

    p_rp = sub.add_parser("report")
    p_rp.add_argument("--broken-count", type=int, default=0)
    p_rp.set_defaults(func=cmd_report)

    p_pa = sub.add_parser("paired-actions")
    p_pa.add_argument("--tier", default="all", help="Scenario tier: all, core, or focus:<topic>")
    p_pa.add_argument("--scenario", default="", help="Run a single scenario ID")
    p_pa.add_argument("--skip-ms-live", action="store_true")
    p_pa.set_defaults(func=cmd_paired_actions)

    p_ic = sub.add_parser("interactive-crud")
    p_ic.add_argument("--tier", default="core", help="Scenario tier: all, core, or focus:<topic>")
    p_ic.add_argument("--scenario", default="", help="Run a single CRUD scenario ID")
    p_ic.add_argument("--file", default="", help="Auto-probe a single fixture file")
    p_ic.add_argument("--probe-limit", type=int, default=0, help="Auto-probe first N corpus files")
    p_ic.add_argument(
        "--max-elements", type=int, default=2, help="Max discovered elements per file"
    )
    p_ic.add_argument("--export-scenario", default="", help="Save generated scenario JSON to path")
    p_ic.add_argument(
        "--visible", action="store_true", help="Show real Qt window instead of offscreen"
    )
    p_ic.add_argument("--skip-ms-live", action="store_true")
    p_ic.add_argument("--edit-mode-min-ssim", type=float, default=0.90)
    p_ic.add_argument("--edit-mode-min-layout", type=float, default=0.92)
    p_ic.set_defaults(func=cmd_interactive_crud)

    p_em = sub.add_parser("edit-mode-audit")
    p_em.add_argument("--file", default="", help="Audit a single fixture file")
    p_em.add_argument("--sample-files", type=int, default=15, help="Corpus files to sample")
    p_em.add_argument("--elements-per-file", type=int, default=4, help="Editable elements per file")
    p_em.add_argument("--seed", type=int, default=2026, help="Reproducible random seed")
    p_em.add_argument("--kinds", default="", help="Comma-separated element kinds filter")
    p_em.add_argument("--all-pages", action="store_true", help="Word: sample beyond page 1")
    p_em.add_argument("--visible", action="store_true", help="Show real Qt window")
    p_em.add_argument("--skip-ms-live", action="store_true", help="ATB-only 2-panel mode")
    p_em.add_argument("--top-review", type=int, default=20, help="Rows shown in draft MD report")
    p_em.add_argument("--out-md", default="", help="Override draft Markdown report path")
    p_em.set_defaults(func=cmd_edit_mode_audit)

    p_fg = sub.add_parser("feature-gaps")
    p_fg.add_argument("--limit", type=int, default=0)
    p_fg.add_argument("--ui-matrix", default="")
    p_fg.add_argument("--out-json", default="")
    p_fg.set_defaults(func=cmd_feature_gaps)

    p_rl = sub.add_parser("round-ledger")
    p_rl.add_argument("--round", required=True, help="Round label, e.g. R1 or R2")
    p_rl.add_argument("--prev-bundle", default="")
    p_rl.add_argument("--prev-summary", default="")
    p_rl.add_argument("--broken-count", type=int, default=-1)
    p_rl.set_defaults(func=cmd_round_ledger)

    p_wk = sub.add_parser("_worker")
    p_wk.set_defaults(func=lambda a: _corpus_worker_main(a.app))
    return parser


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(line_buffering=True)
    parser = build_parser()
    args = parser.parse_args()
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
