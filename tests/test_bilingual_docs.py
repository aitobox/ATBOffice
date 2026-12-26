# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Integrity tests for bilingual English/Chinese public documentation."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DOCS_DIR = REPO_ROOT / "docs"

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


def _resolve_relative_links(path: Path) -> list[tuple[str, Path]]:
    """Return (raw_target, resolved_path) pairs for all local links in ``path``."""
    return [(target, (path.parent / target).resolve()) for target in _extract_relative_links(path)]


def test_only_expected_public_docs_remain_at_repo_root() -> None:
    """Only README.md remains at root among bilingual public docs; the other 5 live in docs/."""
    assert (REPO_ROOT / "README.md").is_file()
    assert (REPO_ROOT / "LICENSE").is_file()
    assert (REPO_ROOT / "AGENTS.md").is_file()
    assert (REPO_ROOT / "CHANGELOG.md").is_file()

    moved = (
        "README.zh-CN.md",
        "CONTRIBUTING.md",
        "CONTRIBUTING.zh-CN.md",
        "LICENSE-COMMERCIAL.md",
        "LICENSE-COMMERCIAL.zh-CN.md",
    )
    for name in moved:
        assert not (REPO_ROOT / name).exists(), f"{name} should be moved into docs/"
        assert (DOCS_DIR / name).is_file(), f"Missing docs/{name}"


def test_policy_docs_exist_and_switch_languages() -> None:
    """CONTRIBUTING and LICENSE-COMMERCIAL exist in docs/ as EN/ZH-CN pairs with switchers."""
    expected = {
        DOCS_DIR / "CONTRIBUTING.md": "**English** | [简体中文](CONTRIBUTING.zh-CN.md)",
        DOCS_DIR / "CONTRIBUTING.zh-CN.md": "[English](CONTRIBUTING.md) | **简体中文**",
        DOCS_DIR / "LICENSE-COMMERCIAL.md": "**English** | [简体中文](LICENSE-COMMERCIAL.zh-CN.md)",
        DOCS_DIR / "LICENSE-COMMERCIAL.zh-CN.md": "[English](LICENSE-COMMERCIAL.md) | **简体中文**",
    }
    for doc, switcher in expected.items():
        assert doc.is_file(), f"Missing {doc}"
        assert switcher in doc.read_text(encoding="utf-8"), f"Missing switcher in {doc}"


def test_policy_docs_links_resolve_and_stay_in_language() -> None:
    """Relative links in docs/ policy docs resolve on disk and avoid cross-language leaks."""
    en_docs = {
        DOCS_DIR / "CONTRIBUTING.md": (DOCS_DIR / "CONTRIBUTING.zh-CN.md").resolve(),
        DOCS_DIR / "LICENSE-COMMERCIAL.md": (DOCS_DIR / "LICENSE-COMMERCIAL.zh-CN.md").resolve(),
    }
    zh_docs = {
        DOCS_DIR / "CONTRIBUTING.zh-CN.md": (DOCS_DIR / "CONTRIBUTING.md").resolve(),
        DOCS_DIR / "LICENSE-COMMERCIAL.zh-CN.md": (DOCS_DIR / "LICENSE-COMMERCIAL.md").resolve(),
    }

    for doc, switcher_resolved in en_docs.items():
        for raw, resolved in _resolve_relative_links(doc):
            assert resolved.exists(), f"Broken link {raw!r} in {doc}"
            if resolved != switcher_resolved:
                assert not resolved.name.endswith(".zh-CN.md"), (
                    f"English doc {doc} links to Chinese doc {raw!r}"
                )

    en_policy_targets = {
        (DOCS_DIR / "CONTRIBUTING.md").resolve(),
        (DOCS_DIR / "LICENSE-COMMERCIAL.md").resolve(),
    }
    for doc, switcher_resolved in zh_docs.items():
        for raw, resolved in _resolve_relative_links(doc):
            assert resolved.exists(), f"Broken link {raw!r} in {doc}"
            if resolved != switcher_resolved:
                assert resolved not in en_policy_targets, (
                    f"Chinese doc {doc} links to English policy doc {raw!r}"
                )


def test_policy_docs_preserve_legal_invariants() -> None:
    """CLA and commercial license invariants are preserved faithfully in both languages."""
    contrib_required = (
        "I agree to the ATBOffice CLA in CONTRIBUTING.md",
        "AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial",
        "LicenseRef-ATBOffice-Commercial",
        "office@aitobox.com",
        "AiToBox",
    )
    for filename in ("CONTRIBUTING.md", "CONTRIBUTING.zh-CN.md"):
        text = (DOCS_DIR / filename).read_text(encoding="utf-8")
        for token in contrib_required:
            assert token in text, f"Missing {token!r} in docs/{filename}"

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
        "office@aitobox.com",
        "AiToBox",
        "https://github.com/aitobox/ATBOffice",
    )
    for filename in ("LICENSE-COMMERCIAL.md", "LICENSE-COMMERCIAL.zh-CN.md"):
        text = (DOCS_DIR / filename).read_text(encoding="utf-8")
        for token in commercial_required:
            assert token in text, f"Missing {token!r} in docs/{filename}"

    for filename in ("CONTRIBUTING.md", "LICENSE-COMMERCIAL.md"):
        stripped = (DOCS_DIR / filename).read_text(encoding="utf-8").replace("简体中文", "")
        assert not _CJK_RE.search(stripped), f"Unexpected CJK text found in English docs/{filename}"


def test_readme_pair_switchers_and_image_isolation() -> None:
    """README.md and docs/README.zh-CN.md switch cleanly and point to their own screenshot sets."""
    en_readme = REPO_ROOT / "README.md"
    zh_readme = DOCS_DIR / "README.zh-CN.md"
    assert en_readme.is_file()
    assert zh_readme.is_file()

    en_text = en_readme.read_text(encoding="utf-8")
    zh_text = zh_readme.read_text(encoding="utf-8")

    assert "**English** | [简体中文](docs/README.zh-CN.md)" in en_text
    assert "[English](../README.md) | **简体中文**" in zh_text

    en_expected_images = {
        (DOCS_DIR / "images/en/start-center-recent.png").resolve(),
        (DOCS_DIR / "images/en/start-center-templates.png").resolve(),
        (DOCS_DIR / "images/en/quire.png").resolve(),
        (DOCS_DIR / "images/en/ledger.png").resolve(),
        (DOCS_DIR / "images/en/lectern.png").resolve(),
    }
    zh_expected_images = {
        (DOCS_DIR / "images/start-center-recent.png").resolve(),
        (DOCS_DIR / "images/start-center-templates.png").resolve(),
        (DOCS_DIR / "images/quire.png").resolve(),
        (DOCS_DIR / "images/ledger.jpg").resolve(),
        (DOCS_DIR / "images/lectern.png").resolve(),
    }

    en_resolved = {resolved for _, resolved in _resolve_relative_links(en_readme)}
    zh_resolved = {resolved for _, resolved in _resolve_relative_links(zh_readme)}

    assert en_expected_images.issubset(en_resolved)
    assert not (zh_expected_images & en_resolved), "English README references Chinese screenshots"

    assert zh_expected_images.issubset(zh_resolved)
    assert not (en_expected_images & zh_resolved), "Chinese README references English screenshots"


def test_readme_links_resolve_and_stay_in_language() -> None:
    """All relative links in README.md and docs/README.zh-CN.md exist and stay in language."""
    en_readme = REPO_ROOT / "README.md"
    zh_readme = DOCS_DIR / "README.zh-CN.md"

    en_pairs = _resolve_relative_links(en_readme)
    zh_pairs = _resolve_relative_links(zh_readme)

    for raw, resolved in en_pairs:
        assert resolved.exists(), f"Broken link {raw!r} in README.md"
        if resolved != zh_readme.resolve():
            assert not resolved.name.endswith(".zh-CN.md"), (
                f"English README.md links to Chinese doc {raw!r}"
            )
    assert {
        (DOCS_DIR / "CONTRIBUTING.md").resolve(),
        (DOCS_DIR / "LICENSE-COMMERCIAL.md").resolve(),
        (REPO_ROOT / "LICENSE").resolve(),
    }.issubset({resolved for _, resolved in en_pairs})

    en_policy_targets = {
        (DOCS_DIR / "CONTRIBUTING.md").resolve(),
        (DOCS_DIR / "LICENSE-COMMERCIAL.md").resolve(),
    }
    for raw, resolved in zh_pairs:
        assert resolved.exists(), f"Broken link {raw!r} in docs/README.zh-CN.md"
        if resolved != en_readme.resolve():
            assert resolved not in en_policy_targets, (
                f"Chinese docs/README.zh-CN.md links to English doc {raw!r}"
            )
    assert {
        (DOCS_DIR / "CONTRIBUTING.zh-CN.md").resolve(),
        (DOCS_DIR / "LICENSE-COMMERCIAL.zh-CN.md").resolve(),
        (REPO_ROOT / "LICENSE").resolve(),
    }.issubset({resolved for _, resolved in zh_pairs})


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
        "QT_QPA_PLATFORM=offscreen pytest -n auto",
    )

    for doc in (REPO_ROOT / "README.md", DOCS_DIR / "README.zh-CN.md"):
        text = doc.read_text(encoding="utf-8")
        for script_name in scripts:
            assert script_name in text, f"Missing CLI script {script_name!r} in {doc}"
        for check in ci_checks:
            assert check in text, f"Missing CI check {check!r} in {doc}"


def test_the_mcp_guide_exists_in_both_languages_and_says_the_same() -> None:
    """Same structure, same commands, same tools; only the language differs."""
    from atboffice.mcp.tools import TOOL_NAMES

    guide = DOCS_DIR / "guide"
    english = (guide / "mcp.md").read_text(encoding="utf-8")
    chinese = (guide / "mcp.zh-CN.md").read_text(encoding="utf-8")
    assert "**English** | [简体中文](mcp.zh-CN.md)" in english
    assert "[English](mcp.md) | **简体中文**" in chinese
    assert not _CJK_RE.search(english.replace("简体中文", ""))
    for pattern in (r"^#+ ", r"^```", r"^\|"):
        assert len(re.findall(pattern, english, re.M)) == len(re.findall(pattern, chinese, re.M))
    for text in (english, chinese):
        for token in (
            *TOOL_NAMES,
            "--headless",
            "claude mcp add",
            "127.0.0.1",
            "mcp-history.jsonl",
        ):
            assert token in text, token
    for page in (guide / "mcp.md", guide / "mcp.zh-CN.md"):
        for raw, resolved in _resolve_relative_links(page):
            assert resolved.exists(), f"Broken link {raw!r} in {page.name}"
