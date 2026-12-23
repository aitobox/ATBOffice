# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Office diff harness: fresh captures, usable baselines and Round 3 scenarios (#828, #829)."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtGui import QColor, QImage

from scripts.office_diff import office_craft_diff as craft
from scripts.office_diff.comparator import is_empty_office_window
from scripts.office_diff.freshness import write_stamp
from scripts.office_diff.paired_actions import (
    SCENARIOS_DIR,
    _apply_atb_ops_and_save,
    inspect_ooxml_semantics,
    load_scenarios,
)
from scripts.office_diff.show_files import editable_copy


def _window(path: Path, *, empty: bool) -> Path:
    """A picture like PowerPoint's main window: a busy Ribbon over a document or a void."""
    img = QImage(400, 250, QImage.Format.Format_RGB32)
    img.fill(QColor(233, 237, 241))
    for y in range(90):
        for x in range(400):
            img.setPixel(x, y, QColor((x * 7) % 256, (y * 5) % 256, (x + y) % 256).rgb())
    if not empty:
        for y in range(110, 230):
            for x in range(60, 340):
                img.setPixel(x, y, QColor("white").rgb())
    path.parent.mkdir(parents=True, exist_ok=True)
    assert img.save(str(path))
    return path


def test_empty_office_window_is_told_from_a_document(tmp_path) -> None:
    assert is_empty_office_window(QImage(str(_window(tmp_path / "a.png", empty=True))))
    assert not is_empty_office_window(QImage(str(_window(tmp_path / "b.png", empty=False))))
    blank = QImage(400, 250, QImage.Format.Format_RGB32)
    blank.fill(QColor("white"))
    assert not is_empty_office_window(blank)


def test_empty_baseline_is_replaced_or_reported(tmp_path) -> None:
    old, new, cache = tmp_path / "old", tmp_path / "new", tmp_path / "cache"
    for name in ("show.ppsx", "gone.ppsx"):
        _window(cache / f"{name}.png", empty=True)
        _window(old / f"{name}.png", empty=True)
    good = _window(new / "show.ppsx.png", empty=False)
    kept = _window(cache / "deck.pptx.png", empty=False).read_bytes()
    manifest = [{"file": n} for n in ("show.ppsx", "gone.ppsx", "deck.pptx", "never.pptx")]
    rejected = craft.seed_ms_baselines(manifest, cache, [old, new])
    assert [e["file"] for e in rejected] == ["gone.ppsx"]
    assert (cache / "show.ppsx.png").read_bytes() == good.read_bytes()
    assert not (cache / "gone.ppsx.png").exists()
    assert (cache / "deck.pptx.png").read_bytes() == kept
    assert (old / "gone.ppsx.png").is_file(), "the captures themselves are not touched"


def test_refresh_drops_only_the_pictures_of_the_run(tmp_path) -> None:
    atb, diff = tmp_path / "atb", tmp_path / "diff"
    for name in ("a.pptx", "b.pptx"):
        _window(atb / f"{name}.png", empty=False)
        _window(diff / f"{name}_diff.png", empty=False)
    craft.drop_stale_captures([{"file": "a.pptx"}, {"file": "new.pptx"}], atb, diff)
    assert [p.name for p in atb.iterdir()] == ["b.pptx.png"]
    assert [p.name for p in diff.iterdir()] == ["b.pptx_diff.png"]


@pytest.mark.parametrize("refresh", [False, True])
def test_tier2_reuses_or_refreshes_cached_pictures(tmp_path, monkeypatch, refresh) -> None:
    from scripts.office_diff import capture

    deck = tmp_path / "deck.pptx"
    deck.write_bytes(b"")
    cached = _window(tmp_path / "work/tier2/canvas/atboffice/powerpoint/deck.pptx.png", empty=False)
    before = cached.read_bytes()
    entry = {"file": "deck.pptx", "path": str(deck), "ext": ".pptx"}
    entry |= {"category": "core", "prior_issue": ""}
    monkeypatch.setattr(craft, "select_tier2_targets", lambda *a, **k: [entry])
    monkeypatch.setattr(craft, "BASE_PY", tmp_path / "none")
    monkeypatch.setattr(craft, "code_fingerprint", lambda _repo: "same-code")
    write_stamp(cached.parent / craft.STAMP_NAME.format("powerpoint"), "same-code")
    calls = []

    def render(target, out_dir, **_kw):
        assert not cached.exists(), "a failed render must not leave the old picture"
        calls.append(target.file)
        _window(out_dir / "powerpoint" / f"{target.file}.png", empty=True)
        return SimpleNamespace(status="captured", error="")

    monkeypatch.setattr(capture, "run_isolated_capture", render)
    argv = ["--app", "powerpoint", "--work-root", str(tmp_path / "work")]
    argv += ["--docs-dir", str(tmp_path / "docs"), "tier2-visual-edit"]
    argv += ["--skip-ms-live", "--edit-count", "0", *(["--refresh-atb"] if refresh else [])]
    args = craft.build_parser().parse_args(argv)
    assert craft.cmd_tier2_visual_edit(args) == 0
    assert calls == (["deck.pptx"] if refresh else [])
    assert (cached.read_bytes() != before) is refresh


@pytest.mark.parametrize("fails", [False, True])
def test_walkthrough_rewrites_the_ui_tree(tmp_path, monkeypatch, fails) -> None:
    before = tmp_path / "lectern_ribbon_ui_before.json"
    before.write_text('"stale"', encoding="utf-8")

    def cli(args, **_kw):
        if args[0] == "runtime-ui-read" and fails:
            raise RuntimeError("no window")
        return {"summary": args[0]}

    monkeypatch.setattr(craft, "run_craft_json", cli)
    monkeypatch.setattr(craft.subprocess, "Popen", lambda *a, **k: SimpleNamespace(pid=1))
    monkeypatch.setattr(craft, "_kill_pids", lambda pids: None)
    res = craft._run_live_walkthrough(
        ["app"], [], tmp_path, "lectern_ribbon", craft_cli=Path("cli"), wait_secs=0
    )
    assert res["ok"]
    if fails:
        assert not before.exists()
    else:
        assert json.loads(before.read_text(encoding="utf-8")) == {"summary": "runtime-ui-read"}


def test_slide_shows_open_through_an_editable_copy(tmp_path) -> None:
    show = tmp_path / "a" / "test.ppsx"
    show.parent.mkdir()
    show.write_bytes(b"deck")
    copy = editable_copy(show, tmp_path)
    assert copy == tmp_path / "test.pptx" and copy.read_bytes() == b"deck"
    deck = tmp_path / "deck.pptx"
    assert editable_copy(deck, tmp_path) == deck


def test_scenario_files_of_later_rounds_join_the_library(tmp_path) -> None:
    item = {k: "" for k in ("topic", "title", "fixture")}
    item |= {"tier": "core", "office_ops": [], "atb_ops": [], "verify": {}}
    main = tmp_path / "powerpoint.json"
    main.write_text(json.dumps([{**item, "id": "one"}]), encoding="utf-8")
    later = tmp_path / "powerpoint_round3.json"
    later.write_text(json.dumps([{**item, "id": "two"}]), encoding="utf-8")
    assert [s["id"] for s in load_scenarios("powerpoint", tmp_path)] == ["one", "two"]
    later.write_text(json.dumps([{**item, "id": "one"}]), encoding="utf-8")
    with pytest.raises(ValueError, match="Duplicate"):
        load_scenarios("powerpoint", tmp_path)
    with pytest.raises(FileNotFoundError):
        load_scenarios("word", tmp_path)


ROUND3 = json.loads((SCENARIOS_DIR / "powerpoint_round3.json").read_text(encoding="utf-8"))


def test_round3_covers_both_topics() -> None:
    for topic in ("ea_vert_text", "animations_transitions"):
        assert load_scenarios("powerpoint", tier=f"focus:{topic}")


@pytest.mark.parametrize("scenario", ROUND3, ids=[s["id"] for s in ROUND3])
def test_round3_scenario_runs_and_saves(scenario, tmp_path) -> None:
    dst = tmp_path / "out.pptx"
    profile = craft.get_app_profile("powerpoint")
    res = _apply_atb_ops_and_save(
        profile, craft.REPO_ROOT / scenario["fixture"], dst, scenario["atb_ops"]
    )
    assert res["ok"], res
    assert inspect_ooxml_semantics("powerpoint", dst, scenario["verify"]["xml_checks"])["ok"]
    with zipfile.ZipFile(dst) as zf:
        slides = "".join(
            zf.read(n).decode() for n in zf.namelist() if n.startswith("ppt/slides/slide")
        )
    marks = {
        "ea_vert_text": ['vert="eaVert"'],
        "animations_transitions": ["<p:timing"] if "animations" in scenario["id"] else ["<p:fade"],
    }
    assert all(m in slides for m in marks[scenario["topic"]])
