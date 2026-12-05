#!/usr/bin/env python3
# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial
# ruff: noqa: E402, E501
"""Capture and visual diff runner for directory-based document corpora (e.g. tests/docs/big_files)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src"))
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from PySide6.QtGui import QImageReader

from scripts.office_diff.capture import run_isolated_capture
from scripts.office_diff.comparator import compare_canvases
from scripts.office_diff.models import CaptureResult, DiffResult, DocumentTarget
from scripts.office_diff.regions import (
    MANIFEST_NAME,
    baseline_target_size,
    default_region,
    region_names,
)

SUPPORTED_EXTS: dict[str, str] = {
    ".docx": "word",
    ".docm": "word",
    ".xlsx": "excel",
    ".xlsm": "excel",
    ".pptx": "powerpoint",
    ".pptm": "powerpoint",
}


def discover_targets(
    docs_dir: Path,
    app_filter: str | None = None,
    single_file: str | None = None,
) -> list[DocumentTarget]:
    """Scan ``docs_dir/{word,excel,powerpoint}`` for supported OOXML documents."""
    if single_file:
        fpath = Path(single_file).resolve()
        ext = fpath.suffix.lower()
        app_name = app_filter or SUPPORTED_EXTS.get(ext, "word")
        return [
            DocumentTarget(
                file=fpath.name,
                path=fpath,
                format=ext.lstrip("."),
                app=app_name,
                expected_status="ok",
                is_supported=True,
            )
        ]

    apps = [app_filter] if app_filter else ["word", "excel", "powerpoint"]
    targets: list[DocumentTarget] = []
    for app_name in apps:
        mod_dir = docs_dir / app_name
        if not mod_dir.is_dir():
            continue
        for entry in sorted(mod_dir.iterdir(), key=lambda p: p.name):
            if not entry.is_file():
                continue
            if entry.name.startswith(".") or entry.name.startswith("~$"):
                continue
            ext = entry.suffix.lower()
            if ext not in SUPPORTED_EXTS:
                continue
            targets.append(
                DocumentTarget(
                    file=entry.name,
                    path=entry,
                    format=ext.lstrip("."),
                    app=app_name,
                    expected_status="ok",
                    is_supported=True,
                )
            )
    return targets


def _load_manifest_map(manifest_path: Path) -> dict[str, dict]:
    if not manifest_path.is_file():
        return {}
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, list):
        return {}
    out: dict[str, dict] = {}
    for item in data:
        if isinstance(item, dict) and item.get("app") and item.get("file"):
            out[f"{item['app']}/{item['file']}"] = item
    return out


def _save_manifest_map(manifest_path: Path, entries: dict[str, dict]) -> None:
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    ordered = [entries[k] for k in sorted(entries)]
    manifest_path.write_text(json.dumps(ordered, indent=2, ensure_ascii=False), encoding="utf-8")


def _can_resume_capture(
    cand_png: Path,
    baseline_dir: Path,
    target: DocumentTarget,
    region: str,
    existing_entry: dict | None,
) -> bool:
    if not cand_png.is_file() or cand_png.stat().st_size == 0:
        return False
    if existing_entry and existing_entry.get("status") != "captured":
        return False
    if existing_entry and existing_entry.get("region") not in (None, region):
        return False
    expected_size = baseline_target_size(baseline_dir, target.app, target.file, region)
    if expected_size is None:
        return True
    size = QImageReader(str(cand_png)).size()
    return size.isValid() and (size.width(), size.height()) == expected_size


def _print_summary(results: list[DiffResult]) -> None:
    by_app: dict[str, list[DiffResult]] = {}
    for res in results:
        by_app.setdefault(res.app, []).append(res)

    print("\n=== Visual Diff Summary (sorted by ascending foreground_score) ===")
    for app_name in ("word", "excel", "powerpoint"):
        items = by_app.get(app_name, [])
        if not items:
            continue
        items_sorted = sorted(
            items,
            key=lambda r: (
                r.foreground_score if r.foreground_score is not None else -1.0,
                r.similarity if r.similarity is not None else -1.0,
                r.file,
            ),
        )
        print(f"\n[{app_name.upper()}] ({len(items_sorted)} files)")
        print(
            f"{'File':<52} {'Category':<18} {'FG%':>6} {'MAE%':>6} {'Edge%':>6} {'Rec%':>6} {'Pre%':>6} {'Size'}"
        )
        print("-" * 118)
        for r in items_sorted:
            fg = f"{r.foreground_score * 100:5.1f}" if r.foreground_score is not None else "  N/A"
            sim = f"{r.similarity * 100:5.1f}" if r.similarity is not None else "  N/A"
            edge = f"{r.edge_similarity * 100:5.1f}" if r.similarity is not None else "  N/A"
            rec = f"{r.recall * 100:5.1f}" if r.recall is not None else "  N/A"
            pre = f"{r.precision * 100:5.1f}" if r.precision is not None else "  N/A"
            sz = f"{r.orig_size[0]}x{r.orig_size[1]} vs {r.target_size[0]}x{r.target_size[1]}"
            disp_name = r.file if len(r.file) <= 50 else r.file[:47] + "..."
            print(
                f"{disp_name:<52} {r.category:<18} {fg:>6} {sim:>6} {edge:>6} {rec:>6} {pre:>6} {sz}"
            )
            if r.error:
                print(f"    error: {r.error}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Capture & Diff runner for tests/docs/big_files")
    parser.add_argument(
        "--docs-dir",
        default=str(REPO_ROOT / "tests" / "docs" / "big_files"),
        help="Root corpus directory containing word/excel/powerpoint subdirs",
    )
    parser.add_argument(
        "--baseline-dir",
        default=str(REPO_ROOT / "screenshots" / "big_files" / "vibeoffice"),
        help="Baseline (.vibeoffice) screenshot directory",
    )
    parser.add_argument(
        "--candidate-dir",
        default=str(REPO_ROOT / "screenshots" / "big_files" / "atboffice"),
        help="Candidate (ATBOffice) screenshot directory",
    )
    parser.add_argument(
        "--diff-dir",
        default=str(REPO_ROOT / "screenshots" / "big_files" / "diff"),
        help="Output directory for diff heatmaps and diff_results.json",
    )
    parser.add_argument("--app", choices=["word", "excel", "powerpoint"], help="Filter by app")
    parser.add_argument("--file", help="Capture/diff a single file path")
    parser.add_argument("--capture", action="store_true", help="Run ATBOffice offscreen capture")
    parser.add_argument("--resume", action="store_true", help="Skip already-captured matching PNGs")
    parser.add_argument("--timeout", type=int, default=120, help="Per-file subprocess timeout (s)")
    parser.add_argument(
        "--region",
        choices=region_names(),
        default=default_region(),
        help="Named capture region from scripts/office_diff/regions.json",
    )
    args = parser.parse_args()

    docs_dir = Path(args.docs_dir).resolve()
    baseline_dir = Path(args.baseline_dir).resolve()
    candidate_dir = Path(args.candidate_dir).resolve()
    diff_dir = Path(args.diff_dir).resolve()

    targets = discover_targets(docs_dir, app_filter=args.app, single_file=args.file)
    if not targets:
        print(f"No supported documents found under {docs_dir}", file=sys.stderr)
        return 1

    print(f"=== ATBOffice big_files Visual Diff Runner ({len(targets)} targets) ===")
    print(f"Baseline:  {baseline_dir}")
    print(f"Candidate: {candidate_dir}")
    print(f"Diff out:  {diff_dir}")
    print(f"Region:    {args.region}")

    manifest_path = candidate_dir / MANIFEST_NAME
    manifest_map = _load_manifest_map(manifest_path)
    results: list[DiffResult] = []

    for idx, target in enumerate(targets, start=1):
        key = f"{target.app}/{target.file}"
        cand_png = candidate_dir / target.app / f"{target.file}.png"
        if args.capture:
            if args.resume and _can_resume_capture(
                cand_png, baseline_dir, target, args.region, manifest_map.get(key)
            ):
                print(f"[{idx}/{len(targets)}] [SKIP] {key}")
            else:
                print(f"[{idx}/{len(targets)}] Capturing {key} ...", end=" ", flush=True)
                cap_res: CaptureResult = run_isolated_capture(
                    target=target,
                    out_dir=candidate_dir,
                    timeout=args.timeout,
                    region=args.region,
                    baseline_dir=baseline_dir,
                )
                manifest_map[key] = cap_res.to_dict()
                _save_manifest_map(manifest_path, manifest_map)
                print(
                    f"status={cap_res.status} {cap_res.width}x{cap_res.height}"
                    + (f" err={cap_res.error}" if cap_res.error else "")
                )

        orig_png = baseline_dir / target.app / f"{target.file}.png"
        diff_out = diff_dir / target.app / f"{target.file}_diff.png"
        diff_res = compare_canvases(
            orig_png=orig_png,
            target_png=cand_png,
            app=target.app,
            file_name=target.file,
            diff_out=diff_out,
            normalize_size=False,
        )
        results.append(diff_res)

    diff_dir.mkdir(parents=True, exist_ok=True)
    json_out = diff_dir / "diff_results.json"
    json_out.write_text(
        json.dumps([r.to_dict() for r in results], indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    print(f"\nDiff JSON written: {json_out}")
    _print_summary(results)
    return 0


if __name__ == "__main__":
    sys.exit(main())
