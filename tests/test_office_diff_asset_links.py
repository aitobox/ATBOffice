# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Unit tests for CDN URL mapping and asset classification in office_diff."""

from __future__ import annotations

from pathlib import Path

from scripts.office_diff.asset_links import (
    DOCS_CDN_BASE,
    classify_asset,
    format_doc_markdown_link,
    to_docs_cdn_url,
)


def test_user_example_windows_abs_path() -> None:
    raw = r"d:\workspace\ATBOffice\tests\docs\word\docx\libreoffice__A019_min.docx"
    expected = f"{DOCS_CDN_BASE}/word/docx/libreoffice__A019_min.docx"
    assert to_docs_cdn_url(raw, repo_root=Path(r"d:\workspace\ATBOffice")) == expected


def test_case_insensitive_windows_drive_and_relative_paths() -> None:
    upper = r"D:\Workspace\ATBOffice\tests\docs\word\docx\libreoffice__A019_min.docx"
    expected = f"{DOCS_CDN_BASE}/word/docx/libreoffice__A019_min.docx"
    assert to_docs_cdn_url(upper, repo_root=Path(r"d:\workspace\ATBOffice")) == expected

    rel_posix = "tests/docs/full_corpus/word/sample.docx"
    rel_win = r".\tests\docs\full_corpus\excel\sample.xlsx"
    assert to_docs_cdn_url(rel_posix) == f"{DOCS_CDN_BASE}/full_corpus/word/sample.docx"
    assert to_docs_cdn_url(rel_win) == f"{DOCS_CDN_BASE}/full_corpus/excel/sample.xlsx"


def test_percent_encodes_spaces_parens_hash_percent_and_cjk() -> None:
    rel = "tests/docs/full_corpus/powerpoint/AutoShapes (full) #1 50% 测试.pptx"
    url = to_docs_cdn_url(rel)
    assert url is not None
    assert url.startswith(f"{DOCS_CDN_BASE}/full_corpus/powerpoint/")
    assert "AutoShapes%20%28full%29%20%231%2050%25%20%E6%B5%8B%E8%AF%95.pptx" in url


def test_rejects_traversal_and_non_docs_paths() -> None:
    assert to_docs_cdn_url("tests/docs/../../src/atboffice/core/app.py") is None
    assert to_docs_cdn_url("tests/docs/word/../../secrets.txt") is None
    assert to_docs_cdn_url("screenshots/word_craft_diff/step_01_atb.docx") is None
    assert to_docs_cdn_url(r"C:\temp\diff.png") is None
    assert to_docs_cdn_url("tests/docs") is None
    assert to_docs_cdn_url("") is None


def test_classify_asset_cdn_vs_agent_assets_branch() -> None:
    cdn = classify_asset("tests/docs/word/docx/libreoffice__A019_min.docx")
    assert cdn["kind"] == "cdn"
    assert cdn["upload_policy"] == "link_cdn_only"
    assert cdn["cdn_url"] == f"{DOCS_CDN_BASE}/word/docx/libreoffice__A019_min.docx"

    local = classify_asset("screenshots/powerpoint_craft_diff/step_01_atb.pptx")
    assert local["kind"] == "generated_local"
    assert local["upload_policy"] == "agent_assets_branch"
    assert local["cdn_url"] is None


def test_format_doc_markdown_link() -> None:
    rel = "tests/docs/word/docx/libreoffice__A019_min.docx"
    assert (
        format_doc_markdown_link(rel)
        == f"[`libreoffice__A019_min.docx`]({DOCS_CDN_BASE}/word/docx/libreoffice__A019_min.docx)"
    )
    assert format_doc_markdown_link(rel, label="A019") == (
        f"[`A019`]({DOCS_CDN_BASE}/word/docx/libreoffice__A019_min.docx)"
    )
    assert format_doc_markdown_link("screenshots/diff.png") == "`screenshots/diff.png`"
