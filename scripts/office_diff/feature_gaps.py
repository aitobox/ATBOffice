#!/usr/bin/env python3
# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial
"""Pillar 4 corpus-weighted missing-feature analyzer.

Scans OOXML ZIP packages (pure Python, no Qt) to measure real-world feature prevalence
across ``tests/docs/full_corpus/<app>/``, then combines those counts with ``ui_matrix.csv``
(``MISSING``, ``STUB_OR_BROKEN``, ``CLASSIC_ONLY``) to rank remediation priorities.
"""

from __future__ import annotations

import csv
import zipfile
from collections import defaultdict
from pathlib import Path
from typing import Any

from scripts.office_diff.asset_links import to_docs_cdn_url
from scripts.office_diff.office_craft_diff import get_app_profile

CORPUS_FEATURE_PROBES: dict[str, list[dict[str, Any]]] = {
    "word": [
        {"id": "omml_math", "label": "OMML Equations (m:oMath)", "xml_tokens": ("oMath",)},
        {
            "id": "track_changes",
            "label": "Tracked Changes (w:ins/w:del)",
            "xml_tokens": ("<w:ins ", "<w:del "),
        },
        {"id": "comments", "label": "Comments", "prefixes": ("word/comments",)},
        {"id": "floating_tables", "label": "Floating Tables (w:tblpPr)", "xml_tokens": ("tblpPr",)},
        {
            "id": "sdt_controls",
            "label": "Content Controls (w:sdt)",
            "xml_tokens": ("<w:sdt>", "<w:sdt "),
        },
        {"id": "macros_vba", "label": "VBA Macros", "prefixes": ("word/vbaProject.bin",)},
        {"id": "activex", "label": "ActiveX Controls", "prefixes": ("word/activeX/",)},
        {"id": "smartart", "label": "SmartArt Diagrams", "prefixes": ("word/diagrams/",)},
        {"id": "embeddings", "label": "Embedded OLE Objects", "prefixes": ("word/embeddings/",)},
        {"id": "charts", "label": "Embedded Charts", "prefixes": ("word/charts/",)},
    ],
    "excel": [
        {"id": "pivot_tables", "label": "PivotTables", "prefixes": ("xl/pivotTables/",)},
        {
            "id": "slicers_timelines",
            "label": "Slicers & Timelines",
            "prefixes": ("xl/slicers/", "xl/timelines/"),
        },
        {
            "id": "conditional_fmt",
            "label": "Conditional Formatting",
            "xml_tokens": ("conditionalFormatting",),
        },
        {"id": "data_validation", "label": "Data Validation", "xml_tokens": ("dataValidations",)},
        {"id": "charts", "label": "Charts", "prefixes": ("xl/charts/",)},
        {"id": "tables", "label": "Excel Tables", "prefixes": ("xl/tables/",)},
        {"id": "comments", "label": "Cell Comments", "prefixes": ("xl/comments",)},
        {"id": "macros_vba", "label": "VBA Macros", "prefixes": ("xl/vbaProject.bin",)},
        {"id": "activex", "label": "ActiveX Controls", "prefixes": ("xl/activeX/",)},
        {"id": "embeddings", "label": "Embedded OLE Objects", "prefixes": ("xl/embeddings/",)},
    ],
    "powerpoint": [
        {"id": "smartart", "label": "SmartArt Diagrams", "prefixes": ("ppt/diagrams/",)},
        {"id": "scene3d", "label": "3D Scene & Extrusion (a:scene3d)", "xml_tokens": ("scene3d",)},
        {
            "id": "wordart_warp",
            "label": "WordArt Text Warp (prstTxWarp)",
            "xml_tokens": ("prstTxWarp",),
        },
        {
            "id": "ea_vert_text",
            "label": "East-Asian Vertical Text (eaVert)",
            "xml_tokens": ("eaVert",),
        },
        {
            "id": "text_gradfill",
            "label": "Text/Shape Gradient Fill (gradFill)",
            "xml_tokens": ("gradFill",),
        },
        {
            "id": "animations_transitions",
            "label": "Animations & Transitions",
            "xml_tokens": ("<p:timing", "<p:transition"),
        },
        {"id": "charts", "label": "Embedded Charts", "prefixes": ("ppt/charts/",)},
        {"id": "comments", "label": "Slide Comments", "prefixes": ("ppt/comments/",)},
        {"id": "activex", "label": "ActiveX Controls", "prefixes": ("ppt/activeX/",)},
        {"id": "macros_vba", "label": "VBA Macros", "prefixes": ("ppt/vbaProject.bin",)},
    ],
}

_CONTENT_XML_HINTS: dict[str, tuple[str, ...]] = {
    "word": ("word/document.xml", "word/styles.xml", "word/header", "word/footer"),
    "excel": ("xl/worksheets/sheet", "xl/styles.xml"),
    "powerpoint": ("ppt/slides/slide", "ppt/slideMasters/", "ppt/slideLayouts/"),
}


def scan_corpus_features(app: str, corpus_dir: Path, *, limit: int = 0) -> dict[str, Any]:
    """Scan OOXML files in ``corpus_dir`` and count how many files use each feature."""
    profile = get_app_profile(app)
    probes = CORPUS_FEATURE_PROBES[profile.key]
    xml_hints = _CONTENT_XML_HINTS[profile.key]

    if not corpus_dir.is_dir():
        return {"app": profile.key, "total_ooxml_scanned": 0, "features": []}

    files = sorted(
        p
        for p in corpus_dir.iterdir()
        if p.is_file() and p.suffix.lower() in profile.ooxml_extensions
    )
    if limit > 0:
        files = files[:limit]

    counts: dict[str, int] = {str(p["id"]): 0 for p in probes}
    samples: dict[str, list[str]] = defaultdict(list)
    ext_counts: dict[str, int] = defaultdict(int)
    scanned = 0
    unreadable = 0

    for path in files:
        ext_counts[path.suffix.lower()] += 1
        try:
            with zipfile.ZipFile(path, "r") as zf:
                names = zf.namelist()
                xml_blob_parts: list[str] = []
                need_tokens = any(p.get("xml_tokens") for p in probes)
                if need_tokens:
                    for name in names:
                        if name.endswith(".xml") and any(name.startswith(h) for h in xml_hints):
                            try:
                                # Bound read per XML part to keep scans fast on huge files.
                                raw = zf.read(name)[:524_288]
                                xml_blob_parts.append(raw.decode("utf-8", errors="ignore"))
                            except Exception:
                                continue
                xml_blob = "\n".join(xml_blob_parts)
                for probe in probes:
                    pid = str(probe["id"])
                    prefixes = probe.get("prefixes") or ()
                    tokens = probe.get("xml_tokens") or ()
                    hit = any(any(n.startswith(px) for px in prefixes) for n in names) or any(
                        tok in xml_blob for tok in tokens
                    )
                    if hit:
                        counts[pid] += 1
                        if len(samples[pid]) < 3:
                            samples[pid].append(path.name)
                scanned += 1
        except Exception:
            unreadable += 1

    features = []
    for probe in probes:
        pid = str(probe["id"])
        cnt = counts[pid]
        pct = round((cnt / scanned) * 100.0, 2) if scanned else 0.0
        features.append(
            {
                "id": pid,
                "label": probe["label"],
                "file_count": cnt,
                "pct": pct,
                "sample_files": samples[pid],
                "sample_cdn_urls": [
                    u for f in samples[pid] if (u := to_docs_cdn_url(corpus_dir / f))
                ],
            }
        )
    features.sort(key=lambda f: (-f["file_count"], f["id"]))
    return {
        "app": profile.key,
        "total_ooxml_scanned": scanned,
        "unreadable_skipped": unreadable,
        "by_ext": dict(sorted(ext_counts.items())),
        "features": features,
    }


def _first_filled(row: dict[str, Any], *columns: str) -> str:
    """The first of ``columns`` with text in it (``ui_matrix.csv`` has ``control_name``)."""
    return next((v for c in columns if (v := str(row.get(c) or "").strip())), "")


def load_ui_gaps(ui_matrix_csv: Path | None, app: str) -> list[dict[str, Any]]:
    """Extract ``MISSING``, ``STUB_OR_BROKEN``, and ``CLASSIC_ONLY`` controls for ``app``."""
    if ui_matrix_csv is None or not ui_matrix_csv.is_file():
        return []
    gaps: list[dict[str, Any]] = []
    with ui_matrix_csv.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            row_app = str(row.get("app", "")).strip().lower()
            if row_app and row_app != app.lower():
                continue
            status = str(row.get("status", row.get("verdict", ""))).strip().upper()
            if status in ("MISSING", "STUB_OR_BROKEN", "CLASSIC_ONLY", "PARTIAL"):
                gaps.append(
                    {
                        "tab": str(row.get("tab", row.get("ms_tab", ""))).strip(),
                        "label": _first_filled(row, "control_name", "label", "ms_label"),
                        "status": status,
                        "priority": str(row.get("priority", row.get("tier", "P1"))).strip(),
                    }
                )
    return gaps


def rank_feature_gaps(
    app: str, corpus_scan: dict[str, Any], ui_gaps: list[dict[str, Any]]
) -> dict[str, Any]:
    """Produce a corpus-weighted priority ranking across UI and OOXML feature gaps."""
    profile = get_app_profile(app)
    status_counts: dict[str, int] = defaultdict(int)
    for g in ui_gaps:
        status_counts[g["status"]] += 1

    ranked: list[dict[str, Any]] = []
    for feat in corpus_scan.get("features") or []:
        pct = float(feat.get("pct", 0.0))
        cnt = int(feat.get("file_count", 0))
        # Impact score weighted by corpus prevalence.
        if pct >= 15.0:
            priority = "P0"
        elif pct >= 3.0 or cnt >= 5:
            priority = "P1"
        else:
            priority = "P2"
        ranked.append(
            {
                "id": feat["id"],
                "label": feat["label"],
                "priority": priority,
                "impact_score": round(pct * 10.0 + min(cnt, 50), 1),
                "corpus_files": cnt,
                "corpus_pct": pct,
                "sample_files": feat.get("sample_files", []),
                "sample_cdn_urls": feat.get("sample_cdn_urls", []),
                "recommended_action": (
                    f"Add focus:{feat['id']} paired scenario to "
                    f"scripts/office_diff/scenarios/{profile.key}.json"
                ),
            }
        )
    ranked.sort(key=lambda r: (-r["impact_score"], r["id"]))
    return {
        "app": profile.key,
        "total_ooxml_scanned": corpus_scan.get("total_ooxml_scanned", 0),
        "ui_gap_counts": dict(status_counts),
        "top_ui_gaps": [g for g in ui_gaps if g["status"] in ("STUB_OR_BROKEN", "MISSING")][:25],
        "ranked_corpus_features": ranked,
    }
