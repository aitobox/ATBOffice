#!/usr/bin/env python3
# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial
"""Multi-round ``.cany`` evidence ledger and Round N vs. Round N-1 delta helper."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from scripts.office_diff.office_craft_diff import DEFAULT_CRAFT_CLI, run_craft_json


def record_finding(
    cany_path: Path,
    statement: str,
    evidence_ids: list[str],
    *,
    confidence: str = "observed",
    craft_cli: Path = DEFAULT_CRAFT_CLI,
) -> dict[str, Any]:
    """Record an evidence-backed finding in ``cany_path``."""
    if not evidence_ids:
        raise ValueError("record_finding requires at least one evidence_id")
    payload = {
        "statement": statement,
        "confidence": confidence,
        "evidence_ids": list(evidence_ids),
    }
    return run_craft_json(
        ["core-finding-record", "--json", "-"],
        craft_cli=craft_cli,
        project_cany=cany_path,
        stdin_text=json.dumps(payload, ensure_ascii=False),
        clean_room=True,
    )


def add_unknown(
    cany_path: Path,
    question: str,
    *,
    domain: str = "parity",
    severity: str = "medium",
    probes: list[str] | None = None,
    craft_cli: Path = DEFAULT_CRAFT_CLI,
) -> dict[str, Any]:
    """Record an open parity question in ``cany_path``."""
    payload = {
        "question": question,
        "domain": domain,
        "severity": severity,
        "probes": list(probes or []),
    }
    return run_craft_json(
        ["core-unknown-add", "--json", "-"],
        craft_cli=craft_cli,
        project_cany=cany_path,
        stdin_text=json.dumps(payload, ensure_ascii=False),
        clean_room=True,
    )


def write_handoff(
    cany_path: Path, text: str, *, craft_cli: Path = DEFAULT_CRAFT_CLI
) -> dict[str, Any]:
    """Update the handoff note in ``cany_path`` so the next round resumes cleanly."""
    return run_craft_json(
        ["core-handoff-write", "--json", "-"],
        craft_cli=craft_cli,
        project_cany=cany_path,
        stdin_text=json.dumps({"text": text}, ensure_ascii=False),
        clean_room=True,
    )


def export_evidence_bundle(
    cany_path: Path, out_bundle_path: Path, *, craft_cli: Path = DEFAULT_CRAFT_CLI
) -> dict[str, Any]:
    """Export all evidence and unknowns from ``cany_path`` to a verifiable JSON bundle."""
    out_bundle_path.parent.mkdir(parents=True, exist_ok=True)
    return run_craft_json(
        ["core-evidence-export", "--path", str(out_bundle_path.resolve()), "--overwrite"],
        craft_cli=craft_cli,
        project_cany=cany_path,
        clean_room=True,
    )


def compare_evidence_bundles(
    older_bundle: Path, newer_bundle: Path, *, craft_cli: Path = DEFAULT_CRAFT_CLI
) -> dict[str, Any]:
    """Compare two exported ``.cany`` evidence bundles via ``core-evidence-exports-compare``."""
    return run_craft_json(
        [
            "core-evidence-exports-compare",
            "--older-bundle",
            str(older_bundle.resolve()),
            "--newer-bundle",
            str(newer_bundle.resolve()),
        ],
        craft_cli=craft_cli,
        clean_room=False,  # the command refuses the flag
    )


def _metric(summary: dict[str, Any], *path: str, default: float = 0.0) -> float:
    cur: Any = summary
    for key in path:
        if not isinstance(cur, dict):
            return default
        cur = cur.get(key)
    try:
        return float(cur) if cur is not None else default
    except (TypeError, ValueError):
        return default


def compute_round_delta(
    current_summary: dict[str, Any],
    prev_summary: dict[str, Any] | None = None,
    bundle_diff: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Compute metric deltas across all 4 pillars between Round N and Round N-1."""
    cur_metrics = {
        "ui_score_pct": round(_metric(current_summary, "ui_parity", "score_pct"), 2),
        "ui_p0_blockers": len((current_summary.get("ui_parity") or {}).get("p0_blockers") or []),
        "critical_drop_files": int(_metric(current_summary, "corpus", "critical_drop_files")),
        "tier2_broken": int(_metric(current_summary, "tier2_broken_count")),
        "paired_passed": int(_metric(current_summary, "paired_actions", "passed")),
        "paired_total": int(_metric(current_summary, "paired_actions", "total")),
    }
    deltas: dict[str, dict[str, Any]] = {}
    if prev_summary:
        prev_metrics = {
            "ui_score_pct": round(_metric(prev_summary, "ui_parity", "score_pct"), 2),
            "ui_p0_blockers": len((prev_summary.get("ui_parity") or {}).get("p0_blockers") or []),
            "critical_drop_files": int(_metric(prev_summary, "corpus", "critical_drop_files")),
            "tier2_broken": int(_metric(prev_summary, "tier2_broken_count")),
            "paired_passed": int(_metric(prev_summary, "paired_actions", "passed")),
            "paired_total": int(_metric(prev_summary, "paired_actions", "total")),
        }
        for key, cur_val in cur_metrics.items():
            prev_val = prev_metrics[key]
            deltas[key] = {
                "prev": prev_val,
                "curr": cur_val,
                "delta": round(cur_val - prev_val, 2),
            }
    else:
        for key, cur_val in cur_metrics.items():
            deltas[key] = {"prev": None, "curr": cur_val, "delta": None}

    b_res = (bundle_diff or {}).get("result") if isinstance(bundle_diff, dict) else None
    b_counts = (b_res.get("counts") or {}) if isinstance(b_res, dict) else {}
    return {
        "has_previous": bool(prev_summary),
        "metrics": deltas,
        "bundle_diff_counts": b_counts,
    }


def format_round_delta_markdown(round_label: str, delta: dict[str, Any]) -> str:
    """Format a compact Round N vs. Round N-1 Markdown table."""
    lines = [
        f"## Round Delta ({round_label})",
        "",
        "| Metric | Previous | Current | Delta |",
        "|---|---:|---:|---:|",
    ]
    for key, info in (delta.get("metrics") or {}).items():
        prev = "-" if info["prev"] is None else str(info["prev"])
        curr = str(info["curr"])
        dv = info["delta"]
        d_str = "-" if dv is None else (f"+{dv}" if dv > 0 else str(dv))
        lines.append(f"| `{key}` | {prev} | {curr} | {d_str} |")
    bc = delta.get("bundle_diff_counts") or {}
    if bc:
        lines.extend(
            [
                "",
                f"Evidence bundle diff: added={bc.get('added', 0)}, "
                f"changed={bc.get('changed', 0)}, removed={bc.get('removed', 0)}.",
            ]
        )
    return "\n".join(lines) + "\n"
