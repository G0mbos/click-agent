"""Tests für Regel D3 in `.claude/hooks/guard.py` (Spezifikation: docs/HARNESS-REGELN.md,
Abschnitt „D3 (2026-12-08): Doku nur durch `doku`“ und Tabelle „Regeln für Dateizugriffe“).

Versionierte Doku (`docs/**`, `CLAUDE.md` und `README.md` im Projektwurzelverzeichnis) schreibt
nur der Subagent `doku`. Seit 2026-12-21 ohne Rückfrage im Dialog: Für `doku` ist der
Schreibzugriff erlaubt (allow, keine Ausgabe), für alle anderen bleibt es bei deny D3.
Alle anderen Regeln für Dateizugriffe bleiben unverändert.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from guard import Decision, decide
from hypothesis import given
from hypothesis import strategies as st

GUARD_SCRIPT = Path(__file__).resolve().parents[2] / ".claude" / "hooks" / "guard.py"

# decide() ist rein: Das Projektverzeichnis muss nicht existieren.
PROJECT = Path(Path.cwd().anchor) / "proj" / "click-agent"
FEATURE = "feat/doku-agent"
ON_WINDOWS = sys.platform == "win32"

DOKU = "doku"
NON_DOKU_AGENTS: tuple[str | None, ...] = (
    None,
    "",
    "developer",
    "test-writer",
    "verifier",
    "researcher",
)
ALL_AGENTS: tuple[str | None, ...] = (*NON_DOKU_AGENTS, DOKU)
WRITE_TOOLS = ("Edit", "Write", "NotebookEdit")

DOC_FILES = (
    "docs/PROTOKOLL.md",
    "docs/sub/x.md",
    "docs/ARBEITSWEISE.html",
    "CLAUDE.md",
    "README.md",
)

NOT_DOC_FILES = (
    "CLAUDE.local.md",
    ".claude/handoffs/x.md",
    "sandbox/README.md",
    "sandbox/CLAUDE.md",
    "docsx/a.md",
    "docs.md",
    "pyproject.toml",
)


def file_payload(
    path: str, *, tool: str = "Edit", agent: str | None = None, key: str = "file_path"
) -> dict[str, object]:
    payload: dict[str, object] = {
        "hook_event_name": "PreToolUse",
        "tool_name": tool,
        "tool_input": {key: path},
    }
    if agent is not None:
        payload["agent_type"] = agent
    return payload


def project_file(relative: str) -> str:
    return str(PROJECT.joinpath(*relative.split("/")))


def decide_file(
    relative: str, *, agent: str | None, tool: str = "Edit", key: str = "file_path"
) -> Decision:
    return decide(
        file_payload(project_file(relative), tool=tool, agent=agent, key=key),
        project_dir=PROJECT,
        current_branch=FEATURE,
    )


def decide_raw(path: str, *, agent: str | None, cwd: Path | None = None) -> Decision:
    payload = file_payload(path, agent=agent)
    if cwd is not None:
        payload["cwd"] = str(cwd)
    return decide(payload, project_dir=PROJECT, current_branch=FEATURE)


def assert_denied(decision: Decision, rule: str) -> None:
    assert decision.action == "deny", decision.reason
    assert decision.rule == rule
    assert decision.reason.strip()
    assert rule in decision.reason


def assert_denied_d3(decision: Decision) -> None:
    assert_denied(decision, "D3")
    assert "doku" in decision.reason
    assert "an `doku` delegieren" in decision.reason


def assert_allowed(decision: Decision) -> None:
    assert decision.action == "allow", decision.reason
    assert decision.rule is None


def tool_variants() -> list[tuple[str, str]]:
    """(tool, key): Edit/Write mit file_path, NotebookEdit mit file_path oder notebook_path."""
    return [
        ("Edit", "file_path"),
        ("Write", "file_path"),
        ("NotebookEdit", "file_path"),
        ("NotebookEdit", "notebook_path"),
    ]


# ---------------------------------------------------------------------------
# doku schreibt versionierte Doku ohne Rückfrage (allow, Stand 2026-12-21)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("tool", "key"), tool_variants())
@pytest.mark.parametrize("relative", DOC_FILES)
def test_doku_agent_may_write_versioned_docs_without_confirmation(
    relative: str, tool: str, key: str
) -> None:
    assert_allowed(decide_file(relative, agent=DOKU, tool=tool, key=key))


@pytest.mark.parametrize("relative", ["docs/X.md", "CLAUDE.md", "README.md"])
def test_doku_agent_write_on_docs_claude_md_and_readme_is_allowed(relative: str) -> None:
    decision = decide_file(relative, agent=DOKU, tool="Write")
    assert decision.action == "allow", decision.reason
    assert decision.rule is None


# ---------------------------------------------------------------------------
# alle anderen: deny D3
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("tool", "key"), tool_variants())
@pytest.mark.parametrize("agent", NON_DOKU_AGENTS)
@pytest.mark.parametrize("relative", DOC_FILES)
def test_versioned_docs_are_denied_d3_for_everyone_except_doku(
    relative: str, agent: str | None, tool: str, key: str
) -> None:
    assert_denied_d3(decide_file(relative, agent=agent, tool=tool, key=key))


def test_main_agent_without_agent_type_key_is_denied_d3() -> None:
    payload: dict[str, object] = {
        "hook_event_name": "PreToolUse",
        "tool_name": "Write",
        "tool_input": {"file_path": project_file("docs/PROTOKOLL.md")},
    }
    assert "agent_type" not in payload
    assert_denied_d3(decide(payload, project_dir=PROJECT, current_branch=FEATURE))


@pytest.mark.parametrize("agent", ["Doku", "doku-agent", " doku", "dokumentation"])
def test_only_exact_agent_name_doku_is_allowed_others_are_denied_d3(agent: str) -> None:
    assert_denied_d3(decide_file("docs/PROTOKOLL.md", agent=agent))


# ---------------------------------------------------------------------------
# Pfadvarianten
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "path_parts",
    [
        ("src", "..", "docs", "a.md"),
        ("docs", "sub", "..", "a.md"),
        ("docs", "..", "CLAUDE.md"),
        ("sandbox", "..", "README.md"),
        ("docsx", "..", "docs", "PROTOKOLL.md"),
    ],
)
def test_parent_segments_are_resolved_before_d3(path_parts: tuple[str, ...]) -> None:
    sneaky = str(PROJECT.joinpath(*path_parts))
    assert_denied_d3(decide_raw(sneaky, agent="developer"))


def test_parent_segments_from_docs_into_src_follow_src_rule_for_doku() -> None:
    sneaky = str(PROJECT / "docs" / ".." / "src" / "click_agent" / "x.py")
    assert_denied(decide_raw(sneaky, agent=DOKU), "D2")


@pytest.mark.parametrize(
    ("relative_path", "cwd_parts"),
    [
        (str(Path("docs") / "a.md"), ()),
        ("README.md", ()),
        ("CLAUDE.md", ()),
        ("a.md", ("docs",)),
        (str(Path("..") / "CLAUDE.md"), ("docs",)),
        (str(Path("..") / "docs" / "a.md"), ("src",)),
    ],
)
def test_relative_path_is_resolved_against_payload_cwd_for_d3(
    relative_path: str, cwd_parts: tuple[str, ...]
) -> None:
    cwd = PROJECT.joinpath(*cwd_parts)
    assert_denied_d3(decide_raw(relative_path, agent=None, cwd=cwd))


def test_relative_path_without_cwd_is_resolved_against_project_dir_for_d3() -> None:
    assert_denied_d3(decide_raw(str(Path("docs") / "PROTOKOLL.md"), agent="verifier"))


def test_relative_readme_from_subdirectory_cwd_is_not_the_root_readme() -> None:
    # cwd = sandbox/: "README.md" ist sandbox/README.md, nicht die versionierte Doku.
    assert_allowed(decide_raw("README.md", agent=None, cwd=PROJECT / "sandbox"))


def test_relative_doku_path_is_allowed_for_doku() -> None:
    assert_allowed(decide_raw(str(Path("docs") / "a.md"), agent=DOKU, cwd=PROJECT))


@pytest.mark.skipif(not ON_WINDOWS, reason="Backslash-Pfade und Groß-/Kleinschreibung: Windows")
@pytest.mark.parametrize("suffix", ["\\DOCS\\Protokoll.md", "\\claude.md", "\\Readme.MD"])
def test_windows_backslash_path_with_different_case_is_d3(suffix: str) -> None:
    path = str(PROJECT).upper().replace("/", "\\") + suffix
    assert_denied_d3(decide_raw(path, agent="developer"))


@pytest.mark.skipif(not ON_WINDOWS, reason="Backslash-Pfade und Groß-/Kleinschreibung: Windows")
def test_windows_relative_backslash_path_is_d3() -> None:
    assert_denied_d3(decide_raw("Docs\\Sub\\X.md", agent=None, cwd=PROJECT))


@pytest.mark.skipif(not ON_WINDOWS, reason="Backslash-Pfade und Groß-/Kleinschreibung: Windows")
def test_windows_different_case_is_allowed_for_doku() -> None:
    path = str(PROJECT).replace("/", "\\") + "\\DOCS\\Protokoll.md"
    assert_allowed(decide_raw(path, agent=DOKU))


# ---------------------------------------------------------------------------
# nicht betroffen
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("tool", WRITE_TOOLS)
@pytest.mark.parametrize("agent", ALL_AGENTS)
@pytest.mark.parametrize("relative", NOT_DOC_FILES)
def test_files_that_only_look_like_docs_are_allowed_for_everyone(
    relative: str, agent: str | None, tool: str
) -> None:
    assert_allowed(decide_file(relative, agent=agent, tool=tool))


@pytest.mark.parametrize("agent", ALL_AGENTS)
def test_docs_outside_the_project_are_allowed(agent: str | None) -> None:
    outside = [
        PROJECT.parent / "anderes-projekt" / "docs" / "PROTOKOLL.md",
        PROJECT.parent / "anderes-projekt" / "CLAUDE.md",
        PROJECT.parent / "anderes-projekt" / "README.md",
        PROJECT.parent / (PROJECT.name + "-kopie") / "docs" / "a.md",
        PROJECT.parent / "CLAUDE.md",
        Path(PROJECT.anchor) / "tmp" / "docs" / "a.md",
    ]
    for path in outside:
        assert_allowed(decide_raw(str(path), agent=agent))


@pytest.mark.parametrize(
    ("agent", "action", "rule"),
    [
        (DOKU, "deny", "D2"),
        (None, "deny", "D1"),
        ("", "deny", "D1"),
        ("developer", "allow", None),
        ("test-writer", "allow", None),
        ("verifier", "deny", "D2"),
    ],
)
def test_docs_folder_inside_src_follows_the_src_rule(
    agent: str | None, action: str, rule: str | None
) -> None:
    decision = decide_file("src/docs/a.md", agent=agent)
    assert decision.action == action
    assert decision.rule == rule


# ---------------------------------------------------------------------------
# doku außerhalb der Doku: bestehende Regeln unverändert
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("tool", ["Edit", "Write"])
@pytest.mark.parametrize(
    "relative",
    [
        "src/click_agent/loop.py",
        "tests/test_x.py",
        "tests/docs/a.md",
        "scripts/check_doku.py",
        ".claude/hooks/guard.py",
    ],
)
def test_doku_agent_may_not_write_code_tests_or_guards(relative: str, tool: str) -> None:
    assert_denied(decide_file(relative, agent=DOKU, tool=tool), "D2")


@pytest.mark.parametrize(
    "relative",
    [
        ".claude/agents/x.md",
        ".claude/agents/doku.md",
        ".claude/rules/code.md",
        ".claude/settings.json",
    ],
)
def test_doku_agent_needs_confirmation_for_protected_config(relative: str) -> None:
    decision = decide_file(relative, agent=DOKU)
    assert decision.action == "ask"
    assert decision.rule == "C1"
    assert "C1" in decision.reason


def test_doku_agent_may_write_other_project_files() -> None:
    assert_allowed(decide_file("pyproject.toml", agent=DOKU))


# ---------------------------------------------------------------------------
# Property-based
# ---------------------------------------------------------------------------

PATH_SEGMENT = st.text(
    alphabet=st.characters(whitelist_categories=("Lu", "Ll", "Nd"), whitelist_characters="_-"),
    min_size=1,
    max_size=12,
)


@given(
    segments=st.lists(PATH_SEGMENT, min_size=1, max_size=4),
    agent=st.sampled_from(NON_DOKU_AGENTS),
    tool=st.sampled_from(WRITE_TOOLS),
)
def test_property_nobody_but_doku_writes_under_docs(
    segments: list[str], agent: str | None, tool: str
) -> None:
    path = PROJECT.joinpath("docs", *segments)
    decision = decide(
        file_payload(str(path), tool=tool, agent=agent),
        project_dir=PROJECT,
        current_branch=FEATURE,
    )
    assert_denied_d3(decision)


@given(
    segments=st.lists(PATH_SEGMENT, min_size=1, max_size=4),
    tool=st.sampled_from(WRITE_TOOLS),
)
def test_property_doku_is_always_allowed_under_docs(segments: list[str], tool: str) -> None:
    path = PROJECT.joinpath("docs", *segments)
    decision = decide(
        file_payload(str(path), tool=tool, agent=DOKU),
        project_dir=PROJECT,
        current_branch=FEATURE,
    )
    assert_allowed(decision)


@given(
    doc=st.sampled_from(DOC_FILES),
    tool=st.sampled_from(WRITE_TOOLS),
)
def test_property_doku_is_allowed_for_every_doc_file(doc: str, tool: str) -> None:
    assert_allowed(decide_file(doc, agent=DOKU, tool=tool))


# ---------------------------------------------------------------------------
# main(): Integration über einen Subprozess
# ---------------------------------------------------------------------------


def run_guard(stdin: str, *, project_dir: Path) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if k != "CLAUDE_PROJECT_DIR"}
    env["CLAUDE_PROJECT_DIR"] = str(project_dir)
    return subprocess.run(  # noqa: S603  # sys.executable mit festem Skriptpfad
        [sys.executable, str(GUARD_SCRIPT)],
        input=stdin,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        cwd=project_dir,
        timeout=60,
        check=False,
    )


def hook_input(project: Path, target: str, *, agent: str | None) -> str:
    payload: dict[str, object] = {
        "session_id": "test",
        "cwd": str(project),
        "hook_event_name": "PreToolUse",
        "tool_name": "Write",
        "tool_input": {"file_path": target},
    }
    if agent is not None:
        payload["agent_type"] = agent
    return json.dumps(payload)


def read_log(project: Path) -> list[dict[str, object]]:
    log = project / ".claude" / "hook-log.jsonl"
    if not log.exists():
        return []
    entries: list[dict[str, object]] = []
    for line in log.read_text(encoding="utf-8").splitlines():
        if line.strip():
            entry = json.loads(line)
            assert isinstance(entry, dict)
            entries.append(entry)
    return entries


def test_main_denies_main_agent_doc_write_and_logs_d3(tmp_path: Path) -> None:
    target = str(tmp_path / "docs" / "PROTOKOLL.md")

    result = run_guard(hook_input(tmp_path, target, agent=None), project_dir=tmp_path)

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip(), "Hook hat nichts ausgegeben (allow statt deny)"
    output = json.loads(result.stdout)
    assert isinstance(output, dict)
    specific = output["hookSpecificOutput"]
    assert isinstance(specific, dict)
    assert specific["permissionDecision"] == "deny"
    reason = specific["permissionDecisionReason"]
    assert isinstance(reason, str)
    assert "D3" in reason
    entries = read_log(tmp_path)
    assert len(entries) == 1
    assert entries[0]["rule"] == "D3"
    assert entries[0]["action"] == "deny"


@pytest.mark.parametrize("relative", ["docs/PROTOKOLL.md", "CLAUDE.md", "README.md"])
def test_main_allows_doku_doc_write_silently(tmp_path: Path, relative: str) -> None:
    target = str(tmp_path.joinpath(*relative.split("/")))

    result = run_guard(hook_input(tmp_path, target, agent=DOKU), project_dir=tmp_path)

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "", "Hook hat etwas ausgegeben (ask/deny statt allow)"
    assert read_log(tmp_path) == []


@pytest.mark.parametrize("agent", ["developer", "Doku"])
def test_main_denies_non_doku_subagent_doc_write_and_logs_d3(tmp_path: Path, agent: str) -> None:
    target = str(tmp_path / "docs" / "PROTOKOLL.md")

    result = run_guard(hook_input(tmp_path, target, agent=agent), project_dir=tmp_path)

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip(), "Hook hat nichts ausgegeben (allow statt deny)"
    output = json.loads(result.stdout)
    assert isinstance(output, dict)
    specific = output["hookSpecificOutput"]
    assert isinstance(specific, dict)
    assert specific["permissionDecision"] == "deny"
    reason = specific["permissionDecisionReason"]
    assert isinstance(reason, str)
    assert "D3" in reason
    assert "an `doku` delegieren" in reason
    entries = read_log(tmp_path)
    assert len(entries) == 1
    assert entries[0]["rule"] == "D3"
    assert entries[0]["action"] == "deny"
