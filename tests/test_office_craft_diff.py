# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Office diff harness: no stale results, broken sources, content-control scenarios (#841)."""

from __future__ import annotations

import json
import re
import subprocess
import sys
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from lxml import etree as LET

from scripts.office_diff import freshness, paired_actions, round_ledger
from scripts.office_diff import office_craft_diff as craft
from scripts.office_diff.paired_actions import (
    _COM_HELPER,
    SCENARIOS_DIR,
    _apply_atb_ops_and_save,
    added_parts,
    comment_mark_drops,
    duplicated_media,
    inspect_ooxml_semantics,
    layout_markup_drops,
    load_scenarios,
    missing_xml_elements,
    paired_reopen_failures,
    prepare_office_ops,
    run_paired_scenarios,
    untouched_markup_changes,
)

DOCX = craft.REPO_ROOT / "tests" / "docs" / "word" / "docx"


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
        check=True,
        capture_output=True,
    )


def test_the_fingerprint_follows_commits_and_edits(tmp_path) -> None:
    (tmp_path / "src").mkdir()
    code = tmp_path / "src" / "a.py"
    code.write_text("a = 1\n", encoding="utf-8")
    assert freshness.code_fingerprint(tmp_path) == ""  # not a repository
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-qm", "one")
    seen = [freshness.code_fingerprint(tmp_path)]
    assert freshness.code_fingerprint(tmp_path) == seen[0]
    code.write_text("a = 2\n", encoding="utf-8")
    seen.append(freshness.code_fingerprint(tmp_path))
    (tmp_path / "src" / "b.py").write_text("b = 1\n", encoding="utf-8")
    seen.append(freshness.code_fingerprint(tmp_path))
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-qm", "two")
    seen.append(freshness.code_fingerprint(tmp_path))
    (tmp_path / "notes.txt").write_text("not code", encoding="utf-8")
    assert freshness.code_fingerprint(tmp_path) == seen[-1]
    assert len(set(seen)) == 4


def test_a_stamp_without_a_known_version_is_never_fresh(tmp_path) -> None:
    stamp = tmp_path / "stamp"
    assert not freshness.is_fresh(stamp, "x")
    freshness.write_stamp(stamp, "")
    assert not freshness.is_fresh(stamp, "")
    freshness.write_stamp(stamp, "x")
    assert freshness.is_fresh(stamp, "x") and not freshness.is_fresh(stamp, "y")


def _tier2(tmp_path, monkeypatch, *flags: str) -> list[str]:
    """Run ``tier2-visual-edit`` on one document; the files it rendered."""
    from scripts.office_diff import capture

    doc = tmp_path / "a.docx"
    doc.write_bytes(b"")
    entry = {"file": "a.docx", "path": str(doc), "ext": ".docx", "category": "", "prior_issue": ""}
    monkeypatch.setattr(craft, "select_tier2_targets", lambda *a, **k: [entry])
    monkeypatch.setattr(craft, "BASE_PY", tmp_path / "none")
    rendered: list[str] = []

    def render(target, out_dir, **_kw):
        rendered.append(target.file)
        out = out_dir / "word" / f"{target.file}.png"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"picture")
        return SimpleNamespace(status="captured", error="")

    monkeypatch.setattr(capture, "run_isolated_capture", render)
    argv = ["--app", "word", "--work-root", str(tmp_path / "work")]
    argv += ["--docs-dir", str(tmp_path / "docs"), "tier2-visual-edit"]
    argv += ["--skip-ms-live", "--edit-count", "0", *flags]
    args = craft.build_parser().parse_args(argv)
    assert craft.cmd_tier2_visual_edit(args) == 0
    return rendered


def test_tier2_renders_again_after_a_code_change(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(craft, "code_fingerprint", lambda _repo: "one")
    other = tmp_path / "work/tier2/canvas/atboffice/word/old.docx.png"
    other.parent.mkdir(parents=True)
    other.write_bytes(b"from last week")  # no stamp says which code made it
    assert _tier2(tmp_path, monkeypatch) == ["a.docx"]
    assert not other.exists()
    assert _tier2(tmp_path, monkeypatch) == []
    assert _tier2(tmp_path, monkeypatch, "--force-recapture") == ["a.docx"]
    monkeypatch.setattr(craft, "code_fingerprint", lambda _repo: "two")
    assert _tier2(tmp_path, monkeypatch) == ["a.docx"]
    assert _tier2(tmp_path, monkeypatch) == []


def test_tier2_makes_an_old_action_suite_file_again(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(craft, "code_fingerprint", lambda _repo: "one")
    suite = tmp_path / "work" / "action_suite" / "action_suite.docx"
    suite.parent.mkdir(parents=True)
    suite.write_bytes(b"old")
    runs: list[str] = []

    def rerun(profile, work_root):
        runs.append(profile.key)
        suite.write_bytes(b"new")
        freshness.write_stamp(suite.parent / craft.STAMP_NAME.format("word"), "one")
        return {}

    monkeypatch.setattr(craft, "run_edit_suite", rerun)
    _tier2(tmp_path, monkeypatch)
    _tier2(tmp_path, monkeypatch)
    assert runs == ["word"] and suite.read_bytes() == b"new"


@pytest.mark.parametrize("code", [0, 1])
def test_a_suite_that_fails_leaves_no_earlier_file(tmp_path, monkeypatch, code) -> None:
    out = tmp_path / "action_suite"
    out.mkdir()
    (out / "action_suite.docx").write_bytes(b"old")
    monkeypatch.setattr(craft, "ATB_PY", Path(__file__))
    monkeypatch.setattr(craft, "code_fingerprint", lambda _repo: "one")
    done = SimpleNamespace(returncode=code, stdout="", stderr="")
    monkeypatch.setattr(craft.subprocess, "run", lambda *a, **k: done)
    res = craft.run_edit_suite(craft.get_app_profile("word"), tmp_path)
    assert res["edit_actions_rc"] == code
    assert not (out / "action_suite.docx").exists()
    assert freshness.is_fresh(out / craft.STAMP_NAME.format("word"), "one") is (code == 0)


def _damaged_package(path: Path) -> Path:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_STORED) as zf:
        zf.writestr("word/document.xml", "<document/>")
        zf.writestr("word/activeX/activeX1.xml", "<ocx>one</ocx>")
    data = path.read_bytes()
    path.write_bytes(data.replace(b"<ocx>one", b"<ocx>two", 1))  # its CRC no longer fits
    return path


def test_parts_damaged_in_the_source_are_not_lost_by_us(tmp_path, monkeypatch) -> None:
    src = _damaged_package(tmp_path / "bad.docx")
    assert freshness.unreadable_parts(src) == {"word/activeX/activeX1.xml"}
    assert freshness.unreadable_parts(DOCX / "poi__60316.docx") == set()
    assert freshness.unreadable_parts(tmp_path / "missing.docx") == set()


def test_the_sweep_lists_broken_sources_apart(tmp_path, monkeypatch) -> None:
    base = {"ext": ".docx", "status": "ok", "roundtrip_ok": True, "archive_compare_ok": True}
    rows = [
        {**base, "file": "broken.docx", "source_corrupt_parts": "word/activeX/activeX1.xml"},
        {**base, "file": "lost.docx", "critical_removed_count": 1, "critical_removed": "word/x"},
    ]
    monkeypatch.setattr(craft, "_run_corpus_batch_on_worker", lambda *a, **k: rows)
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    (corpus / "a.docx").write_bytes(b"")
    argv = ["--app", "word", "--work-root", str(tmp_path / "work"), "--corpus-dir", str(corpus)]
    argv += ["--docs-dir", str(tmp_path / "docs"), "corpus-sweep", "--workers", "1"]
    args = craft.build_parser().parse_args(argv)
    assert craft.cmd_corpus_sweep(args) == 0
    summary = json.loads(
        (tmp_path / "work" / "corpus_sweep_summary.json").read_text(encoding="utf-8")
    )
    assert summary["critical_drop_files"] == 1
    assert summary["source_corrupt_files"] == ["broken.docx"]


WORD_R3 = json.loads((SCENARIOS_DIR / "word_round3.json").read_text(encoding="utf-8"))


def test_round3_word_scenarios_type_at_the_end() -> None:
    assert load_scenarios("word", tier="focus:sdt_controls") == WORD_R3
    for scenario in WORD_R3:
        inserts = [op for op in scenario["atb_ops"] if op["cmd"] == "quire.text.insert"]
        assert inserts and all(op["params"]["at_end"] is True for op in inserts)


@pytest.mark.parametrize("scenario", WORD_R3, ids=[s["id"] for s in WORD_R3])
def test_round3_word_scenario_keeps_the_controls(scenario, tmp_path) -> None:
    src, dst = craft.REPO_ROOT / scenario["fixture"], tmp_path / "out.docx"
    res = _apply_atb_ops_and_save(craft.get_app_profile("word"), src, dst, scenario["atb_ops"])
    assert res["ok"], res
    assert inspect_ooxml_semantics("word", dst, scenario["verify"]["xml_checks"])["ok"]
    with zipfile.ZipFile(src) as before, zipfile.ZipFile(dst) as after:
        old, new = (z.read("word/document.xml") for z in (before, after))
        critical = {n for n in before.namelist() if craft.is_critical_part("word", n)}
        assert critical <= set(after.namelist())
    assert new.count(b"<w:sdt>") == old.count(b"<w:sdt>") > 0
    text = scenario["atb_ops"][0]["params"]["text"].strip().encode()
    assert new.rindex(text) > new.rindex(b"</w:sdt>")


PPT_R4 = json.loads((SCENARIOS_DIR / "powerpoint_round4.json").read_text(encoding="utf-8"))


def test_round4_powerpoint_covers_strict_and_the_four_topics() -> None:
    assert [s["tier"] for s in PPT_R4] == [
        "core",
        "focus:wordart_warp",
        "focus:tab_alignment",
        "focus:smartart",
        "focus:charts",
    ]
    for scenario in PPT_R4:
        assert scenario in load_scenarios("powerpoint", tier=scenario["tier"])
        assert (craft.REPO_ROOT / scenario["fixture"]).is_file()
    everything = {s["id"] for s in load_scenarios("powerpoint", tier="all")}
    assert {s["id"] for s in PPT_R4} <= everything


@pytest.mark.parametrize("scenario", PPT_R4, ids=[s["id"] for s in PPT_R4])
def test_round4_powerpoint_scenario_keeps_every_critical_part(scenario, tmp_path) -> None:
    src, dst = craft.REPO_ROOT / scenario["fixture"], tmp_path / "out.pptx"
    profile = craft.get_app_profile("powerpoint")
    res = _apply_atb_ops_and_save(profile, src, dst, scenario["atb_ops"])
    assert res["ok"], res
    assert inspect_ooxml_semantics("powerpoint", dst, scenario["verify"]["xml_checks"])["ok"]

    def slide_marks(zf: zipfile.ZipFile) -> list[int]:
        slide = zf.read("ppt/slides/slide1.xml")
        return [slide.count(m) for m in (b"<a:prstTxWarp ", b"<a:gd ", b"<a:tab ", b":relIds ")]

    with zipfile.ZipFile(src) as before, zipfile.ZipFile(dst) as after:
        critical = {n for n in before.namelist() if craft.is_critical_part("powerpoint", n)}
        assert critical <= set(after.namelist())
        assert slide_marks(after) == slide_marks(before)
        assert scenario["atb_ops"][0]["params"]["text"].encode() in after.read(
            "ppt/slides/slide1.xml"
        )
        for part in (
            n for n in before.namelist() if n.startswith(("ppt/diagrams/", "ppt/charts/"))
        ):
            assert before.read(part) == after.read(part)
    assert added_parts(src, dst, scenario["verify"].get("forbid_added_prefixes") or ["-"]) == []


PPT_R5 = json.loads((SCENARIOS_DIR / "powerpoint_round5.json").read_text(encoding="utf-8"))


def test_round5_powerpoint_covers_the_three_topics() -> None:
    assert [s["topic"] for s in PPT_R5] == ["text_gradfill", "activex", "scene3d"]
    for scenario in PPT_R5:
        assert scenario in load_scenarios("powerpoint", tier=f"focus:{scenario['topic']}")
        assert scenario["verify"]["forbid_added_prefixes"]


@pytest.mark.parametrize("scenario", PPT_R5, ids=[s["id"] for s in PPT_R5])
def test_round5_powerpoint_scenario_passes_headless(scenario, tmp_path) -> None:
    src = craft.REPO_ROOT / scenario["fixture"]
    if not src.is_file():
        pytest.skip("the full corpus is not in the repository")
    summary = run_paired_scenarios(
        "powerpoint",
        [{**scenario, "verify": {**scenario["verify"], "compare_saved_archives": False}}],
        work_root=tmp_path,
        office_exe=tmp_path / "none.exe",
        skip_ms_live=True,
    )
    assert summary["passed"] == 1, summary
    saved = next(tmp_path.rglob("*_atb.pptx"))
    with zipfile.ZipFile(src) as before, zipfile.ZipFile(saved) as after:
        critical = {n for n in before.namelist() if craft.is_critical_part("powerpoint", n)}
        assert critical <= set(after.namelist())
        slides = [z.read("ppt/slides/slide1.xml") for z in (before, after)]
    for mark in (b"<a:gradFill", b"<a:scene3d>", b"<p:blipFill>"):
        assert (mark in slides[0]) == (mark in slides[1]), mark


@pytest.mark.parametrize("scenario", PPT_R4[3:], ids=[s["id"] for s in PPT_R4[3:]])
def test_a_duplicated_chart_or_diagram_fails_the_scenario(scenario, tmp_path, monkeypatch) -> None:
    prefix = scenario["verify"]["forbid_added_prefixes"][0]

    def save_with_a_copy(_profile, src, dst, _ops) -> dict:
        with zipfile.ZipFile(src) as before, zipfile.ZipFile(dst, "w") as after:
            for name in before.namelist():
                after.writestr(name, before.read(name))
            after.writestr(f"{prefix}copy2.xml", "<copy/>")
        return {"ok": True}

    monkeypatch.setattr(paired_actions, "_apply_atb_ops_and_save", save_with_a_copy)
    summary = run_paired_scenarios(
        "powerpoint",
        [{**scenario, "verify": {**scenario["verify"], "compare_saved_archives": False}}],
        work_root=tmp_path,
        office_exe=tmp_path / "none.exe",
        skip_ms_live=True,
    )
    assert summary["failed"] == 1
    record = summary["scenarios"][0]
    assert record["forbidden_added"] == [f"{prefix}copy2.xml"]
    assert "untouched_parts_duplicated" in record["xml_semantics"]["issues"]


PPT_R6 = json.loads((SCENARIOS_DIR / "powerpoint_round6.json").read_text(encoding="utf-8"))
ACTIVEX = next(s for s in PPT_R5 if s["topic"] == "activex")


def _run_headless(scenario: dict, tmp_path: Path) -> tuple[dict, Path]:
    summary = run_paired_scenarios(
        "powerpoint",
        [{**scenario, "verify": {**scenario["verify"], "compare_saved_archives": False}}],
        work_root=tmp_path,
        office_exe=tmp_path / "none.exe",
        skip_ms_live=True,
    )
    return summary["scenarios"][0], next(tmp_path.rglob("*_atb.ppt?"))


def test_round6_powerpoint_covers_macros_and_flipped_gradients() -> None:
    assert [s["topic"] for s in PPT_R6] == ["macros_vba", "gradfill_flip"]
    for scenario in [*PPT_R6, ACTIVEX]:
        assert scenario in load_scenarios("powerpoint", tier=f"focus:{scenario['topic']}")
        assert "ppt/media/" in scenario["verify"]["forbid_added_prefixes"]


@pytest.mark.parametrize("scenario", [*PPT_R6, ACTIVEX], ids=lambda s: s["id"])
def test_round6_powerpoint_scenario_passes_headless(scenario, tmp_path) -> None:
    record, saved = _run_headless(scenario, tmp_path)
    assert record["status"] == "PASS_HEADLESS", record
    with zipfile.ZipFile(record["fixture"]) as before, zipfile.ZipFile(saved) as after:
        assert set(before.namelist()) == set(after.namelist())
        slides = [z.read("ppt/slides/slide1.xml") for z in (before, after)]
        if "ppt/vbaProject.bin" in before.namelist():
            assert before.read("ppt/vbaProject.bin") == after.read("ppt/vbaProject.bin")
            assert b"macroEnabled" in after.read("[Content_Types].xml")
    for mark in (b"<p:control ", b"<a:gradFill", b'rotWithShape="0"', b' flipH="1"'):
        assert slides[0].count(mark) == slides[1].count(mark), mark


PPT_R7 = json.loads((SCENARIOS_DIR / "powerpoint_round7.json").read_text(encoding="utf-8"))


def test_round7_powerpoint_covers_objects_effects_and_connectors() -> None:
    assert [s["topic"] for s in PPT_R7] == ["ole_objects", "effects_reflection", "connectors"]
    for scenario in PPT_R7:
        assert scenario in load_scenarios("powerpoint", tier=f"focus:{scenario['topic']}")
        assert (craft.REPO_ROOT / scenario["fixture"]).is_file()
        assert scenario["verify"]["pixel_compare"]
        assert {"ppt/embeddings/", "ppt/media/"} <= set(scenario["verify"]["forbid_added_prefixes"])
        assert scenario["verify"]["require_xml_elements"]["ppt/slides/slide1.xml"]
    everything = {s["id"] for s in load_scenarios("powerpoint", tier="all")}
    assert {s["id"] for s in PPT_R7} <= everything


@pytest.mark.parametrize("scenario", PPT_R7, ids=lambda s: s["id"])
def test_round7_powerpoint_scenario_passes_headless(scenario, tmp_path) -> None:
    record, saved = _run_headless(scenario, tmp_path)
    assert record["status"] == "PASS_HEADLESS", record
    with zipfile.ZipFile(record["fixture"]) as before, zipfile.ZipFile(saved) as after:
        assert set(before.namelist()) == set(after.namelist())
        slides = [z.read("ppt/slides/slide1.xml") for z in (before, after)]
    for mark in (
        b"<p:oleObj ",
        b"<mc:AlternateContent",
        b"<a:reflection ",
        b"<a:glow ",
        b"<p:cxnSp>",
    ):
        assert slides[1].count(mark) >= slides[0].count(mark), mark


@pytest.mark.parametrize("scenario", PPT_R7, ids=lambda s: s["id"])
def test_a_dropped_object_effect_or_connector_fails_the_scenario(
    scenario, tmp_path, monkeypatch
) -> None:
    lost = scenario["verify"]["require_xml_elements"]["ppt/slides/slide1.xml"][0]

    def save_without_it(_profile, src, dst, _ops) -> dict:
        with zipfile.ZipFile(src) as before, zipfile.ZipFile(dst, "w") as after:
            for name in before.namelist():
                data = before.read(name)
                if name == "ppt/slides/slide1.xml":
                    data = data.replace(f":{lost}".encode(), b":lost")
                after.writestr(name, data)
        return {"ok": True}

    monkeypatch.setattr(paired_actions, "_apply_atb_ops_and_save", save_without_it)
    record, _saved = _run_headless(scenario, tmp_path)
    assert record["status"] == "FAIL"
    assert record["missing_elements"] == [f"ppt/slides/slide1.xml:{lost}"]


def test_dropped_controls_and_copied_media_fail_the_scenario(tmp_path, monkeypatch) -> None:
    def save_as_before(_profile, src, dst, _ops) -> dict:
        """What a save did before #950 and #951."""
        with zipfile.ZipFile(src) as before, zipfile.ZipFile(dst, "w") as after:
            for name in before.namelist():
                data = before.read(name)
                if name == "ppt/slides/slide1.xml":
                    head, rest = data.split(b"<p:controls>")
                    data = head + rest.split(b"</p:controls>")[1]
                after.writestr(name, data)
            after.writestr("ppt/media/image27.wmf", before.read("ppt/media/image1.wmf"))
            after.writestr("ppt/media/image28.wmf", b"a new picture")
        return {"ok": True}

    monkeypatch.setattr(paired_actions, "_apply_atb_ops_and_save", save_as_before)
    record, saved = _run_headless(ACTIVEX, tmp_path)
    assert record["status"] == "FAIL"
    assert record["missing_elements"] == ["ppt/slides/slide1.xml:controls"]
    assert record["duplicated_media"] == ["ppt/media/image27.wmf"]
    assert record["forbidden_added"] == ["ppt/media/image27.wmf", "ppt/media/image28.wmf"]
    assert set(record["xml_semantics"]["issues"]) == {
        "required_elements_missing",
        "untouched_media_duplicated",
        "untouched_parts_duplicated",
    }
    assert duplicated_media(Path(record["fixture"]), Path(record["fixture"])) == []
    assert missing_xml_elements(saved, {"ppt/none.xml": ["a"]}) == ["ppt/none.xml:a"]


def test_ui_audit_sets_the_style_again_before_each_walkthrough(tmp_path, monkeypatch) -> None:
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    (corpus / "a.pptx").write_bytes(b"")
    style = ["classic"]
    seen: list[tuple[str, str]] = []

    def set_style(new: str) -> str:
        old, style[0] = style[0], new
        return old

    def capture(args, **_kwargs) -> dict:
        style[0] = "classic"  # the captured window saves its own style as it closes
        return {}

    def walk(_cmd, _steps, _out, label, **_kwargs) -> dict:
        seen.append((label, style[0]))
        return {"ok": True}

    monkeypatch.setattr(craft, "_set_ui_style", set_style)
    monkeypatch.setattr(craft, "run_craft_json", capture)
    monkeypatch.setattr(craft, "_run_live_walkthrough", walk)
    monkeypatch.setattr(craft.subprocess, "run", MagicMock(side_effect=RuntimeError("stop here")))
    argv = ["--app", "powerpoint", "--work-root", str(tmp_path / "work")]
    argv += ["--corpus-dir", str(corpus), "--docs-dir", str(tmp_path / "docs"), "ui-audit"]
    args = craft.build_parser().parse_args(argv)
    with pytest.raises(RuntimeError, match="stop here"):
        craft.cmd_ui_audit(args)
    assert seen[:2] == [("lectern_ribbon", "ribbon"), ("lectern_classic", "classic")]
    assert style == ["classic"]


def test_evidence_bundles_are_compared_without_the_clean_room(tmp_path, monkeypatch) -> None:
    run = MagicMock(return_value={})
    monkeypatch.setattr(round_ledger, "run_craft_json", run)
    round_ledger.compare_evidence_bundles(tmp_path / "old.json", tmp_path / "new.json")
    assert run.call_args.kwargs["clean_room"] is False


WORD_R4 = json.loads((SCENARIOS_DIR / "word_round4.json").read_text(encoding="utf-8"))


def test_round4_word_covers_the_three_topics() -> None:
    topics = ("embeddings", "charts", "comments")
    assert [s["topic"] for s in WORD_R4] == list(topics)
    for topic in topics:
        assert any(s in WORD_R4 for s in load_scenarios("word", tier=f"focus:{topic}"))
    assert all(op["params"]["at_end"] is True for s in WORD_R4 for op in s["atb_ops"])
    assert {s["id"] for s in WORD_R4} <= {s["id"] for s in load_scenarios("word", tier="all")}


@pytest.mark.parametrize("scenario", WORD_R4, ids=[s["id"] for s in WORD_R4])
def test_round4_word_scenario_keeps_every_critical_part(scenario, tmp_path) -> None:
    src, dst = craft.REPO_ROOT / scenario["fixture"], tmp_path / "out.docx"
    res = _apply_atb_ops_and_save(craft.get_app_profile("word"), src, dst, scenario["atb_ops"])
    assert res["ok"], res
    assert inspect_ooxml_semantics("word", dst, scenario["verify"]["xml_checks"])["ok"]
    with zipfile.ZipFile(src) as before, zipfile.ZipFile(dst) as after:
        critical = {n for n in before.namelist() if craft.is_critical_part("word", n)}
        assert critical <= set(after.namelist())
        kept = [n for n in before.namelist() if n.startswith(("word/embeddings/", "word/charts/"))]
        assert all(before.read(n) == after.read(n) for n in kept)
        body = after.read("word/document.xml")
    assert scenario["atb_ops"][0]["params"]["text"].strip().encode() in body


WORD_R5 = json.loads((SCENARIOS_DIR / "word_round5.json").read_text(encoding="utf-8"))


def test_round5_word_covers_the_four_topics() -> None:
    topics = ("track_changes", "omml_math", "smartart", "comments")
    assert [s["topic"] for s in WORD_R5] == list(topics)
    for scenario in WORD_R5:
        assert scenario in load_scenarios("word", tier=f"focus:{scenario['topic']}")
        assert (craft.REPO_ROOT / scenario["fixture"]).is_file()
    assert all(op["params"]["at_end"] is True for s in WORD_R5 for op in s["atb_ops"])
    assert {s["id"] for s in WORD_R5} <= {s["id"] for s in load_scenarios("word", tier="all")}


@pytest.mark.parametrize("scenario", WORD_R5, ids=[s["id"] for s in WORD_R5])
def test_round5_word_scenario_keeps_its_topic(scenario, tmp_path) -> None:
    src, dst = craft.REPO_ROOT / scenario["fixture"], tmp_path / "out.docx"
    res = _apply_atb_ops_and_save(craft.get_app_profile("word"), src, dst, scenario["atb_ops"])
    assert res["ok"], res
    assert inspect_ooxml_semantics("word", dst, scenario["verify"]["xml_checks"])["ok"]
    assert comment_mark_drops(src, dst) == []
    with zipfile.ZipFile(src) as before, zipfile.ZipFile(dst) as after:
        critical = {n for n in before.namelist() if craft.is_critical_part("word", n)}
        assert critical <= set(after.namelist())
        diagrams = [n for n in before.namelist() if n.startswith("word/diagrams/")]
        assert all(before.read(n) == after.read(n) for n in diagrams)
        old, new = (LET.fromstring(z.read("word/document.xml")) for z in (before, after))
    marks = {
        "track_changes": (
            "moveFrom",
            "moveTo",
            "moveFromRangeStart",
            "moveFromRangeEnd",
            "moveToRangeStart",
            "moveToRangeEnd",
        ),
        "omml_math": ("oMath", "groupChr", "limUpp", "limLow"),
        "smartart": ("relIds",),
        "comments": ("commentRangeStart", "commentRangeEnd", "commentReference"),
    }[scenario["topic"]]
    count = {m: [sum(1 for _ in root.iter(f"{{*}}{m}")) for root in (old, new)] for m in marks}
    assert any(before for before, _after in count.values())
    assert all(before == after for before, after in count.values()), count
    text = scenario["atb_ops"][0]["params"]["text"].strip()
    assert text in "".join(new.itertext())


WORD_R6 = json.loads((SCENARIOS_DIR / "word_round6.json").read_text(encoding="utf-8"))


def test_round6_word_covers_macros_and_activex() -> None:
    assert [s["topic"] for s in WORD_R6] == ["macros_vba", "activex"]
    for scenario in WORD_R6:
        assert scenario in load_scenarios("word", tier=f"focus:{scenario['topic']}")
        assert (craft.REPO_ROOT / scenario["fixture"]).is_file()
        assert all(op["params"]["at_end"] is True for op in scenario["atb_ops"])
    assert {s["id"] for s in WORD_R6} <= {s["id"] for s in load_scenarios("word", tier="all")}


@pytest.mark.parametrize("scenario", WORD_R6, ids=[s["id"] for s in WORD_R6])
def test_round6_word_scenario_keeps_its_topic(scenario, tmp_path) -> None:
    src = craft.REPO_ROOT / scenario["fixture"]
    dst = tmp_path / f"out{src.suffix}"
    profile = craft.get_app_profile("word")
    res = _apply_atb_ops_and_save(profile, src, dst, scenario["atb_ops"])
    assert res["ok"], res
    assert inspect_ooxml_semantics("word", dst, scenario["verify"]["xml_checks"])["ok"]
    assert paired_actions._verify_atb_reopen(profile, dst)["ok"]
    with zipfile.ZipFile(src) as before, zipfile.ZipFile(dst) as after:
        critical = {n for n in before.namelist() if craft.is_critical_part("word", n)}
        assert critical <= set(after.namelist())
        own = ("word/vba", "word/_rels/vba", "word/activeX/", "word/media/")
        kept = [n for n in before.namelist() if n.startswith(own)]
        assert kept and all(before.read(n) == after.read(n) for n in kept)
        types = [z.read("[Content_Types].xml") for z in (before, after)]
        macros = [b"document.macroEnabled.main" in t for t in types]
        assert macros == [src.suffix == ".docm"] * 2
        old, new = (z.read("word/document.xml") for z in (before, after))
    assert new.count(b"<w:control ") == old.count(b"<w:control ")
    assert scenario["atb_ops"][0]["params"]["text"].strip().encode() in new


@pytest.mark.parametrize("scenario", load_scenarios("word", tier="all"), ids=lambda s: s["id"])
def test_word_scenarios_keep_the_layout_markup(scenario, tmp_path) -> None:
    src = craft.REPO_ROOT / scenario["fixture"]
    if not src.is_file():
        pytest.skip("the full corpus is not in the repository")
    dst = tmp_path / f"out{src.suffix}"
    profile = craft.get_app_profile("word")
    assert _apply_atb_ops_and_save(profile, src, dst, scenario["atb_ops"])["ok"]
    assert layout_markup_drops(src, dst) == []


def _without(src: Path, dst: Path, part: str, pattern: bytes) -> Path:
    with zipfile.ZipFile(src) as before, zipfile.ZipFile(dst, "w") as after:
        for name in before.namelist():
            data = before.read(name)
            if name == part:
                data, changed = re.subn(pattern, b"", data, count=1)
                assert changed
            after.writestr(name, data)
    return dst


def test_a_dropped_comment_mark_is_named(tmp_path) -> None:
    src = craft.REPO_ROOT / WORD_R5[3]["fixture"]
    assert comment_mark_drops(src, src) == []
    end = rb"<w:commentRangeEnd [^>]*/>"
    broken = _without(src, tmp_path / "broken.docx", "word/document.xml", end)
    assert comment_mark_drops(src, broken) == ["word/document.xml:commentRangeEnd:2 -> 1"]
    assert comment_mark_drops(broken, src) == []  # more marks than before is no loss


def test_a_dropped_comment_mark_fails_the_scenario(tmp_path, monkeypatch) -> None:
    scenario = {**WORD_R5[3], "verify": {"compare_saved_archives": False}}

    def run(name: str) -> dict:
        return run_paired_scenarios(
            "word",
            [scenario],
            work_root=tmp_path / name,
            office_exe=tmp_path / "none.exe",
            skip_ms_live=True,
        )

    assert run("good")["passed"] == 1
    end = rb"<w:commentRangeEnd [^>]*/>"

    def save_without_end(_profile, src, dst, _ops) -> dict:
        _without(src, dst, "word/document.xml", end)
        return {"ok": True}

    monkeypatch.setattr(paired_actions, "_apply_atb_ops_and_save", save_without_end)
    summary = run("bad")
    assert summary["failed"] == 1
    assert "comment_marks_dropped" in summary["scenarios"][0]["xml_semantics"]["issues"]


@pytest.mark.parametrize(
    ("scenario", "pattern", "drop"),
    [
        (WORD_R5[3], rb"<w:docGrid [^>]*/>", "docGrid:1 -> 0"),
        (WORD_R5[2], rb' w:after="0"', 'spacing/after="0":'),
        (WORD_R4[1], rb"<w:wBefore [^>]*/>", "wBefore:"),
        (WORD_R4[1], rb"<w:wAfter [^>]*/>", "wAfter:"),
    ],
    ids=("docGrid", "zero spacing", "wBefore", "wAfter"),
)
def test_dropped_layout_markup_fails_the_scenario(
    scenario, pattern, drop, tmp_path, monkeypatch
) -> None:
    def save_without(_profile, src, dst, _ops) -> dict:
        _without(src, dst, "word/document.xml", pattern)
        return {"ok": True}

    monkeypatch.setattr(paired_actions, "_apply_atb_ops_and_save", save_without)
    summary = run_paired_scenarios(
        "word",
        [{**scenario, "verify": {"compare_saved_archives": False}}],
        work_root=tmp_path,
        office_exe=tmp_path / "none.exe",
        skip_ms_live=True,
    )
    assert summary["failed"] == 1
    record = summary["scenarios"][0]
    assert "layout_markup_dropped" in record["xml_semantics"]["issues"]
    assert len(record["layout_markup_drops"]) == 1
    assert record["layout_markup_drops"][0].startswith(drop)


def test_the_walkthrough_waits_for_a_late_window(monkeypatch) -> None:
    monkeypatch.setattr(craft.time, "sleep", lambda _s: None)
    late = RuntimeError("Process 42 has no windows open")
    running = MagicMock(poll=MagicMock(return_value=None))
    read = MagicMock(side_effect=[late, late, {"nodes": 1}])
    assert craft._once_window_is_open(running, read) == {"nodes": 1}
    assert read.call_count == 3

    for proc, error in (
        (MagicMock(poll=MagicMock(return_value=1)), late),  # it ended
        (running, RuntimeError("access denied")),
    ):
        read = MagicMock(side_effect=error)
        with pytest.raises(RuntimeError):
            craft._once_window_is_open(proc, read)
        assert read.call_count == 1
    read = MagicMock(side_effect=late)
    with pytest.raises(RuntimeError, match="no windows open"):
        craft._once_window_is_open(running, read, timeout=0.0)


def test_suite_counts_come_from_the_result_lists() -> None:
    suite = {
        "steps": [{"status": "PASS"}, {"status": "FAIL"}, {"status": "PASS"}],
        "roundtrip_checks": [{"status": "PASS"}],
    }
    assert craft.suite_counts(suite) == {
        "steps_passed": 2,
        "steps_total": 3,
        "roundtrip_passed": 1,
        "roundtrip_total": 1,
    }
    counted = craft.suite_counts({**suite, "steps_passed": 7, "steps_total": 8})
    assert (counted["steps_passed"], counted["steps_total"]) == (7, 8)
    assert set(craft.suite_counts({}).values()) == {None}


def test_an_insert_without_a_place_goes_to_the_end(tmp_path) -> None:
    dst = tmp_path / "out.docx"
    ops = [{"cmd": "quire.text.insert", "params": {"text": "At the very end."}}]
    profile = craft.get_app_profile("word")
    assert _apply_atb_ops_and_save(profile, DOCX / "poi__60316.docx", dst, ops)["ok"]
    with zipfile.ZipFile(dst) as zf:
        body = zf.read("word/document.xml")
    assert body.index(b"At the very end.") > body.rindex(b"</w:sdt>")


# -- PowerPoint paired actions (#857) ------------------------------------------------------


def _paired(*statuses: str | None) -> dict:
    return {
        "total": len(statuses),
        "passed": 0,
        "failed": len(statuses),
        "scenarios": [
            {
                "id": f"s{i}",
                "bidirectional_reopen": {"atb_in_office": {"status": st}} if st else {},
            }
            for i, st in enumerate(statuses)
        ],
    }


def test_a_reopen_failure_is_anything_but_a_clean_open() -> None:
    summary = _paired("clean_open", "com_error", None, "repair_dialog_detected", "skipped")
    assert paired_reopen_failures(summary) == ["s1", "s3"]
    assert paired_reopen_failures({}) == []


@pytest.mark.parametrize(
    ("tier2", "paired", "count", "verdict"),
    [
        ("clean_open", ["clean_open"], 0, "SHIPPABLE"),
        ("clean_open", ["com_error", "com_error"], 2, "NOT SHIPPABLE"),
        ("clean_open", ["repair_dialog_detected"], 1, "NOT SHIPPABLE"),
        ("com_error", ["com_error"], 2, "NOT SHIPPABLE"),
    ],
)
def test_gate_4_counts_paired_reopen_failures(
    tmp_path, monkeypatch, tier2, paired, count, verdict
) -> None:
    monkeypatch.setattr(craft, "run_craft_json", lambda *a, **k: {})
    work = tmp_path / "work"
    (work / "paired_actions").mkdir(parents=True)
    ui = {"apps": {"powerpoint": {"score_pct": 96.0, "p0_blockers": []}}}
    (work / "ui_score_summary.json").write_text(json.dumps(ui), encoding="utf-8")
    (work / "tier2_edit_reopen.json").write_text(
        json.dumps([{"reopen_status": tier2}]), encoding="utf-8"
    )
    (work / "paired_actions" / "paired_actions_summary.json").write_text(
        json.dumps(_paired(*paired)), encoding="utf-8"
    )
    argv = ["--app", "powerpoint", "--work-root", str(work), "--docs-dir", str(tmp_path / "docs")]
    args = craft.build_parser().parse_args([*argv, "report"])
    assert craft.cmd_report(args) == 0
    (path,) = (tmp_path / "docs").glob("*-summary.json")
    summary = json.loads(path.read_text(encoding="utf-8"))
    assert summary["verdict"] == verdict
    assert summary["reopen_repair_or_fail_count"] == count


def _run_com_helper(tmp_path, monkeypatch, ops: list[dict]) -> MagicMock:
    """Run the COM helper against a stand-in PowerPoint; returns its presentation."""
    app = MagicMock()
    doc = app.Presentations.Open.return_value
    doc.Slides.Count = 3
    doc.SaveAs.side_effect = lambda path: Path(path).write_bytes(b"saved")
    capture = MagicMock()
    capture._launch_office_app.return_value = (app, [])
    capture._find_main_hwnd.return_value = 0
    monkeypatch.setitem(sys.modules, "pythoncom", MagicMock())
    monkeypatch.setitem(sys.modules, "capture_msoffice", capture)
    monkeypatch.setattr("time.sleep", lambda _s: None)
    monkeypatch.setattr(sys, "path", list(sys.path))
    ops_file = tmp_path / "ops.json"
    ops_file.write_text(json.dumps(prepare_office_ops("powerpoint", ops)), encoding="utf-8")
    out = tmp_path / "out.json"
    names = ["src.pptx", "office.pptx", "atb.pptx"]
    paths = [str(tmp_path / n) for n in names]
    argv = ["-c", str(tmp_path), "powerpoint", *paths, str(ops_file), str(out), str(tmp_path)]
    monkeypatch.setattr(sys, "argv", argv)
    exec(compile(_COM_HELPER, "com_helper", "exec"), {"__name__": "__main__"})
    result = json.loads(out.read_text(encoding="utf-8"))
    assert result["office_edit"]["ok"], result
    assert result["reopen_atb_in_office"]["status"] == "clean_open", result
    return doc


def test_the_helper_inserts_a_table(tmp_path, monkeypatch) -> None:
    op = {"op": "add_table", "slide": 2, "rows": 3, "cols": 4, "x": 10, "y": 20, "w": 300}
    doc = _run_com_helper(tmp_path, monkeypatch, [{**op, "data": [["A", "B"]]}])
    doc.Slides.assert_any_call(2)
    add_table = doc.Slides.return_value.Shapes.AddTable
    add_table.assert_called_once_with(3, 4, 10.0, 20.0, 300.0, 120.0)
    cells = [c.args for c in add_table.return_value.Table.Cell.call_args_list]
    assert cells == [(1, 1), (1, 2)]


def test_the_helper_writes_ea_vert_and_shows_the_edited_slide(tmp_path, monkeypatch) -> None:
    ops = [
        {"op": "add_textbox", "slide": 2, "text": "horizontal"},
        {"op": "add_textbox", "slide": 2, "vert": "eaVert", "text": "vertical"},
    ]
    doc = _run_com_helper(tmp_path, monkeypatch, ops)
    calls = doc.Slides.return_value.Shapes.AddTextbox.call_args_list
    # MsoTextOrientation: 1 is horizontal, 4 is vertical for East Asian text (eaVert).
    assert [c.args[0] for c in calls] == [1, 4]
    shown = [c.args[0] for c in doc.Windows.return_value.View.GotoSlide.call_args_list]
    assert shown == [2, 2]  # Office's own file, then ATBOffice's


def test_an_unknown_office_operation_fails_its_scenario(tmp_path) -> None:
    (scenario,) = load_scenarios("powerpoint", scenario_id="ppt-focus-r3-01-ea-vert-textbox")
    scenario["office_ops"] = [{"op": "add_chart"}]
    summary = run_paired_scenarios(
        "powerpoint",
        [scenario],
        work_root=tmp_path,
        office_exe=tmp_path / "none.exe",
        skip_ms_live=True,
    )
    assert summary["failed"] == 1
    assert "add_chart" in summary["scenarios"][0]["error"]


# -- round 7: notes, section headers, cell properties (#962) ------------------------------

WORD_R7 = json.loads((SCENARIOS_DIR / "word_round7.json").read_text(encoding="utf-8"))


def test_round7_word_covers_notes_headers_and_cell_properties() -> None:
    assert [s["topic"] for s in WORD_R7] == [
        "footnotes_endnotes",
        "headers_footers",
        "table_cell_props",
    ]
    for scenario in WORD_R7:
        assert scenario in load_scenarios("word", tier=f"focus:{scenario['topic']}")
        assert (craft.REPO_ROOT / scenario["fixture"]).is_file()
        assert all(op["params"]["at_end"] is True for op in scenario["atb_ops"])
    assert {s["id"] for s in WORD_R7} <= {s["id"] for s in load_scenarios("word", tier="all")}


@pytest.mark.parametrize("scenario", WORD_R7, ids=[s["id"] for s in WORD_R7])
def test_round7_word_scenario_passes_headless(scenario, tmp_path) -> None:
    summary = run_paired_scenarios(
        "word",
        [{**scenario, "verify": {**scenario["verify"], "compare_saved_archives": False}}],
        work_root=tmp_path,
        office_exe=tmp_path / "none.exe",
        skip_ms_live=True,
    )
    assert summary["passed"] == 1, summary["scenarios"]


def _saved(scenario, tmp_path) -> tuple[Path, Path]:
    src = craft.REPO_ROOT / scenario["fixture"]
    dst = tmp_path / f"out{src.suffix}"
    profile = craft.get_app_profile("word")
    assert _apply_atb_ops_and_save(profile, src, dst, scenario["atb_ops"])["ok"]
    return src, dst


def test_notes_keep_their_references_numbers_and_text(tmp_path) -> None:
    src, dst = _saved(WORD_R7[0], tmp_path)
    for part, tags in (
        ("word/document.xml", (b"<w:footnoteReference ", b"<w:endnoteReference ")),
        ("word/footnotes.xml", (b"<w:footnoteRef/>", b"Third footnote.")),
        ("word/endnotes.xml", (b"<w:endnoteRef/>", b"Second endnote.")),
    ):
        with zipfile.ZipFile(src) as before, zipfile.ZipFile(dst) as after:
            for tag in tags:
                assert after.read(part).count(tag) == before.read(part).count(tag) > 0


def test_a_section_without_headers_stays_linked(tmp_path) -> None:
    pattern = rb'<w:(header|footer)Reference w:type="(\w+)"'
    found = []
    for path in _saved(WORD_R7[1], tmp_path):
        with zipfile.ZipFile(path) as zf:
            body = zf.read("word/document.xml")
        sections = re.findall(rb"<w:sectPr.*?</w:sectPr>", body, re.DOTALL)
        found.append([sorted(re.findall(pattern, s)) for s in sections])
    assert found[0] == found[1]
    assert [len(refs) for refs in found[1]] == [3, 0, 1]


@pytest.mark.parametrize("scenario", load_scenarios("word", tier="all"), ids=lambda s: s["id"])
def test_word_scenarios_keep_the_untouched_markup(scenario, tmp_path) -> None:
    if not (craft.REPO_ROOT / scenario["fixture"]).is_file():
        pytest.skip("the full corpus is not in the repository")
    assert untouched_markup_changes(*_saved(scenario, tmp_path)) == []


def _replaced(
    src: Path, dst: Path, pattern: bytes, new: bytes, part: str = "word/document.xml"
) -> Path:
    with zipfile.ZipFile(src) as before, zipfile.ZipFile(dst, "w") as after:
        for name in before.namelist():
            data = before.read(name)
            if name == part:
                data, changed = re.subn(pattern, new, data, count=1)
                assert changed
            after.writestr(name, data)
    return dst


CELLS = "tests/docs/word/craft/libreoffice__02220d7bc652__floattable-overlap-cell.docx"
HINTS = "tests/docs/word/craft/openxml-sdk__14121c8fe842__crossTableComment.docx"
TOC = "tests/docs/word/craft/libreoffice__022c7f947eb9__tdf154478.docx"


@pytest.mark.parametrize(
    ("fixture", "pattern", "new", "change"),
    [
        (CELLS, rb"<w:tblW [^>]*/>", b"", "tblW:"),
        (CELLS, rb"<w:noWrap/>", b"", "noWrap:10 -> 9"),
        (CELLS, rb"<w:hideMark/>", b"", "hideMark:8 -> 7"),
        (HINTS, rb'<w:rFonts w:hint="eastAsia"/>', b"", "rFonts/hint:"),
        (TOC, rb"<w:webHidden/>", b"", "webHidden:26 -> 25"),
        (TOC, rb"<w:bookmarkStart [^>]*displacedBy[^>]*/>", b"", "bookmarkStart between blocks:"),
        (TOC, rb"<w:bookmarkEnd [^>]*/>", b"", "bookmarkEnd"),
        (
            TOC,
            rb'<w:rFonts w:ascii="Arial Black"',
            b'<w:rFonts w:eastAsia="SimSun" w:ascii="Arial Black"',
            "rFonts/eastAsia=SimSun:0 -> ",
        ),
    ],
    ids=("tblW", "noWrap", "hideMark", "hint", "webHidden", "start", "end", "SimSun"),
)
def test_changed_untouched_markup_fails_the_scenario(
    fixture, pattern, new, change, tmp_path, monkeypatch
) -> None:
    def save_changed(_profile, src, dst, _ops) -> dict:
        _replaced(src, dst, pattern, new)
        return {"ok": True}

    monkeypatch.setattr(paired_actions, "_apply_atb_ops_and_save", save_changed)
    summary = run_paired_scenarios(
        "word",
        [{**WORD_R7[2], "fixture": fixture, "verify": {"compare_saved_archives": False}}],
        work_root=tmp_path,
        office_exe=tmp_path / "none.exe",
        skip_ms_live=True,
    )
    record = summary["scenarios"][0]
    assert summary["failed"] == 1
    assert "untouched_markup_changed" in record["xml_semantics"]["issues"]
    assert len(record["untouched_markup_changes"]) == 1
    assert record["untouched_markup_changes"][0].startswith(change)


# -- round 8: section numbering, theme formatting, picture bullets (#987) ------------------

WORD_R8 = json.loads((SCENARIOS_DIR / "word_round8.json").read_text(encoding="utf-8"))
SECTION = "tests/docs/word/craft/libreoffice__0007e985d7b0__tdf131936.docx"
NOTES = "tests/docs/word/craft/atb__footnotes_endnotes.docx"
PLAIN = "tests/docs/word/craft/libreoffice__00028a1beb24__tdf123389.docx"


def test_round8_word_covers_sections_themes_and_picture_bullets() -> None:
    topics = ["section_numbering", "theme_formatting", "picture_bullets"]
    assert [s["topic"] for s in WORD_R8] == topics
    for scenario in WORD_R8:
        assert scenario in load_scenarios("word", tier=f"focus:{scenario['topic']}")
        assert (craft.REPO_ROOT / scenario["fixture"]).is_file()
        assert all(op["params"]["at_end"] is True for op in scenario["atb_ops"])
    assert {s["id"] for s in WORD_R8} <= {s["id"] for s in load_scenarios("word", tier="all")}


@pytest.mark.parametrize("scenario", WORD_R8, ids=[s["id"] for s in WORD_R8])
def test_round8_word_scenario_passes_headless(scenario, tmp_path) -> None:
    summary = run_paired_scenarios(
        "word",
        [{**scenario, "verify": {**scenario["verify"], "compare_saved_archives": False}}],
        work_root=tmp_path,
        office_exe=tmp_path / "none.exe",
        skip_ms_live=True,
    )
    assert summary["passed"] == 1, summary["scenarios"]


@pytest.mark.parametrize(
    ("fixture", "pattern", "new", "change", "part"),
    [
        (SECTION, rb"<w:pgNumType [^>]*/>", b"", "word/document.xml:pgNumType:1 -> 0", None),
        (SECTION, rb"<w:type [^>]*/>", b"", "word/document.xml:sectPr/type:1 -> 0", None),
        (SECTION, rb"<w:formProt [^>]*/>", b"", "word/document.xml:formProt:1 -> 0", None),
        (SECTION, rb"<w:bidi(?: [^>]*)?/>", b"", "word/document.xml:bidi:1 -> 0", None),
        (TOC, rb"<w:noProof/>", b"", "noProof:", None),
        (TOC, rb' w:asciiTheme="[^"]*"', b"", "rFonts/asciiTheme:", None),
        (TOC, rb' w:hAnsiTheme="[^"]*"', b"", "rFonts/hAnsiTheme:", None),
        (TOC, rb'(Theme="\w+") w:eastAsiaTheme="[^"]*"', rb"\1", "rFonts/eastAsiaTheme:", None),
        (
            NOTES,
            rb"<w:pPr><w:spacing [^>]*/></w:pPr>",
            b"",
            "word/footnotes.xml:separator/pPr:1 -> 0",
            "word/footnotes.xml",
        ),
        (
            NOTES,
            rb"<w:pPr><w:spacing [^>]*/></w:pPr>",
            b"",
            "word/endnotes.xml:separator/pPr:1 -> 0",
            "word/endnotes.xml",
        ),
        (
            PLAIN,
            rb"(<w:r(?: [^>]*)?>)(<w:t)",
            rb'\1<w:rPr><w:lang w:val="en-US"/></w:rPr>\2',
            "lang:0 -> ",
            None,
        ),
        (
            PLAIN,
            rb"</w:tblPr>",
            b'<w:tblCellMar><w:left w:w="108" w:type="dxa"/></w:tblCellMar></w:tblPr>',
            "word/document.xml:tblCellMar:0 -> 1",
            None,
        ),
    ],
    ids=(
        "pgNumType type formProt bidi noProof asciiTheme hAnsiTheme eastAsiaTheme"
        " footnotes endnotes lang tblCellMar"
    ).split(),
)
def test_changed_details_fail_the_scenario(
    fixture, pattern, new, change, part, tmp_path, monkeypatch
) -> None:
    def save_changed(_profile, src, dst, _ops) -> dict:
        _replaced(src, dst, pattern, new, part or "word/document.xml")
        return {"ok": True}

    monkeypatch.setattr(paired_actions, "_apply_atb_ops_and_save", save_changed)
    summary = run_paired_scenarios(
        "word",
        [{**WORD_R8[0], "fixture": fixture, "verify": {"compare_saved_archives": False}}],
        work_root=tmp_path,
        office_exe=tmp_path / "none.exe",
        skip_ms_live=True,
    )
    record = summary["scenarios"][0]
    assert summary["failed"] == 1
    assert "untouched_markup_changed" in record["xml_semantics"]["issues"]
    assert len(record["untouched_markup_changes"]) == 1, record["untouched_markup_changes"]
    assert record["untouched_markup_changes"][0].startswith(change)


def test_a_lost_theme_colour_is_a_change(tmp_path) -> None:
    ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"

    def write(name: str, color: str) -> Path:
        run = f"<w:r><w:rPr><w:color {color}/></w:rPr><w:t>abc</w:t></w:r>"
        with zipfile.ZipFile(tmp_path / name, "w") as zf:
            zf.writestr(
                "word/document.xml",
                f'<w:document xmlns:w="{ns}"><w:body><w:p>{run}</w:p></w:body></w:document>',
            )
        return tmp_path / name

    themed = write("themed.docx", 'w:val="365F91" w:themeColor="accent1"')
    plain = write("plain.docx", 'w:val="365F91"')
    assert untouched_markup_changes(themed, plain) == [
        "color/themeColor:3 -> 0 in 'word/document.xml: abc'"
    ]
    assert untouched_markup_changes(plain, themed) == []


def test_joined_runs_are_no_loss(tmp_path) -> None:
    run = '<w:r><w:rPr><w:rFonts w:hint="eastAsia"/><w:noProof/></w:rPr><w:t>{}</w:t></w:r>'
    ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"

    def write(name: str, *texts: str) -> Path:
        body = "".join(run.format(t) for t in texts)
        with zipfile.ZipFile(tmp_path / name, "w") as zf:
            zf.writestr(
                "word/document.xml",
                f'<w:document xmlns:w="{ns}"><w:body><w:p>{body}</w:p></w:body></w:document>',
            )
        return tmp_path / name

    two, one = write("two.docx", "ab", "cd"), write("one.docx", "abcd")
    assert untouched_markup_changes(two, one) == untouched_markup_changes(one, two) == []


@pytest.mark.parametrize(("app", "region"), [("excel", "workspace"), ("word", "canvas")])
def test_tier2_shows_ledger_with_its_scroll_bars_and_tabs(
    tmp_path, monkeypatch, app: str, region: str
) -> None:
    """Excel's picture has them; without them a sheet opened a row further up (#968)."""
    from scripts.office_diff import capture

    doc = tmp_path / "a.bin"
    doc.write_bytes(b"")
    entry = {"file": doc.name, "path": str(doc), "ext": "", "category": "", "prior_issue": ""}
    monkeypatch.setattr(craft, "select_tier2_targets", lambda *a, **k: [entry])
    monkeypatch.setattr(craft, "BASE_PY", tmp_path / "none")
    regions: list[str] = []

    def render(_target, _out_dir, **kw):
        regions.append("canvas" if kw.get("canvas_only") else kw["region"])
        return SimpleNamespace(status="captured", error="")

    monkeypatch.setattr(capture, "run_isolated_capture", render)
    argv = ["--app", app, "--work-root", str(tmp_path / "work")]
    argv += ["--docs-dir", str(tmp_path / "docs"), "tier2-visual-edit"]
    args = craft.build_parser().parse_args([*argv, "--skip-ms-live", "--edit-count", "0"])
    assert craft.cmd_tier2_visual_edit(args) == 0
    assert regions == [region]
