# Epic #1064: MCP Productization

**Branch:** `agent/epic-1064-mcp-productization` (base `main@b34986e`)

One branch, one PR; issue-scoped commits. The design note the epic links to
(`docs/superpowers/specs/2026-12-26-mcp-productization-design.md`) is not in the
repository, so the issue bodies are the specification.

| Step | Issue | Subject | Status |
|---|---|---|---|
| 1 | #1065 | `--mcp` entry, discovery file, server lifecycle | done |
| 2 | #1066 | stdio-to-loopback bridge | done |
| 3 | #1067 | FormatAdapter loaders, permission and overwrite policy | done |
| 4 | #1068 | four new tools, two resources, PDF/PNG export | done |
| 5 | #1069 | redacted call telemetry and history log | done |
| 6 | #1070 | status widget, MCP Console, Options sync | in progress |
| 7 | #1071 | end-to-end co-editing and bridge tests | todo |
| 8 | #1072 | packaging, smoke checks, bilingual guide | todo |

Known before this work: `tests/gui/test_phase14_lectern_polish.py::test_ruler_check_matches_the_canvas`
fails on untouched `main` in this environment.
