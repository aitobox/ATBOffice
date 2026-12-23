# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Office diff harness: no stale results, broken sources, content-control scenarios (#841)."""

from __future__ import annotations

import json
import subprocess
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts.office_diff import freshness
from scripts.office_diff import office_craft_diff as craft
from scripts.office_diff.paired_actions import (
    SCENARIOS_DIR,
    _apply_atb_ops_and_save,
    inspect_ooxml_semantics,
    load_scenarios,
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


def test_an_insert_without_a_place_goes_to_the_end(tmp_path) -> None:
    dst = tmp_path / "out.docx"
    ops = [{"cmd": "quire.text.insert", "params": {"text": "At the very end."}}]
    profile = craft.get_app_profile("word")
    assert _apply_atb_ops_and_save(profile, DOCX / "poi__60316.docx", dst, ops)["ok"]
    with zipfile.ZipFile(dst) as zf:
        body = zf.read("word/document.xml")
    assert body.index(b"At the very end.") > body.rindex(b"</w:sdt>")
