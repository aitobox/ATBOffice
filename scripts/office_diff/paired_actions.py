#!/usr/bin/env python3
# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial
# ruff: noqa: E501
"""Paired same-document / same-action runner for Pillars 1, 2, and 3.

Drives declarative scenarios from ``scripts/office_diff/scenarios/<app>.json`` across:
- Pillar 1 (GUI): live UIA walkthrough verification (``runtime-ui-walkthrough-record``)
- Pillar 2 (Data): paired Office 2010 COM vs. ATBOffice Control ``CommandBus`` edits,
  ``core-archives-compare`` (``clean_room=False``), ``lxml`` structural invariants, and
  bidirectional reopen (ATB saved -> Office COM, Office saved -> ATB FormatAdapter)
- Pillar 3 (Visual): ``craft-anything-cli web-pixels-compare --common-area`` (SSIM + layout)
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import time
import zipfile
from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from pathlib import Path
from typing import Any

import lxml.etree as LET

from scripts.office_diff.asset_links import to_docs_cdn_url
from scripts.office_diff.office_craft_diff import (
    ATB_PY,
    BASE_PY,
    DEFAULT_CRAFT_CLI,
    REPO_ROOT,
    SRC_ROOT,
    AppProfile,
    _compare_archive_pair,
    _run_live_walkthrough,
    _set_ui_style,
    get_app_profile,
    run_craft_json,
)

SCENARIOS_DIR = Path(__file__).resolve().parent / "scenarios"
REQUIRED_SCENARIO_KEYS = (
    "id",
    "tier",
    "topic",
    "title",
    "fixture",
    "office_ops",
    "atb_ops",
    "verify",
)


def load_scenarios(
    app: str,
    scenarios_dir: Path | None = None,
    *,
    tier: str = "all",
    scenario_id: str = "",
) -> list[dict[str, Any]]:
    """Load and validate declarative scenarios for ``app``.

    The library is ``<app>.json`` plus one ``<app>_*.json`` for each later round. A
    scenario takes the place of an earlier one when its ``replaces`` names that id.
    """
    profile = get_app_profile(app)
    base_dir = scenarios_dir if scenarios_dir is not None else SCENARIOS_DIR
    main = base_dir / f"{profile.key}.json"
    paths = [p for p in (main, *sorted(base_dir.glob(f"{profile.key}_*.json"))) if p.is_file()]
    if not paths:
        raise FileNotFoundError(f"Scenario library not found: {main}")
    entries: list[tuple[Path, int, Any]] = []
    for path in paths:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, list):
            raise ValueError(f"Scenario library must be a JSON list: {path}")
        entries += [(path, idx, item) for idx, item in enumerate(data)]

    replaced = {
        str(i["replaces"]) for _, _, i in entries if isinstance(i, dict) and "replaces" in i
    }
    seen_ids: set[str] = set()
    validated: list[dict[str, Any]] = []
    for path, idx, item in entries:
        if not isinstance(item, dict):
            raise ValueError(f"Scenario #{idx} in {path.name} is not a JSON object")
        missing = [k for k in REQUIRED_SCENARIO_KEYS if k not in item]
        if missing:
            raise ValueError(f"Scenario #{idx} in {path.name} missing keys: {missing}")
        sid = str(item["id"])
        if sid in seen_ids:
            raise ValueError(f"Duplicate scenario id {sid!r} in {path.name}")
        seen_ids.add(sid)
        if sid in replaced:
            continue
        stier = str(item["tier"])
        if stier != "core" and not stier.startswith("focus:"):
            raise ValueError(
                f"Scenario {sid!r} has invalid tier {stier!r}; expected 'core' or 'focus:<topic>'"
            )
        if scenario_id and sid != scenario_id:
            continue
        if tier != "all" and stier != tier:
            continue
        validated.append(item)
    return validated


def parse_web_pixels_compare(payload: dict[str, Any]) -> dict[str, Any]:
    """Normalize JSON output from ``craft-anything-cli web-pixels-compare``."""
    res = payload.get("result") if isinstance(payload, dict) else None
    if not isinstance(res, dict):
        return {
            "ok": False,
            "error": "missing_result",
            "evidence_id": "",
            "perceptual_similarity": None,
            "layout_similarity": None,
            "difference_fraction": None,
            "max_channel_delta": None,
            "changed_bounding_box": None,
            "summary": "",
        }
    return {
        "ok": True,
        "error": "",
        "evidence_id": str(payload.get("id", "")),
        "comparable": bool(res.get("comparable", False)),
        "identical": bool(res.get("identical", False)),
        "perceptual_similarity": res.get("perceptual_similarity"),
        "layout_similarity": res.get("layout_similarity"),
        "difference_fraction": res.get("difference_fraction"),
        "differing_pixels": res.get("differing_pixels"),
        "max_channel_delta": res.get("max_channel_delta"),
        "changed_bounding_box": res.get("changed_bounding_box"),
        "summary": str(payload.get("summary", "")),
    }


def compare_pixels_craft(
    before_png: Path,
    after_png: Path,
    *,
    craft_cli: Path = DEFAULT_CRAFT_CLI,
    project_cany: Path | None = None,
    tolerance: int = 8,
    common_area: bool = True,
    timeout: int = 30,
) -> dict[str, Any]:
    """Compare two PNGs using ``craft-anything-cli --clean-room web-pixels-compare --json -``."""
    req = {
        "before": {"path": str(before_png.resolve())},
        "after": {"path": str(after_png.resolve())},
        "common_area": common_area,
        "tolerance": tolerance,
    }
    try:
        payload = run_craft_json(
            ["web-pixels-compare", "--json", "-"],
            craft_cli=craft_cli,
            timeout=timeout,
            allow_run=False,
            clean_room=True,
            stdin_text=json.dumps(req, ensure_ascii=False),
            project_cany=project_cany,
        )
        return parse_web_pixels_compare(payload)
    except Exception as exc:
        return {
            "ok": False,
            "error": str(exc)[:300],
            "evidence_id": "",
            "perceptual_similarity": None,
            "layout_similarity": None,
            "difference_fraction": None,
            "max_channel_delta": None,
            "changed_bounding_box": None,
            "summary": "",
        }


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


FMT_SCHEME_LISTS = ("fillStyleLst", "lnStyleLst", "effectStyleLst", "bgFillStyleLst")


def short_theme_lists(theme: Any) -> list[str]:
    """The style lists of a theme part with fewer than the three entries ECMA-376 asks for.

    Excel 2010 refuses to open a workbook with such a theme (#919).
    """
    scheme = next(theme.iter("{*}fmtScheme"), None)
    if scheme is None:
        return ["fmtScheme:missing"]
    counts = {_local_name(el.tag): len(el) for el in scheme if isinstance(el.tag, str)}
    return [f"{name}:{counts.get(name, 0)}" for name in FMT_SCHEME_LISTS if counts.get(name, 0) < 3]


def inspect_ooxml_semantics(
    app: str, saved_path: Path, expected_prefixes: list[str] | tuple[str, ...] = ()
) -> dict[str, Any]:
    """Validate ZIP CRC, XML well-formedness, expected parts, and app OOXML invariants."""
    profile = get_app_profile(app)
    issues: list[str] = []
    if not saved_path.is_file():
        return {"ok": False, "zip_valid": False, "xml_valid": False, "issues": ["missing_file"]}

    try:
        with zipfile.ZipFile(saved_path, "r") as zf:
            bad_crc = zf.testzip()
            if bad_crc is not None:
                return {
                    "ok": False,
                    "zip_valid": False,
                    "xml_valid": False,
                    "issues": [f"bad_crc:{bad_crc}"],
                }
            names = [info.filename for info in zf.infolist() if not info.is_dir()]
            name_set = set(names)
            xml_docs: dict[str, Any] = {}
            for member in names:
                if member.lower().endswith((".xml", ".rels")):
                    try:
                        xml_docs[member] = LET.fromstring(zf.read(member))
                    except Exception as exc:
                        issues.append(f"xml_parse_error:{member}:{exc}"[:200])

            for prefix in expected_prefixes:
                if not any(n.startswith(prefix) for n in names):
                    issues.append(f"missing_expected_prefix:{prefix}")

            # App-specific structural invariants.
            if profile.key == "word":
                doc_el = xml_docs.get("word/document.xml")
                if doc_el is None:
                    issues.append("missing_part:word/document.xml")
                elif not any(_local_name(child.tag) == "body" for child in doc_el):
                    issues.append("word_document_missing_body")
            elif profile.key == "excel":
                wb_el = xml_docs.get("xl/workbook.xml")
                if wb_el is None:
                    issues.append("missing_part:xl/workbook.xml")
                elif not any(_local_name(child.tag) == "sheets" for child in wb_el):
                    issues.append("excel_workbook_missing_sheets")
                for member, root in xml_docs.items():
                    if re.fullmatch(r"xl/theme/theme[^/]*\.xml", member):
                        issues += [f"theme_list_too_short:{s}" for s in short_theme_lists(root)]
            elif profile.key == "powerpoint":
                pres_el = xml_docs.get("ppt/presentation.xml")
                if pres_el is None:
                    issues.append("missing_part:ppt/presentation.xml")
                else:
                    child_names = [_local_name(c.tag) for c in pres_el]
                    if "notesMasterIdLst" in child_names and "sldIdLst" in child_names:
                        if child_names.index("notesMasterIdLst") > child_names.index("sldIdLst"):
                            issues.append("ppt_notesMasterIdLst_after_sldIdLst")
                    if "handoutMasterIdLst" in child_names and "sldIdLst" in child_names:
                        if child_names.index("handoutMasterIdLst") > child_names.index("sldIdLst"):
                            issues.append("ppt_handoutMasterIdLst_after_sldIdLst")
                # Check PowerPoint 2010 notesMaster/slideMaster theme sharing defect.
                sm_rels = xml_docs.get("ppt/slideMasters/_rels/slideMaster1.xml.rels")
                nm_rels = xml_docs.get("ppt/notesMasters/_rels/notesMaster1.xml.rels")
                if sm_rels is not None and nm_rels is not None:
                    sm_themes = {
                        c.attrib.get("Target", "")
                        for c in sm_rels
                        if "theme" in c.attrib.get("Type", "")
                    }
                    nm_themes = {
                        c.attrib.get("Target", "")
                        for c in nm_rels
                        if "theme" in c.attrib.get("Type", "")
                    }
                    shared = sm_themes & nm_themes
                    if shared:
                        issues.append(f"ppt_notesMaster_shares_theme:{','.join(sorted(shared))}")

            xml_valid = not any(i.startswith("xml_parse_error:") for i in issues)
            return {
                "ok": len(issues) == 0,
                "zip_valid": True,
                "xml_valid": xml_valid,
                "member_count": len(name_set),
                "issues": issues,
            }
    except Exception as exc:
        return {
            "ok": False,
            "zip_valid": False,
            "xml_valid": False,
            "issues": [f"zip_open_error:{type(exc).__name__}:{exc}"[:200]],
        }


def row_height_changes(source: Path, saved: Path) -> list[str]:
    """Rows of ``source`` whose ``ht`` or ``customHeight`` differs in ``saved``.

    A height added to a row that has none shows as ``None -> "14.25"``: Excel then stops
    sizing the row itself, and everything below it moves.
    """

    def heights(path: Path) -> dict[str, dict[str, tuple[str | None, bool]]]:
        out: dict[str, dict[str, tuple[str | None, bool]]] = {}
        with zipfile.ZipFile(path) as zf:
            for name in zf.namelist():
                if not re.fullmatch(r"xl/worksheets/[^/]+\.xml", name):
                    continue
                rows = out.setdefault(name, {})
                for row in LET.fromstring(zf.read(name)).iter("{*}row"):
                    fixed = row.get("customHeight") in ("1", "true")
                    rows[row.get("r") or ""] = (row.get("ht"), fixed)
        return out

    before, after = heights(source), heights(saved)
    changes = []
    for sheet, rows in before.items():
        for r in {**rows, **after.get(sheet, {})}:
            old, new = (rows.get(r), after.get(sheet, {}).get(r))
            old, new = old or (None, False), new or (None, False)
            if old != new:
                changes.append(f"{sheet}:{r}:{old} -> {new}")
    return changes


def col_width_changes(source: Path, saved: Path) -> list[str]:
    """Columns whose ``<col width>`` text differs in ``saved``.

    Excel keeps the text of a column nobody resized; rounded, it moves every column after
    it (#922).
    """

    def widths(path: Path) -> dict[str, dict[int, str]]:
        out: dict[str, dict[int, str]] = {}
        with zipfile.ZipFile(path) as zf:
            for name in zf.namelist():
                if not re.fullmatch(r"xl/worksheets/[^/]+\.xml", name):
                    continue
                cols = out.setdefault(name, {})
                for col in LET.fromstring(zf.read(name)).iter("{*}col"):
                    if col.get("width") is not None:
                        span = range(int(col.get("min")), int(col.get("max")) + 1)
                        cols.update(dict.fromkeys(span, col.get("width")))
        return out

    before, after = widths(source), widths(saved)
    return [
        f"{sheet}:{_column_letters(c - 1)}:{width} -> {after.get(sheet, {}).get(c)}"
        for sheet, cols in before.items()
        for c, width in cols.items()
        if after.get(sheet, {}).get(c) != width
    ]


#: ``<sheetView>`` attributes a save must not drop, change or invent (#966, #971).
_VIEW_ATTRS = (
    "zoomScale",
    "zoomScaleNormal",
    "zoomScaleSheetLayoutView",
    "zoomScalePageLayoutView",
    "rightToLeft",
    "showOutlineSymbols",
    "defaultGridColor",
    "colorId",
)
_PROTECT_WORKBOOK = ("ledger.protect.workbook", "ledger.protect.unprotect_workbook")


def readable_copy(source: Path, copy: Path) -> Path:
    """``source``, or a readable ``copy`` where Excel's default password encrypts it.

    Excel and Ledger open such a workbook without asking (58616.xlsx, #994), but the
    checks here read the package itself.
    """
    from atboffice.vfs.crypto import EXCEL_DEFAULT_PASSWORD, decrypt_package, is_encrypted_package

    if source.suffix.lower() not in (".xlsx", ".xlsm") or not is_encrypted_package(source):
        return source
    copy.parent.mkdir(parents=True, exist_ok=True)
    copy.write_bytes(decrypt_package(source.read_bytes(), EXCEL_DEFAULT_PASSWORD))
    return copy


def _selected_tabs(views: Mapping[str, Sequence[Mapping[str, str]]]) -> set[str]:
    """The sheets whose tab is selected in the first window."""
    return {
        sheet
        for sheet, found in views.items()
        if found and found[0].get("tabSelected") in ("1", "true")
    }


def workbook_markup_changes(
    source: Path, saved: Path, ops: Collection[Mapping[str, Any]] = ()
) -> list[str]:
    """Workbook protection and sheet view markup that differs though no operation is about it.

    A group of selected tabs the source did not have counts as well (#993).

    ``ops`` are the scenario's ``ledger.*`` operations: those that protect the workbook or
    set the view may change what they are for.
    """
    cmds = [str(op.get("cmd", "")) for op in ops]

    def read(path: Path) -> tuple[list[dict[str, str]], dict[str, list[dict[str, str]]]]:
        views: dict[str, list[dict[str, str]]] = {}
        with zipfile.ZipFile(path) as zf:
            book = LET.fromstring(zf.read("xl/workbook.xml"))
            for name in zf.namelist():
                if re.fullmatch(r"xl/worksheets/[^/]+\.xml", name):
                    root = LET.fromstring(zf.read(name))
                    found = root.iterfind("{*}sheetViews/{*}sheetView")
                    views[name] = [dict(view.attrib) for view in found]
        return [dict(el.attrib) for el in book.iterfind("{*}workbookProtection")], views

    (locks, views), (new_locks, new_views) = read(source), read(saved)
    changes = []
    if locks != new_locks and not any(cmd in _PROTECT_WORKBOOK for cmd in cmds):
        changes.append(f"workbookProtection:{locks} -> {new_locks}")
    old_tabs, new_tabs = _selected_tabs(views), _selected_tabs(new_views)
    if len(new_tabs) > 1 and new_tabs - old_tabs:
        # Excel opens the file with these sheets grouped and edits them together.
        changes.append(f"tabSelected:{sorted(old_tabs)} -> {sorted(new_tabs)}")
    if any(cmd.startswith("ledger.view.") for cmd in cmds):
        return changes
    for sheet, old in views.items():
        for i, view in enumerate(old):
            now = new_views.get(sheet, [])[i : i + 1] or [{}]
            changes += [
                f"{sheet}:sheetView/{attr}:{view.get(attr)} -> {now[0].get(attr)}"
                for attr in _VIEW_ATTRS
                if view.get(attr) != now[0].get(attr)
            ]
    return changes


_NOTE_SHAPE_RE = re.compile(r"<v:shape\b[^>]*>.*?</v:shape>", re.DOTALL)


def _note_field(shape: str, tag: str) -> list[int]:
    m = re.search(rf"<x:{tag}>([^<]*)</x:{tag}>", shape)
    return [int(v) for v in re.findall(r"-?\d+", m.group(1))] if m else []


def _column_letters(col: int) -> str:
    letters = ""
    col += 1
    while col:
        col, rest = divmod(col - 1, 26)
        letters = chr(65 + rest) + letters
    return letters


def _comment_facts(path: Path) -> dict[str, dict[str, Any]]:
    """Per part, by cell: the VML ``x:Anchor`` of each note, the ``<r>`` runs of each comment."""
    out: dict[str, dict[str, Any]] = {}
    with zipfile.ZipFile(path) as zf:
        for name in zf.namelist():
            if re.fullmatch(r"xl/drawings/[^/]+\.vml", name):
                notes = out.setdefault(name, {})
                vml = zf.read(name).decode("utf-8", errors="replace")
                for shape in _NOTE_SHAPE_RE.findall(vml):
                    row, col = _note_field(shape, "Row"), _note_field(shape, "Column")
                    if 'ObjectType="Note"' in shape and row and col:
                        ref = f"{_column_letters(col[0])}{row[0] + 1}"
                        notes[ref] = _note_field(shape, "Anchor")
            elif re.fullmatch(r"xl/comments[^/]*\.xml", name):
                texts = out.setdefault(name, {})
                for comment in LET.fromstring(zf.read(name)).iter("{*}comment"):
                    runs = comment.findall("{*}text/{*}r")
                    texts[comment.get("ref") or ""] = [
                        LET.tostring(run, method="c14n", with_tail=False) for run in runs
                    ]
    return out


def comment_changes(source: Path, saved: Path, edited: Collection[str] = ()) -> list[str]:
    """Comments whose note box or rich text runs differ in ``saved``, but for ``edited`` cells.

    Excel opens a file whose notes lost their ``x:Anchor`` or their runs without complaint
    and draws them over A1 in plain text (#901), so reopening it cannot tell.
    """
    after = _comment_facts(saved)
    changes = []
    for part, facts in _comment_facts(source).items():
        what = "anchor" if part.endswith(".vml") else "rich text"
        for ref, old in facts.items():
            new = after.get(part, {}).get(ref)
            if ref not in edited and new != old:
                changes.append(f"{part}:{ref}:{what} {'missing' if new is None else 'changed'}")
    # Whatever was edited, no note may be left without a place.
    changes += [
        f"{part}:{ref}:no anchor"
        for part, facts in after.items()
        for ref, anchor in facts.items()
        if part.endswith(".vml") and len(anchor) != 8
    ]
    return changes


def edited_comments(ops: list[dict[str, Any]]) -> set[str]:
    """The cells whose comment a scenario edits itself."""
    return {
        str(op.get("params", {}).get("cell", "")).upper()
        for op in ops
        if str(op.get("cmd", "")).startswith("ledger.comment.")
    }


def validation_changes(source: Path, saved: Path) -> list[str]:
    """Worksheet parts whose data validation rules differ in ``saved``."""

    def rules(path: Path) -> dict[str, list[bytes]]:
        with zipfile.ZipFile(path) as zf:
            return {
                name: [
                    LET.tostring(rule, method="c14n", with_tail=False)
                    for rule in LET.fromstring(zf.read(name)).iter("{*}dataValidation")
                ]
                for name in zf.namelist()
                if re.fullmatch(r"xl/worksheets/[^/]+\.xml", name)
            }

    before, after = rules(source), rules(saved)
    return [part for part, found in before.items() if after.get(part) != found]


LAYOUT_TAGS = ("docGrid", "wBefore", "wAfter")
COMMENT_MARKS = ("commentRangeStart", "commentRangeEnd", "commentReference")


def comment_mark_drops(source: Path, saved: Path) -> list[str]:
    """Comment marks of ``source`` that ``saved`` has fewer of, in the body and elsewhere.

    Word opens a file that lost the end of a comment's range without complaint, but shows
    neither the comment nor its shading (#893), so reopening it cannot tell.
    """

    def counts(path: Path) -> dict[tuple[str, str], int]:
        found: dict[tuple[str, str], int] = {}
        with zipfile.ZipFile(path) as zf:
            for name in zf.namelist():
                if not re.fullmatch(r"word/[^/]+\.xml", name):
                    continue
                where = name if name == "word/document.xml" else "other parts"
                root = LET.fromstring(zf.read(name))
                for mark in COMMENT_MARKS:
                    key = (where, mark)
                    found[key] = found.get(key, 0) + sum(1 for _ in root.iter(f"{{*}}{mark}"))
        return found

    before, after = counts(source), counts(saved)
    return [
        f"{where}:{mark}:{count} -> {after.get((where, mark), 0)}"
        for (where, mark), count in before.items()
        if after.get((where, mark), 0) < count
    ]


#: Markup of tables, cells and runs that nobody notices until it is gone (#957, #958, #962).
UNTOUCHED_TAGS = ("tblW", "noWrap", "hideMark", "webHidden", "bookmarkStart", "bookmarkEnd")


def _body_markup(path: Path) -> tuple[dict[str, int], dict[str, tuple[int, int]]]:
    """Counts of ``UNTOUCHED_TAGS`` in the body, and the font slots of each paragraph.

    Bookmark marks between blocks, rows or cells are counted apart. The second result maps
    the text of a paragraph to how much of it has ``w:hint="eastAsia"`` and how much names
    SimSun for East Asian text. Characters are counted, since a save may join equal runs;
    the paragraph mark counts as one.
    """
    with zipfile.ZipFile(path) as zf:
        root = LET.fromstring(zf.read("word/document.xml"))
    counts: dict[str, int] = {}
    for tag in UNTOUCHED_TAGS:
        for el in root.iter(f"{{*}}{tag}"):
            outside = tag.startswith("bookmark") and not any(
                _local_name(up.tag) == "p" for up in el.iterancestors()
            )
            name = f"{tag} between blocks" if outside else tag
            counts[name] = counts.get(name, 0) + 1

    fonts: dict[str, tuple[int, int]] = {}
    for p in root.iter("{*}p"):
        text, hinted, simsun = "", 0, 0
        for r_fonts in p.iterfind("{*}pPr/{*}rPr/{*}rFonts"):
            slots = {_local_name(str(k)): v for k, v in r_fonts.attrib.items()}
            hinted += slots.get("hint") == "eastAsia"
            simsun += slots.get("eastAsia") == "SimSun"
        for run in p.iter("{*}r"):
            if next(run.iterancestors("{*}p")) is not p:
                continue  # in a text box, which has paragraphs of its own
            own = "".join(t.text or "" for t in run.iterfind("{*}t"))
            text += own
            for r_fonts in run.iterfind("{*}rPr/{*}rFonts"):
                slots = {_local_name(str(k)): v for k, v in r_fonts.attrib.items()}
                hinted += len(own) * (slots.get("hint") == "eastAsia")
                simsun += len(own) * (slots.get("eastAsia") == "SimSun")
        old = fonts.get(text, (0, 0))
        fonts[text] = (old[0] + hinted, old[1] + simsun)
    return counts, fonts


#: Section and paragraph markup that must not get less (#982, #983, #987).
KEPT_ELEMENTS = {
    "pgNumType": "{*}sectPr/{*}pgNumType",
    "sectPr/type": "{*}sectPr/{*}type",
    "formProt": "{*}sectPr/{*}formProt",
    "bidi": "{*}pPr/{*}bidi",
}
#: Attributes that bind the fonts and colour of a run to the theme.
THEME_ATTRS = {
    "rFonts": ("asciiTheme", "hAnsiTheme", "eastAsiaTheme", "cstheme"),
    "color": ("themeColor",),
}
_STORY_PART = re.compile(r"word/(document|header\d*|footer\d*|footnotes|endnotes)\.xml")


def _run_weight(run: Any) -> int:
    """How much a run holds: its characters, or 1 for a drawing, a field mark or a tab.

    A save may join equal runs and leave out empty ones, so runs cannot be counted.
    """
    text = sum(len(run_text.text or "") for run_text in run.iterfind("{*}t"))
    text += sum(len(code.text or "") for code in run.iterfind("{*}instrText"))
    if text:
        return text
    empty = ("rPr", "lastRenderedPageBreak", "t", "instrText")
    return int(any(_local_name(str(el.tag)) not in empty for el in run))


def _run_details(p: Any) -> tuple[str, Counter[str]]:
    """The text of a paragraph, and how much of it has each detail of its runs."""
    text, found = "", Counter[str]()
    details = [(1, r_pr) for r_pr in p.iterfind("{*}pPr/{*}rPr")]  # the paragraph mark
    for run in p.iter("{*}r"):
        if next(run.iterancestors("{*}p")) is not p:
            continue  # in a text box, which has paragraphs of its own
        text += "".join(t.text or "" for t in run.iterfind("{*}t"))
        details += [(_run_weight(run), r_pr) for r_pr in run.iterfind("{*}rPr")]
    for weight, r_pr in details:
        for tag in ("noProof", "lang"):
            found[tag] += weight * (r_pr.find(f"{{*}}{tag}") is not None)
        for tag, names in THEME_ATTRS.items():
            el = r_pr.find(f"{{*}}{tag}")
            slots = {_local_name(str(k)) for k in el.attrib} if el is not None else set()
            for name in names:
                found[f"{tag}/{name}"] += weight * (name in slots)
    return text, found


def _story_details(path: Path) -> tuple[Counter[str], dict[str, Counter[str]]]:
    """Counts for every story of the file, and the run details of each paragraph's text."""
    counts: Counter[str] = Counter()
    runs: dict[str, Counter[str]] = {}
    with zipfile.ZipFile(path) as zf:
        for part in filter(_STORY_PART.fullmatch, zf.namelist()):
            root = LET.fromstring(zf.read(part))
            for name, where in KEPT_ELEMENTS.items():
                counts[f"{part}:{name}"] = len(root.findall(f".//{where}"))
            counts[f"{part}:tblCellMar"] = len(root.findall(".//{*}tblPr/{*}tblCellMar"))
            for note in root.iterfind("*"):
                kind = {_local_name(str(k)): v for k, v in note.attrib.items()}.get("type")
                if _local_name(str(note.tag)) in ("footnote", "endnote") and kind:
                    counts[f"{part}:{kind}/pPr"] += len(note.findall(".//{*}pPr"))
            for p in root.iter("{*}p"):
                text, found = _run_details(p)
                if not text and not any(_run_weight(run) for run in p.iter("{*}r")):
                    continue  # an empty paragraph, which an edit may have filled
                key = f"{part}: {text}"
                runs[key] = runs.get(key, Counter()) + found
    return counts, runs


def detail_changes(source: Path, saved: Path) -> list[str]:
    """Section, run and note details ``saved`` lost, and languages or margins it gained.

    Quire once dropped the first and wrote the second into every run and table (#982-#984).
    A paragraph whose text is no longer there was edited; its runs are not compared.
    """
    before, before_runs = _story_details(source)
    after, after_runs = _story_details(saved)
    changes = []
    for name in sorted({*before, *after}):
        old, new = before[name], after[name]
        if new > old if name.endswith(":tblCellMar") else new < old:
            changes.append(f"{name}:{old} -> {new}")
    for key, old_details in before_runs.items():
        new_details = after_runs.get(key)
        if new_details is None:
            continue
        for name in sorted({*old_details, *new_details}):
            old, new = old_details[name], new_details[name]
            if new > old if name == "lang" else new < old:
                changes.append(f"{name}:{old} -> {new} in {key[:60]!r}")
    return changes


def untouched_markup_changes(source: Path, saved: Path) -> list[str]:
    """Markup of the body that ``saved`` lost, or a face it gained, where nothing was edited.

    A paragraph whose text is no longer there was edited; its fonts are not compared.
    """
    before, before_fonts = _body_markup(source)
    after, after_fonts = _body_markup(saved)
    changes = [
        f"{name}:{count} -> {after.get(name, 0)}"
        for name, count in before.items()
        if after.get(name, 0) < count
    ]
    for text, (hinted, simsun) in before_fonts.items():
        if text not in after_fonts:
            continue
        now_hinted, now_simsun = after_fonts[text]
        if now_hinted < hinted:
            changes.append(f"rFonts/hint:{hinted} -> {now_hinted} in {text[:40]!r}")
        if now_simsun > simsun:
            changes.append(f"rFonts/eastAsia=SimSun:{simsun} -> {now_simsun} in {text[:40]!r}")
    return changes + detail_changes(source, saved)


def layout_markup_drops(source: Path, saved: Path) -> list[str]:
    """Layout markup of the body that ``saved`` has less of than ``source``.

    These set line pitch, paragraph spacing and row offsets. Word opens a file without them
    cleanly and lays it out differently (#926, #927), so reopening it cannot tell.
    """

    def counts(path: Path) -> dict[str, int]:
        with zipfile.ZipFile(path) as zf:
            root = LET.fromstring(zf.read("word/document.xml"))
        found = {tag: sum(1 for _ in root.iter(f"{{*}}{tag}")) for tag in LAYOUT_TAGS}
        zeros = dict.fromkeys(("before", "after"), 0)
        for el in root.iter("{*}spacing"):
            values = {_local_name(str(name)): value for name, value in el.attrib.items()}
            for side in zeros:
                zeros[side] += values.get(side) == "0"
        return found | {f'spacing/{side}="0"': count for side, count in zeros.items()}

    before, after = counts(source), counts(saved)
    return [f"{n}:{count} -> {after[n]}" for n, count in before.items() if after[n] < count]


def added_parts(source: Path, saved: Path, prefixes: Collection[str]) -> list[str]:
    """Parts under ``prefixes`` that ``saved`` has and ``source`` has not.

    A chart or diagram nobody edited keeps its parts, so a new one is a copy of it
    written anew from the model (#912, #913).
    """
    with zipfile.ZipFile(source) as before, zipfile.ZipFile(saved) as after:
        added = set(after.namelist()) - set(before.namelist())
    return sorted(name for name in added if name.startswith(tuple(prefixes)))


def duplicated_media(source: Path, saved: Path) -> list[str]:
    """New media parts of ``saved`` with the bytes of one ``source`` has (#951).

    This holds for every scenario: a picture nobody touched is never written again.
    """
    with zipfile.ZipFile(source) as before, zipfile.ZipFile(saved) as after:
        old = set(before.namelist())
        known = {before.read(name) for name in old if name.startswith("ppt/media/")}
        new = [n for n in after.namelist() if n.startswith("ppt/media/") and n not in old]
        return sorted(name for name in new if after.read(name) in known)


def missing_xml_elements(saved: Path, required: Mapping[str, Collection[str]]) -> list[str]:
    """``part:element`` for each element ``required`` names that its part does not have.

    ``required`` maps a part to local names, as ``{"ppt/slides/slide1.xml": ["controls"]}``.
    """
    missing: list[str] = []
    with zipfile.ZipFile(saved) as zf:
        names = set(zf.namelist())
        for part, elements in required.items():
            found: set[str] = set()
            if part in names:
                root = LET.fromstring(zf.read(part))
                found = {_local_name(el.tag) for el in root.iter() if isinstance(el.tag, str)}
            missing += [f"{part}:{name}" for name in elements if name not in found]
    return missing


def compare_paired_saves(
    app: str,
    orig_path: Path,
    atb_saved: Path,
    *,
    office_saved: Path | None = None,
    craft_cli: Path = DEFAULT_CRAFT_CLI,
    project_cany: Path | None = None,
) -> dict[str, Any]:
    """Run ``core-archives-compare`` (``clean_room=False``) on orig vs ATB and Office vs ATB.

    The evidence goes into ``project_cany``, where ``round-ledger`` looks its ids up.
    """
    out: dict[str, Any] = {
        "orig_vs_atb": _compare_archive_pair(
            app,
            orig_path,
            atb_saved,
            craft_cli=craft_cli,
            mode="all",
            timeout=30,
            project_cany=project_cany,
        )
    }
    if office_saved is not None and office_saved.is_file():
        out["office_vs_atb"] = _compare_archive_pair(
            app,
            office_saved,
            atb_saved,
            craft_cli=craft_cli,
            mode="all",
            timeout=30,
            project_cany=project_cany,
        )
    else:
        out["office_vs_atb"] = None
    return out


def _apply_atb_ops_and_save(
    profile: AppProfile, src: Path, dst: Path, atb_ops: list[dict[str, Any]]
) -> dict[str, Any]:
    """Execute ``atb_ops`` on ``src`` via Control ``CommandBus`` and save to ``dst``.

    A ``"$last"`` parameter stands for the shape the previous insert made.
    """
    from atboffice.control.commands import get_command_bus
    from atboffice.control.session import get_session_manager
    from atboffice.model.formats import ReadOptions, WriteOptions

    t0 = time.perf_counter()
    sm = get_session_manager()
    bus = get_command_bus()
    ops_log: list[dict[str, Any]] = []
    last_shape = ""
    dst.parent.mkdir(parents=True, exist_ok=True)

    if profile.key == "word":
        from atboffice.modules.writer.commands.session import QuireSession
        from atboffice.modules.writer.io.adapters import read_document, write_document

        model = read_document(src, ReadOptions(path=src)).model
        session = sm.add(QuireSession(model=model, path=src))
    elif profile.key == "excel":
        from atboffice.modules.spreadsheet.commands.session import LedgerSession
        from atboffice.modules.spreadsheet.io.adapters import read_workbook, write_workbook

        model = read_workbook(src, ReadOptions(path=src)).model
        session = sm.add(LedgerSession(model=model, path=src))
    else:
        from atboffice.modules.presentation.commands.session import LecternSession
        from atboffice.modules.presentation.io.adapters import read_presentation, writer_for

        model = read_presentation(src).model
        session = sm.add(LecternSession(model=model, path=src))

    sid = session.session_id
    try:
        for op in atb_ops:
            cmd = str(op["cmd"])
            params = {
                k: last_shape if v == "$last" else v for k, v in (op.get("params") or {}).items()
            }
            if cmd == "quire.text.insert" and not params.keys() & {"range", "at_end"}:
                params["at_end"] = True  # where Word's Content.InsertAfter puts it (#841)
            res = bus.execute(sid, cmd, params, origin="script")
            if res.ok and isinstance(res.data, dict) and cmd.endswith(".insert"):
                last_shape = str(res.data.get("shape_id") or res.data.get("id") or "")
            ops_log.append({"cmd": cmd, "ok": bool(res.ok), "error": str(res.error or "")})

        if profile.key == "word":
            write_document(model, dst, WriteOptions(preserve_unknown=True))
        elif profile.key == "excel":
            write_workbook(
                model, dst, WriteOptions(preserve_unknown=True, extras={"source_opc": src})
            )
        else:
            wadapter = writer_for(dst)
            if wadapter is None:
                raise RuntimeError(f"No Presentation writer adapter for {dst.suffix}")
            wadapter.write(model, dst, WriteOptions(extras={"format": dst.suffix.lower()}))
        return {
            "ok": all(o["ok"] for o in ops_log) and dst.is_file(),
            "ops": ops_log,
            "saved_path": str(dst),
            "elapsed_ms": int((time.perf_counter() - t0) * 1000),
        }
    finally:
        sm.close(sid)


def _verify_atb_reopen(profile: AppProfile, path: Path) -> dict[str, Any]:
    """Verify ATBOffice's adapter can cleanly reopen ``path`` (used for Office-saved files)."""
    from atboffice.model.formats import ReadOptions

    if not path.is_file():
        return {"ok": False, "error": "missing_file"}
    try:
        if profile.key == "word":
            from atboffice.modules.writer.io.adapters import read_document

            res = read_document(path, ReadOptions(path=path))
            units = len(
                getattr(getattr(res.model, "main", None), "blocks", None)
                or getattr(res.model, "blocks", [])
                or []
            )
        elif profile.key == "excel":
            from atboffice.modules.spreadsheet.io.adapters import read_workbook

            res = read_workbook(path, ReadOptions(path=path))
            units = len(getattr(res.model, "sheets", []) or [])
        else:
            from atboffice.modules.presentation.io.adapters import read_presentation

            res = read_presentation(path)
            units = len(getattr(res.model, "slides", []) or [])
        return {"ok": True, "unit_count": units, "error": ""}
    except Exception as exc:
        return {"ok": False, "unit_count": 0, "error": f"{type(exc).__name__}: {exc}"[:300]}


#: ``bodyPr/@vert`` -> MsoTextOrientation, as the Office object model numbers them.
_TEXT_ORIENTATIONS = {
    "horz": 1,  # msoTextOrientationHorizontal
    "vert270": 2,  # msoTextOrientationUpward
    "vert": 3,  # msoTextOrientationDownward
    "eaVert": 4,  # msoTextOrientationVerticalFarEast
    "wordArtVert": 5,  # msoTextOrientationVertical
}
_POWERPOINT_OPS = frozenset(
    {"add_textbox", "add_table", "set_transition", "add_animation", "set_notes", "add_comment"}
)


def prepare_office_ops(app: str, ops: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The scenario's ``office_ops`` with what the COM helper needs filled in.

    An operation the PowerPoint helper does not know raises ``ValueError``: skipping it
    would compare ATBOffice's edit with an Office file that was never edited.
    """
    if app != "powerpoint":
        return ops
    prepared = []
    for op in ops:
        if op.get("op") not in _POWERPOINT_OPS:
            raise ValueError(f"Unknown PowerPoint operation: {op.get('op')!r}")
        vert = op.get("vert") or "horz"
        if vert not in _TEXT_ORIENTATIONS:
            raise ValueError(f"Unknown text direction: {vert!r}")
        prepared.append({**op, "orientation": _TEXT_ORIENTATIONS[vert]})
    return prepared


def paired_reopen_failures(summary: dict[str, Any]) -> list[str]:
    """Ids of the scenarios whose ATBOffice file Office did not open cleanly.

    A scenario that never reached Office (a headless run) is not a reopen failure.
    """
    failed = []
    for scenario in summary.get("scenarios") or []:
        reopened = (scenario.get("bidirectional_reopen") or {}).get("atb_in_office")
        if reopened is None:
            continue
        if reopened.get("status") not in ("clean_open", "skipped"):
            failed.append(str(scenario.get("id", "")))
    return failed


#: Runs under ``BASE_PY`` (pywin32): edits in Office, then reopens ATBOffice's file.
_COM_HELPER = r"""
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
src = Path(sys.argv[3])
office_saved = Path(sys.argv[4])
atb_saved = Path(sys.argv[5])
ops = json.loads(Path(sys.argv[6]).read_text(encoding="utf-8"))
out_json = Path(sys.argv[7])
shots_dir = Path(sys.argv[8])
shots_dir.mkdir(parents=True, exist_ok=True)

res = {"office_edit": {"ok": False}, "reopen_atb_in_office": {"status": "skipped"}}

def _show_edited_slide(doc):
    # The picture must show the slide the scenario edits, not always the first one.
    slides = [int(op.get("slide", 1)) for op in ops]
    if app_key == "powerpoint" and slides:
        doc.Windows(1).View.GotoSlide(min(slides[-1], doc.Slides.Count))

def _with_app(fn):
    pythoncom.CoInitialize()
    app = None
    pids = []
    wd = None
    try:
        app, pids = _launch_office_app(app_key)
        wd = ModalDialogWatchdog(pids)
        wd.start()
        try:
            app.AutomationSecurity = 3
        except Exception:
            pass
        if app_key == "word":
            try:
                app.DisplayAlerts = 0
            except Exception:
                pass
        elif app_key == "excel":
            try:
                app.DisplayAlerts = False
                app.AskToUpdateLinks = False
            except Exception:
                pass
        return fn(app, pids, wd)
    finally:
        if wd is not None:
            try:
                wd.stop()
            except Exception:
                pass
        try:
            _quit_office_app(app_key, app, pids)
        except Exception:
            pass
        pythoncom.CoUninitialize()

def _edit_and_save(app, pids, wd):
    doc = None
    try:
        office_saved.parent.mkdir(parents=True, exist_ok=True)
        if office_saved.exists():
            office_saved.unlink()
        if app_key == "word":
            doc = app.Documents.Open(str(src), ConfirmConversions=False, ReadOnly=False, AddToRecentFiles=False)
            for op in ops:
                if op.get("op") == "insert_after":
                    doc.Content.InsertAfter(str(op.get("text", "")))
            doc.SaveAs(str(office_saved))
        elif app_key == "excel":
            doc = app.Workbooks.Open(str(src), UpdateLinks=0, ReadOnly=False, IgnoreReadOnlyRecommended=True, CorruptLoad=0)
            ws = doc.Worksheets(1)
            for op in ops:
                kind = op.get("op")
                if kind == "set_values":
                    vals = op.get("values") or []
                    if op.get("sheet"):
                        ws = doc.Worksheets(str(op["sheet"]))
                    start = ws.Range(str(op.get("range", "Z1")))
                    for r_idx, row in enumerate(vals):
                        for c_idx, val in enumerate(row):
                            ws.Cells(start.Row + r_idx, start.Column + c_idx).Value = val
                elif kind == "set_formulas":
                    fmls = op.get("formulas") or []
                    start = ws.Range(str(op.get("range", "AB1")))
                    for r_idx, row in enumerate(fmls):
                        for c_idx, fml in enumerate(row):
                            ws.Cells(start.Row + r_idx, start.Column + c_idx).Formula = str(fml)
                elif kind == "set_comment":
                    rng = ws.Range(str(op.get("cell", "Z1")))
                    if rng.Comment is not None:
                        rng.Comment.Delete()
                    rng.AddComment(str(op.get("text", "")))
                elif kind == "unprotect_sheet":
                    ws.Unprotect()
                elif kind == "protect_sheet":
                    ws.Protect(DrawingObjects=True, Contents=True, Scenarios=True)
                elif kind == "set_bold":
                    ws.Range(str(op.get("range", "Z1"))).Font.Bold = bool(op.get("bold", True))
            doc.SaveAs(str(office_saved))
        else:
            doc = app.Presentations.Open(str(src), ReadOnly=False, Untitled=False, WithWindow=True)
            for op in ops:
                sl = doc.Slides(int(op.get("slide", 1)))
                kind = op.get("op")
                if kind == "add_textbox":
                    box = [float(op.get(k, d)) for k, d in (("x", 36), ("y", 36), ("w", 160), ("h", 42))]
                    shp = sl.Shapes.AddTextbox(int(op["orientation"]), *box)
                    if op.get("vert"):
                        shp.TextFrame.AutoSize = 0
                        shp.Left, shp.Top, shp.Width, shp.Height = box
                    shp.TextFrame.TextRange.Text = str(op.get("text", ""))
                    if op.get("size"):
                        shp.TextFrame.TextRange.Font.Size = float(op["size"])
                elif kind == "add_table":
                    cells = op.get("data") or []
                    rows = int(op.get("rows") or len(cells) or 2)
                    cols = int(op.get("cols") or max([len(r) for r in cells] or [2]))
                    box = [float(op.get(k, d)) for k, d in (("x", 36), ("y", 120), ("w", 480), ("h", 120))]
                    table = sl.Shapes.AddTable(rows, cols, *box).Table
                    for r_idx, row in enumerate(cells[:rows]):
                        for c_idx, val in enumerate(row[:cols]):
                            table.Cell(r_idx + 1, c_idx + 1).Shape.TextFrame.TextRange.Text = str(val)
                elif kind == "set_transition":
                    tr = sl.SlideShowTransition
                    tr.EntryEffect = int(op["effect"])  # PpEntryEffect
                    tr.Duration = float(op.get("duration", 0.7))
                    if op.get("after") is not None:
                        tr.AdvanceOnTime = -1
                        tr.AdvanceTime = float(op["after"])
                elif kind == "add_animation":
                    # Shape counted from the last one; MsoAnimEffect and MsoAnimTriggerType
                    shp = sl.Shapes(sl.Shapes.Count - int(op.get("from_last", 0)))
                    sl.TimeLine.MainSequence.AddEffect(
                        shp, int(op["effect"]), 0, int(op.get("trigger", 1))
                    )
                elif kind == "set_notes":
                    sl.NotesPage.Shapes.Placeholders(2).TextFrame.TextRange.Text = str(op.get("text", ""))
                elif kind == "add_comment":
                    sl.Comments.Add(40, 40, "ATBAudit", "AA", str(op.get("text", "")))
            doc.SaveAs(str(office_saved))
            _show_edited_slide(doc)
        time.sleep(0.8)
        png_path = ""
        hwnd = _find_main_hwnd(app_key, app, pids)
        if hwnd:
            try:
                img = _capture_hwnd_printwindow(hwnd)
                p = shots_dir / f"{office_saved.stem}_office.png"
                img.save(p, "PNG")
                png_path = str(p)
            except Exception:
                pass
        return {"ok": office_saved.is_file(), "saved_path": str(office_saved), "png": png_path, "dialogs": list(getattr(wd, "dismissed", []) or [])}
    except Exception as exc:
        return {"ok": False, "error": str(exc)[:350], "dialogs": list(getattr(wd, "dismissed", []) or [])}
    finally:
        if doc is not None:
            try:
                doc.Close(SaveChanges=False) if app_key in ("word", "excel") else doc.Close()
            except Exception:
                pass

def _reopen_atb(app, pids, wd):
    doc = None
    try:
        if app_key == "word":
            doc = app.Documents.Open(str(atb_saved), ConfirmConversions=False, ReadOnly=True, AddToRecentFiles=False)
        elif app_key == "excel":
            doc = app.Workbooks.Open(str(atb_saved), UpdateLinks=0, ReadOnly=True, IgnoreReadOnlyRecommended=True, CorruptLoad=0)
        else:
            doc = app.Presentations.Open(str(atb_saved), ReadOnly=True, Untitled=False, WithWindow=True)
            _show_edited_slide(doc)
        time.sleep(1.0)
        dialogs = list(getattr(wd, "dismissed", []) or [])
        repair_hit = any(any(k in str(d).lower() for k in ("修复", "repair", "problem", "损坏", "corrupt")) for d in dialogs)
        png_path = ""
        hwnd = _find_main_hwnd(app_key, app, pids)
        if hwnd:
            try:
                img = _capture_hwnd_printwindow(hwnd)
                p = shots_dir / f"{atb_saved.stem}_atb_in_office.png"
                img.save(p, "PNG")
                png_path = str(p)
            except Exception:
                pass
        return {"status": "repair_dialog_detected" if repair_hit else "clean_open", "dialogs": dialogs, "png": png_path}
    except Exception as exc:
        return {"status": "com_error", "error": str(exc)[:350], "dialogs": list(getattr(wd, "dismissed", []) or [])}
    finally:
        if doc is not None:
            try:
                doc.Close(SaveChanges=False) if app_key in ("word", "excel") else doc.Close()
            except Exception:
                pass

res["office_edit"] = _with_app(_edit_and_save)
res["reopen_atb_in_office"] = _with_app(_reopen_atb)
out_json.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
"""


def _run_office_paired_com(
    profile: AppProfile,
    src: Path,
    office_saved: Path,
    atb_saved: Path,
    office_ops: list[dict[str, Any]],
    shots_dir: Path,
) -> dict[str, Any]:
    """Run Origin Office COM edit+save AND reopen ``atb_saved`` with ``BASE_PY``."""
    ops_file = shots_dir / f"{office_saved.stem}_ops.json"
    out_json = shots_dir / f"{office_saved.stem}_com_result.json"
    shots_dir.mkdir(parents=True, exist_ok=True)
    ops_file.write_text(json.dumps(office_ops, ensure_ascii=False, indent=2), encoding="utf-8")
    subprocess.run(
        [
            str(BASE_PY),
            "-c",
            _COM_HELPER,
            str(REPO_ROOT / "scripts" / "office_diff"),
            profile.key,
            str(src),
            str(office_saved),
            str(atb_saved),
            str(ops_file),
            str(out_json),
            str(shots_dir),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=240,
    )
    if out_json.is_file():
        return json.loads(out_json.read_text(encoding="utf-8"))
    return {
        "office_edit": {"ok": False, "error": "com_helper_no_output"},
        "reopen_atb_in_office": {"status": "com_helper_no_output"},
    }


def run_paired_scenarios(
    app: str,
    scenarios: list[dict[str, Any]],
    *,
    work_root: Path,
    office_exe: Path,
    craft_cli: Path = DEFAULT_CRAFT_CLI,
    project_cany: Path | None = None,
    skip_ms_live: bool = False,
) -> dict[str, Any]:
    """Execute ``scenarios`` across Pillars 1, 2, and 3 and persist ``paired_actions_summary.json``."""
    profile = get_app_profile(app)
    out_dir = work_root / "paired_actions"
    saves_dir = out_dir / "saves"
    shots_dir = out_dir / "shots"
    gui_dir = out_dir / "gui"
    for d in (out_dir, saves_dir, shots_dir, gui_dir):
        d.mkdir(parents=True, exist_ok=True)

    results: list[dict[str, Any]] = []
    evidence_ids: list[str] = []

    for sc in scenarios:
        sid = str(sc["id"])
        fixture = Path(sc["fixture"])
        if not fixture.is_absolute():
            fixture = REPO_ROOT / fixture
        rec: dict[str, Any] = {
            "id": sid,
            "tier": sc["tier"],
            "topic": sc["topic"],
            "title": sc["title"],
            "fixture": str(fixture),
            "fixture_cdn_url": to_docs_cdn_url(fixture),
            "status": "FAIL",
            "gui_checks": [],
            "atb_edit": {},
            "xml_semantics": {},
            "archive_compare": {},
            "bidirectional_reopen": {},
            "pixel_compare": {},
            "evidence_ids": [],
        }
        if not fixture.is_file():
            rec["error"] = f"missing_fixture:{fixture}"
            results.append(rec)
            continue

        try:
            office_ops = prepare_office_ops(profile.key, list(sc["office_ops"]))
        except ValueError as exc:
            rec["error"] = f"bad_office_ops:{exc}"
            results.append(rec)
            continue

        fixture = readable_copy(fixture, saves_dir / f"{sid}_source{fixture.suffix}")
        atb_saved = saves_dir / f"{sid}_atb{fixture.suffix}"
        office_saved = saves_dir / f"{sid}_office{fixture.suffix}"
        verify = dict(sc.get("verify") or {})

        # Pillar 2a: ATBOffice edits & save.
        try:
            atb_res = _apply_atb_ops_and_save(profile, fixture, atb_saved, list(sc["atb_ops"]))
            rec["atb_edit"] = atb_res
        except Exception as exc:
            rec["atb_edit"] = {"ok": False, "error": f"{type(exc).__name__}: {exc}"[:300]}
            results.append(rec)
            continue

        # Pillar 2b: XML structural semantics on ATB save.
        rec["xml_semantics"] = inspect_ooxml_semantics(
            profile.key, atb_saved, verify.get("xml_checks") or ()
        )
        if verify.get("row_heights"):
            rec["row_height_changes"] = row_height_changes(fixture, atb_saved)
            if rec["row_height_changes"]:
                rec["xml_semantics"]["ok"] = False
                rec["xml_semantics"].setdefault("issues", []).append("row_heights_changed")
        if verify.get("data_validations"):
            rec["validation_changes"] = validation_changes(fixture, atb_saved)
            if rec["validation_changes"]:
                rec["xml_semantics"]["ok"] = False
                rec["xml_semantics"].setdefault("issues", []).append("data_validations_changed")
        if verify.get("forbid_added_prefixes"):
            rec["forbidden_added"] = added_parts(
                fixture, atb_saved, verify["forbid_added_prefixes"]
            )
            if rec["forbidden_added"]:
                rec["xml_semantics"]["ok"] = False
                rec["xml_semantics"].setdefault("issues", []).append("untouched_parts_duplicated")
        if verify.get("require_xml_elements"):
            rec["missing_elements"] = missing_xml_elements(
                atb_saved, verify["require_xml_elements"]
            )
            if rec["missing_elements"]:
                rec["xml_semantics"]["ok"] = False
                rec["xml_semantics"].setdefault("issues", []).append("required_elements_missing")
        if profile.key == "powerpoint":
            rec["duplicated_media"] = duplicated_media(fixture, atb_saved)
            if rec["duplicated_media"]:
                rec["xml_semantics"]["ok"] = False
                rec["xml_semantics"].setdefault("issues", []).append("untouched_media_duplicated")
        if profile.key == "excel" and not verify.get("resizes_columns"):
            rec["col_width_changes"] = col_width_changes(fixture, atb_saved)
            if rec["col_width_changes"]:
                rec["xml_semantics"]["ok"] = False
                rec["xml_semantics"].setdefault("issues", []).append("col_widths_changed")
        if profile.key == "excel":
            rec["comment_changes"] = comment_changes(
                fixture, atb_saved, edited_comments(sc["atb_ops"])
            )
            if rec["comment_changes"]:
                rec["xml_semantics"]["ok"] = False
                rec["xml_semantics"].setdefault("issues", []).append("comments_changed")
            rec["workbook_markup_changes"] = workbook_markup_changes(
                fixture, atb_saved, sc["atb_ops"]
            )
            if rec["workbook_markup_changes"]:
                rec["xml_semantics"]["ok"] = False
                rec["xml_semantics"].setdefault("issues", []).append("workbook_markup_changed")
        if profile.key == "word" and rec["xml_semantics"]["ok"]:
            rec["comment_mark_drops"] = comment_mark_drops(fixture, atb_saved)
            if rec["comment_mark_drops"]:
                rec["xml_semantics"]["ok"] = False
                rec["xml_semantics"].setdefault("issues", []).append("comment_marks_dropped")
            rec["layout_markup_drops"] = layout_markup_drops(fixture, atb_saved)
            if rec["layout_markup_drops"]:
                rec["xml_semantics"]["ok"] = False
                rec["xml_semantics"].setdefault("issues", []).append("layout_markup_dropped")
            rec["untouched_markup_changes"] = untouched_markup_changes(fixture, atb_saved)
            if rec["untouched_markup_changes"]:
                rec["xml_semantics"]["ok"] = False
                rec["xml_semantics"].setdefault("issues", []).append("untouched_markup_changed")

        com_res: dict[str, Any] | None = None
        if not skip_ms_live and office_exe.is_file() and BASE_PY.is_file():
            # Pillar 1: Live GUI walkthrough on ATBOffice.
            orig_style = _set_ui_style("ribbon")
            atb_env = dict(os.environ)
            atb_env["PYTHONPATH"] = str(SRC_ROOT)
            try:
                for g_idx, gchk in enumerate(sc.get("gui_checks") or []):
                    mode = str(gchk.get("mode", "ribbon"))
                    _set_ui_style(mode)
                    wt = _run_live_walkthrough(
                        [str(ATB_PY), "-m", "atboffice", profile.atb_cli_arg, str(fixture)],
                        list(gchk.get("steps") or []),
                        gui_dir,
                        f"{sid}_{mode}_{g_idx}",
                        craft_cli=craft_cli,
                        wait_secs=12,
                        env=atb_env,
                    )
                    rec["gui_checks"].append({"mode": mode, **wt})
            finally:
                _set_ui_style(orig_style)

            # Pillar 2c: Origin Office COM edit/save + reopen ATB save.
            com_res = _run_office_paired_com(
                profile,
                fixture,
                office_saved,
                atb_saved,
                office_ops,
                shots_dir,
            )
            rec["office_edit"] = com_res.get("office_edit", {})
            atb_in_office = com_res.get("reopen_atb_in_office", {})
            office_in_atb = (
                _verify_atb_reopen(profile, office_saved)
                if office_saved.is_file()
                else {"ok": False, "error": "office_saved_missing"}
            )
            rec["bidirectional_reopen"] = {
                "atb_in_office": atb_in_office,
                "office_in_atb": office_in_atb,
            }

            # Pillar 3: craft-anything-cli web-pixels-compare on paired screenshots.
            if verify.get("pixel_compare"):
                p_office = Path(rec["office_edit"].get("png") or "")
                p_atb_in_office = Path(atb_in_office.get("png") or "")
                if p_office.is_file() and p_atb_in_office.is_file():
                    px = compare_pixels_craft(
                        p_office,
                        p_atb_in_office,
                        craft_cli=craft_cli,
                        project_cany=project_cany,
                    )
                    rec["pixel_compare"] = px
                    if px.get("evidence_id"):
                        rec["evidence_ids"].append(px["evidence_id"])
                        evidence_ids.append(px["evidence_id"])

        # Pillar 2d: core-archives-compare (clean_room=False).
        if verify.get("compare_saved_archives", True):
            arc = compare_paired_saves(
                profile.key,
                fixture,
                atb_saved,
                office_saved=office_saved if office_saved.is_file() else None,
                craft_cli=craft_cli,
                project_cany=project_cany,
            )
            rec["archive_compare"] = arc
            for key in ("orig_vs_atb", "office_vs_atb"):
                ev_id = (arc.get(key) or {}).get("evidence_id")
                if ev_id:
                    rec["evidence_ids"].append(ev_id)
                    evidence_ids.append(ev_id)

        atb_ok = bool(rec["atb_edit"].get("ok"))
        xml_ok = bool(rec["xml_semantics"].get("ok"))
        orig_arc = (
            (rec["archive_compare"].get("orig_vs_atb") or {}) if rec["archive_compare"] else {}
        )
        no_crit_drop = len(orig_arc.get("critical_removed") or []) == 0

        if skip_ms_live:
            rec["status"] = "PASS_HEADLESS" if (atb_ok and xml_ok and no_crit_drop) else "FAIL"
        else:
            reopen_ok = rec["bidirectional_reopen"].get("atb_in_office", {}).get(
                "status"
            ) == "clean_open" and bool(
                rec["bidirectional_reopen"].get("office_in_atb", {}).get("ok")
            )
            gui_ok = all(g.get("ok") for g in rec["gui_checks"])
            rec["status"] = (
                "PASS" if (atb_ok and xml_ok and no_crit_drop and reopen_ok and gui_ok) else "FAIL"
            )
        results.append(rec)

    passed = sum(1 for r in results if r["status"] in ("PASS", "PASS_HEADLESS"))
    summary = {
        "app": profile.key,
        "skip_ms_live": skip_ms_live,
        "total": len(results),
        "passed": passed,
        "failed": len(results) - passed,
        "evidence_ids": evidence_ids,
        "scenarios": results,
    }
    summary_path = out_dir / "paired_actions_summary.json"
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return summary
