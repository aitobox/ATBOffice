#!/usr/bin/env python3
# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Run ATBOffice per-format editing action suites (docx, xlsx, pptx) and aggregate results."""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from dataclasses import asdict
from pathlib import Path

from action_suite_common import SuiteReport, print_summary
from edit_actions_docx import run_suite as run_docx
from edit_actions_pptx import run_suite as run_pptx
from edit_actions_xlsx import run_suite as run_xlsx

RUNNERS = {
    "docx": run_docx,
    "xlsx": run_xlsx,
    "pptx": run_pptx,
}


def main() -> int:
    parser = argparse.ArgumentParser(description="Run ATBOffice document editing action suites")
    parser.add_argument(
        "--types",
        nargs="+",
        choices=("docx", "xlsx", "pptx"),
        default=["docx", "xlsx", "pptx"],
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=Path(tempfile.mkdtemp(prefix="atboffice-action-suites-")),
    )
    parser.add_argument("--report-json", type=Path, default=None)
    parser.add_argument("--keep-files", action="store_true", default=True)
    args = parser.parse_args()

    reports: list[SuiteReport] = []
    for doc_type in args.types:
        rep = RUNNERS[doc_type](args.out_dir / doc_type, keep_files=args.keep_files)
        print_summary(rep)
        reports.append(rep)

    print("\n================ COMBINED SUMMARY ================")
    all_ok = True
    for r in reports:
        all_ok = all_ok and r.ok
        print(
            f"{r.doc_type.upper():4s} | ok={str(r.ok):5s} | "
            f"steps={len(r.steps) - r.failed_steps}/{len(r.steps)} | "
            f"roundtrip={len(r.roundtrip_checks) - r.failed_roundtrip}/{len(r.roundtrip_checks)} | "
            f"actions={len(r.covered_actions)}/{r.total_bound_actions} | "
            f"toasts={len(r.fallback_toasts)} | "
            f"excs={len(r.exceptions)} | dlgs={len(r.unexpected_dialogs)}"
        )

    if args.report_json is not None:
        args.report_json.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "ok": all_ok,
            "suites": [asdict(r) | {"ok": r.ok} for r in reports],
        }
        args.report_json.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8"
        )

    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
