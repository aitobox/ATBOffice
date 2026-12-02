# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Integrity tests for root bilingual English/Chinese documentation."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

_MD_LINK_RE = re.compile(r"!?\[[^\]]*\]\(([^)\s]+)(?:\s+[^)]*)?\)")
_CJK_RE = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf]")


def _extract_relative_links(path: Path) -> list[str]:
    """Return local relative Markdown link/image targets (without #fragments)."""
    text = path.read_text(encoding="utf-8")
    targets: list[str] = []
    for raw in _MD_LINK_RE.findall(text):
        if raw.startswith(("http://", "https://", "mailto:", "#")):
            continue
        target = raw.split("#", 1)[0]
        if target:
            targets.append(target)
    return targets


def test_policy_docs_exist_and_switch_languages() -> None:
    """CONTRIBUTING and LICENSE-COMMERCIAL exist in EN/ZH-CN pairs with switchers."""
    expected = {
        "CONTRIBUTING.md": "**English** | [简体中文](CONTRIBUTING.zh-CN.md)",
        "CONTRIBUTING.zh-CN.md": "[English](CONTRIBUTING.md) | **简体中文**",
        "LICENSE-COMMERCIAL.md": "**English** | [简体中文](LICENSE-COMMERCIAL.zh-CN.md)",
        "LICENSE-COMMERCIAL.zh-CN.md": "[English](LICENSE-COMMERCIAL.md) | **简体中文**",
    }
    for filename, switcher in expected.items():
        doc = REPO_ROOT / filename
        assert doc.is_file(), f"Missing {filename}"
        assert switcher in doc.read_text(encoding="utf-8"), f"Missing switcher in {filename}"


def test_policy_docs_links_resolve_and_stay_in_language() -> None:
    """Relative links in policy docs resolve on disk and avoid cross-language leaks."""
    en_docs = {
        "CONTRIBUTING.md": "CONTRIBUTING.zh-CN.md",
        "LICENSE-COMMERCIAL.md": "LICENSE-COMMERCIAL.zh-CN.md",
    }
    zh_docs = {
        "CONTRIBUTING.zh-CN.md": "CONTRIBUTING.md",
        "LICENSE-COMMERCIAL.zh-CN.md": "LICENSE-COMMERCIAL.md",
    }

    for filename, switcher_target in en_docs.items():
        links = _extract_relative_links(REPO_ROOT / filename)
        for target in links:
            assert (REPO_ROOT / target).exists(), f"Broken link {target!r} in {filename}"
            if target != switcher_target:
                assert not target.endswith(".zh-CN.md"), (
                    f"English doc {filename} links to Chinese doc {target!r}"
                )

    for filename, switcher_target in zh_docs.items():
        links = _extract_relative_links(REPO_ROOT / filename)
        for target in links:
            assert (REPO_ROOT / target).exists(), f"Broken link {target!r} in {filename}"
            if target != switcher_target:
                assert target not in ("CONTRIBUTING.md", "LICENSE-COMMERCIAL.md"), (
                    f"Chinese doc {filename} links to English policy doc {target!r}"
                )


def test_policy_docs_preserve_legal_invariants() -> None:
    """CLA and commercial license invariants are preserved faithfully in both languages."""
    contrib_required = (
        "I agree to the ATBOffice CLA in CONTRIBUTING.md",
        "AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial",
        "LicenseRef-ATBOffice-Commercial",
        "aitobox@outlook.com",
        "AiToBox",
    )
    for filename in ("CONTRIBUTING.md", "CONTRIBUTING.zh-CN.md"):
        text = (REPO_ROOT / filename).read_text(encoding="utf-8")
        for token in contrib_required:
            assert token in text, f"Missing {token!r} in {filename}"

    commercial_required = (
        "LicenseRef-ATBOffice-Commercial",
        "AGPLv3",
        "LGPLv3",
        "MPL-2.0",
        "LibreOfficeKit",
        "PySide6",
        "Carlito",
        "Caladea",
        "Tinos",
        "OFL-1.1",
        "aitobox@outlook.com",
        "AiToBox",
        "https://github.com/aitobox/ATBOffice",
    )
    for filename in ("LICENSE-COMMERCIAL.md", "LICENSE-COMMERCIAL.zh-CN.md"):
        text = (REPO_ROOT / filename).read_text(encoding="utf-8")
        for token in commercial_required:
            assert token in text, f"Missing {token!r} in {filename}"

    for filename in ("CONTRIBUTING.md", "LICENSE-COMMERCIAL.md"):
        stripped = (REPO_ROOT / filename).read_text(encoding="utf-8").replace("简体中文", "")
        assert not _CJK_RE.search(stripped), f"Unexpected CJK text found in English {filename}"


def test_readme_pair_switchers_and_image_isolation() -> None:
    """README.md and README.zh-CN.md switch cleanly and point to their own screenshot sets."""
    en_readme = REPO_ROOT / "README.md"
    zh_readme = REPO_ROOT / "README.zh-CN.md"
    assert en_readme.is_file()
    assert zh_readme.is_file()

    en_text = en_readme.read_text(encoding="utf-8")
    zh_text = zh_readme.read_text(encoding="utf-8")

    assert "**English** | [简体中文](README.zh-CN.md)" in en_text
    assert "[English](README.md) | **简体中文**" in zh_text

    en_expected_images = {
        "docs/images/en/start-center-recent.png",
        "docs/images/en/start-center-templates.png",
        "docs/images/en/quire.png",
        "docs/images/en/ledger.png",
        "docs/images/en/lectern.png",
    }
    zh_expected_images = {
        "docs/images/start-center-recent.png",
        "docs/images/start-center-templates.png",
        "docs/images/quire.png",
        "docs/images/ledger.jpg",
        "docs/images/lectern.png",
    }

    en_links = set(_extract_relative_links(en_readme))
    zh_links = set(_extract_relative_links(zh_readme))

    assert en_expected_images.issubset(en_links)
    assert not (zh_expected_images & en_links), "English README references Chinese screenshots"

    assert zh_expected_images.issubset(zh_links)
    assert not any(link.startswith("docs/images/en/") for link in zh_links), (
        "Chinese README references English screenshots"
    )


def test_readme_links_resolve_and_stay_in_language() -> None:
    """All relative links in README.md and README.zh-CN.md exist and stay in language."""
    en_links = _extract_relative_links(REPO_ROOT / "README.md")
    zh_links = _extract_relative_links(REPO_ROOT / "README.zh-CN.md")

    for target in en_links:
        assert (REPO_ROOT / target).exists(), f"Broken link {target!r} in README.md"
        if target != "README.zh-CN.md":
            assert not target.endswith(".zh-CN.md"), (
                f"English README.md links to Chinese doc {target!r}"
            )
    assert {"CONTRIBUTING.md", "LICENSE-COMMERCIAL.md", "LICENSE"}.issubset(set(en_links))

    for target in zh_links:
        assert (REPO_ROOT / target).exists(), f"Broken link {target!r} in README.zh-CN.md"
        if target != "README.md":
            assert target not in ("CONTRIBUTING.md", "LICENSE-COMMERCIAL.md"), (
                f"Chinese README.zh-CN.md links to English doc {target!r}"
            )
    assert {"CONTRIBUTING.zh-CN.md", "LICENSE-COMMERCIAL.zh-CN.md", "LICENSE"}.issubset(
        set(zh_links)
    )


def test_readme_english_has_no_stray_cjk() -> None:
    """English README.md contains no stray Chinese prose outside allowed language labels."""
    text = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    for allowed in ("简体中文", "繁體中文", "日本語"):
        text = text.replace(allowed, "")
    assert not _CJK_RE.search(text), "Unexpected CJK prose found in English README.md"


def test_readme_documents_all_pyproject_scripts_and_ci_checks() -> None:
    """Both READMEs document every CLI script from pyproject.toml and all CI checks."""
    pyproject = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    scripts = list(pyproject["project"]["scripts"].keys())
    ci_checks = (
        "ruff check .",
        "ruff format --check .",
        "mypy src/atboffice/core",
        "pytest",
    )

    for filename in ("README.md", "README.zh-CN.md"):
        text = (REPO_ROOT / filename).read_text(encoding="utf-8")
        for script_name in scripts:
            assert script_name in text, f"Missing CLI script {script_name!r} in {filename}"
        for check in ci_checks:
            assert check in text, f"Missing CI check {check!r} in {filename}"
