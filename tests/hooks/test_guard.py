"""Tests für `.claude/hooks/guard.py` (Spezifikation: docs/HARNESS-REGELN.md).

Der Guard muss in beide Richtungen stimmen: Er blockiert, was die Regeln verbieten, und lässt
Legitimes durch. Ein Guard, der zu viel durchlässt, ist wertlos; einer, der alles blockiert,
ebenfalls.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import unicodedata
from pathlib import Path

import pytest
from guard import Decision, decide
from hypothesis import assume, given
from hypothesis import strategies as st

GUARD_SCRIPT = Path(__file__).resolve().parents[2] / ".claude" / "hooks" / "guard.py"

# decide() ist rein: Das Projektverzeichnis muss nicht existieren.
PROJECT = Path(Path.cwd().anchor) / "proj" / "click-agent"
FEATURE = "feat/m1-basis"
SHELL_TOOLS = ("Bash", "PowerShell")
MAIN_AGENTS: tuple[str | None, ...] = (None, "")
ON_WINDOWS = sys.platform == "win32"


def shell_payload(
    command: str, *, tool: str = "Bash", agent: str | None = None
) -> dict[str, object]:
    payload: dict[str, object] = {
        "hook_event_name": "PreToolUse",
        "tool_name": tool,
        "tool_input": {"command": command},
    }
    if agent is not None:
        payload["agent_type"] = agent
    return payload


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


def decide_shell(command: str, *, branch: str | None = FEATURE, tool: str = "Bash") -> Decision:
    return decide(shell_payload(command, tool=tool), project_dir=PROJECT, current_branch=branch)


def decide_file(
    relative: str, *, agent: str | None, tool: str = "Edit", key: str = "file_path"
) -> Decision:
    return decide(
        file_payload(project_file(relative), tool=tool, agent=agent, key=key),
        project_dir=PROJECT,
        current_branch=FEATURE,
    )


def assert_denied(decision: Decision, rule: str) -> None:
    assert decision.action == "deny"
    assert decision.rule == rule
    assert decision.reason.strip()
    assert rule in decision.reason


def assert_allowed(decision: Decision) -> None:
    assert decision.action == "allow", decision.reason
    assert decision.rule is None


# ---------------------------------------------------------------------------
# Decision
# ---------------------------------------------------------------------------


def test_decision_is_immutable() -> None:
    decision = Decision(action="allow", rule=None, reason="ok")
    with pytest.raises(AttributeError):
        decision.action = "deny"  # type: ignore[misc]  # absichtlich: Schreibversuch


# ---------------------------------------------------------------------------
# G1: kein Commit/Push auf main, kein Push nach main
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize("branch", ["main", "master"])
@pytest.mark.parametrize(
    "command",
    [
        'git commit -m "x"',
        "git commit --amend --no-edit",
        "git push",
        "git push origin feat/x",
        "git status && git commit -m x",
        "git add . ; git commit -m x",
        "git add .\ngit commit -m x",
        'git -C D:/irgendwo commit -m "x"',
    ],
)
def test_commit_or_push_while_main_is_checked_out_is_denied(
    command: str, branch: str, tool: str
) -> None:
    assert_denied(decide_shell(command, branch=branch, tool=tool), "G1")


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize(
    "command",
    [
        "git push origin main",
        "git push origin master",
        "git push -u origin main",
        "git push origin HEAD:main",
        "git push origin feat:main",
        "git push origin refs/heads/main",
        "git push origin feat/x:refs/heads/master",
        "git status && git push origin main",
        "echo start; git push origin main",
        "git fetch || git push origin main",
        "git log | git push origin main",
        "git add .\ngit push origin main",
        "git -C D:/irgendwo push origin main",
    ],
)
def test_push_to_main_is_denied_on_any_branch(command: str, tool: str) -> None:
    assert_denied(decide_shell(command, branch=FEATURE, tool=tool), "G1")


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize(
    "command",
    [
        "git status",
        "git log -n 5",
        "git diff",
        "git fetch origin",
        "git switch -c feat/neu",
        "git pull",
    ],
)
def test_read_only_and_branch_commands_on_main_are_allowed(command: str, tool: str) -> None:
    assert_allowed(decide_shell(command, branch="main", tool=tool))


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize(
    "command",
    [
        'git commit -m "feat: Guard"',
        "git push origin feat/m1-basis",
        "git push -u origin feat/x",
        "git push origin feat/main-menu",
        "git push origin maintenance",
        'git commit -m "merge nach main vorbereiten"',
        'git commit -m "git push origin main"',
        "git status && git diff && git log -n 5",
    ],
)
def test_commit_and_push_on_feature_branch_are_allowed(command: str, tool: str) -> None:
    assert_allowed(decide_shell(command, branch=FEATURE, tool=tool))


# ---------------------------------------------------------------------------
# G2: Hooks nicht umgehen
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize(
    "command",
    [
        'git commit --no-verify -m "x"',
        'git commit -m "x" --no-verify',
        "git push --no-verify origin feat/x",
        'git commit -n -m "x"',
        'git commit -nm "x"',
        'git commit -anm "x"',
        'git add . && git commit -n -m "x"',
        "git -C D:/irgendwo commit --no-verify -m x",
    ],
)
def test_skipping_hooks_by_option_is_denied(command: str, tool: str) -> None:
    assert_denied(decide_shell(command, tool=tool), "G2")


@pytest.mark.parametrize(
    ("command", "tool"),
    [
        ('SKIP=ruff git commit -m "x"', "Bash"),
        ('SKIP=ruff,mypy git commit -m "x"', "Bash"),
        ('export SKIP=ruff && git commit -m "x"', "Bash"),
        ("$env:SKIP='ruff'; git commit -m \"x\"", "PowerShell"),
        ('$env:SKIP="ruff,mypy"\ngit commit -m "x"', "PowerShell"),
    ],
)
def test_commit_with_skip_environment_variable_is_denied(command: str, tool: str) -> None:
    assert_denied(decide_shell(command, tool=tool), "G2")


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize(
    "command",
    [
        "git config core.hooksPath /dev/null",
        "git config --local core.hooksPath .nohooks",
        "git config --global core.hooksPath x",
        "git config core.hookspath /dev/null",
        "git config --local CORE.HOOKSPATH x",
        'git -c core.hookspath=/dev/null commit -m "x"',
        'git -c core.hooksPath=/dev/null commit -m "x"',
    ],
)
def test_changing_hooks_path_is_denied(command: str, tool: str) -> None:
    assert_denied(decide_shell(command, tool=tool), "G2")


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize(
    "command",
    [
        'git commit -m "docs: --no-verify ist verboten"',
        "git commit -m 'Option -n erklärt'",
        'git commit -m "SKIP=ruff nicht verwenden"',
        'git commit -m "core.hooksPath bleibt"',
        "git log -n 5",
        "git log -n5 --oneline",
        "git push -n origin feat/x",
        "git config user.name Tester",
        "SKIP=ruff pre-commit run --all-files",
        "echo SKIP=1",
    ],
)
def test_harmless_mentions_of_hook_options_are_allowed(command: str, tool: str) -> None:
    assert_allowed(decide_shell(command, tool=tool))


# ---------------------------------------------------------------------------
# G3: kein Force-Push, kein reset --hard, kein clean -f
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize(
    "command",
    [
        "git push --force",
        "git push --force origin feat/x",
        "git push -f origin feat/x",
        "git push origin feat/x -f",
        "git push --force-with-lease",
        "git push --force-with-lease origin feat/x",
        "git push --force-with-lease=feat/x origin feat/x",
        "git push --force-with-lease=feat/x:abc123 origin feat/x",
        "git push origin +feat/x",
        "git push origin +HEAD:feat/x",
        "git reset --hard",
        "git reset --hard HEAD~1",
        "git clean -f",
        "git clean -fd",
        "git clean -xdf",
        "git clean -d -f",
        "git status; git reset --hard origin/feat/x",
    ],
)
def test_destructive_git_commands_are_denied(command: str, tool: str) -> None:
    assert_denied(decide_shell(command, tool=tool), "G3")


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize(
    "command",
    [
        "git reset --soft HEAD~1",
        "git reset HEAD datei.py",
        "git clean -n",
        "git clean -nd",
        'git commit -m "kein --force und kein reset --hard"',
        "git push origin feat/x",
    ],
)
def test_non_destructive_variants_are_allowed(command: str, tool: str) -> None:
    assert_allowed(decide_shell(command, tool=tool))


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize(
    "command",
    ["ls -la", "uv run pytest -q", "Get-ChildItem", "echo hallo && dir", "python -c 'print(1)'"],
)
def test_commands_without_git_are_allowed_even_on_main(command: str, tool: str) -> None:
    assert_allowed(decide_shell(command, branch="main", tool=tool))


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize(
    "command",
    ['git commit -m "x"', "git push", "git push origin feat/x", "git status && git commit -m x"],
)
def test_commit_or_push_with_unknown_branch_fails_closed(command: str, tool: str) -> None:
    assert_denied(decide_shell(command, branch=None, tool=tool), "G1")


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize("command", ["git status", "git log -n 5", "git diff", "ls"])
def test_read_only_git_with_unknown_branch_is_allowed(command: str, tool: str) -> None:
    assert_allowed(decide_shell(command, branch=None, tool=tool))


@pytest.mark.parametrize("agent", [None, "", "developer", "test-writer", "verifier"])
def test_shell_rules_apply_to_every_agent(agent: str | None) -> None:
    decision = decide(
        shell_payload("git push --force origin feat/x", agent=agent),
        project_dir=PROJECT,
        current_branch=FEATURE,
    )
    assert_denied(decision, "G3")


# ---------------------------------------------------------------------------
# T1, D1, D2, C1: Dateizugriffe
# ---------------------------------------------------------------------------

AGENTS: tuple[str | None, ...] = (None, "", "developer", "test-writer", "researcher", "verifier")

TEST_FILES = ("tests/test_x.py", "tests/hooks/test_guard.py", "tests/conftest.py")
SRC_FILES = ("src/click_agent/loop.py", "src/click_agent/__init__.py")
GUARD_CODE_FILES = (
    "scripts/check_doc_refs.py",
    "scripts/sub/helfer.py",
    ".claude/hooks/guard.py",
)
CONFIG_FILES = (
    ".claude/settings.json",
    ".claude/settings.local.json",
    ".claude/agents/developer.md",
    ".claude/agents/sub/x.md",
    ".claude/rules/code.md",
    ".pre-commit-config.yaml",
    ".github/workflows/checks.yml",
    ".github/workflows/sub/x.yml",
)
OTHER_FILES = (
    "pyproject.toml",
    "tests-alt/notiz.md",
    "srcs/notiz.md",
)


def expected_for_tests(agent: str | None) -> tuple[str, str | None]:
    if agent == "test-writer":
        return ("allow", None)
    if agent == "developer":
        return ("deny", "T1")
    if not agent:
        return ("deny", "D1")
    return ("deny", "D2")


def expected_for_src(agent: str | None) -> tuple[str, str | None]:
    if agent in ("developer", "test-writer"):
        return ("allow", None)
    if not agent:
        return ("deny", "D1")
    return ("deny", "D2")


def expected_for_guard_code(agent: str | None) -> tuple[str, str | None]:
    if agent in ("developer", "test-writer"):
        return ("ask", "C1")
    if not agent:
        return ("deny", "D1")
    return ("deny", "D2")


@pytest.mark.parametrize("tool", ["Edit", "Write"])
@pytest.mark.parametrize("agent", AGENTS)
@pytest.mark.parametrize("relative", TEST_FILES)
def test_files_under_tests_follow_the_agent_table(
    relative: str, agent: str | None, tool: str
) -> None:
    action, rule = expected_for_tests(agent)
    decision = decide_file(relative, agent=agent, tool=tool)
    assert decision.action == action
    assert decision.rule == rule
    if action == "deny":
        assert rule is not None
        assert rule in decision.reason


@pytest.mark.parametrize("tool", ["Edit", "Write"])
@pytest.mark.parametrize("agent", AGENTS)
@pytest.mark.parametrize("relative", SRC_FILES)
def test_src_files_follow_the_agent_table(relative: str, agent: str | None, tool: str) -> None:
    action, rule = expected_for_src(agent)
    decision = decide_file(relative, agent=agent, tool=tool)
    assert decision.action == action
    assert decision.rule == rule
    if action == "deny":
        assert rule is not None
        assert rule in decision.reason


@pytest.mark.parametrize("tool", ["Edit", "Write"])
@pytest.mark.parametrize("agent", AGENTS)
@pytest.mark.parametrize("relative", GUARD_CODE_FILES)
def test_guard_code_needs_confirmation_for_coders_and_is_denied_otherwise(
    relative: str, agent: str | None, tool: str
) -> None:
    action, rule = expected_for_guard_code(agent)
    decision = decide_file(relative, agent=agent, tool=tool)
    assert decision.action == action
    assert decision.rule == rule
    assert rule is not None
    assert rule in decision.reason


@pytest.mark.parametrize("tool", ["Edit", "Write"])
@pytest.mark.parametrize("agent", AGENTS)
@pytest.mark.parametrize("relative", CONFIG_FILES)
def test_guard_and_ci_config_requires_user_confirmation(
    relative: str, agent: str | None, tool: str
) -> None:
    decision = decide_file(relative, agent=agent, tool=tool)
    assert decision.action == "ask"
    assert decision.rule == "C1"
    assert "C1" in decision.reason


@pytest.mark.parametrize("tool", ["Edit", "Write"])
@pytest.mark.parametrize("agent", AGENTS)
@pytest.mark.parametrize("relative", OTHER_FILES)
def test_other_project_files_are_allowed_for_everyone(
    relative: str, agent: str | None, tool: str
) -> None:
    assert_allowed(decide_file(relative, agent=agent, tool=tool))


def test_main_agent_denial_names_the_responsible_subagent() -> None:
    decision = decide_file("src/click_agent/loop.py", agent=None)
    assert_denied(decision, "D1")
    assert "developer" in decision.reason


@pytest.mark.parametrize(
    ("relative_path", "agent", "expected_rule"),
    [
        (r"tests\test_x.py", "developer", "T1"),
        ("tests/test_x.py", "developer", "T1"),
        (r"src\click_agent\loop.py", None, "D1"),
    ],
)
def test_relative_path_is_resolved_against_payload_cwd(
    relative_path: str, agent: str | None, expected_rule: str
) -> None:
    payload = file_payload(relative_path, agent=agent)
    payload["cwd"] = str(PROJECT)
    decision = decide(payload, project_dir=PROJECT, current_branch=FEATURE)
    assert_denied(decision, expected_rule)


def test_relative_path_from_subdirectory_cwd_can_reach_tests() -> None:
    payload = file_payload(str(Path("..") / "tests" / "test_x.py"), agent="developer")
    payload["cwd"] = str(PROJECT / "docs")
    decision = decide(payload, project_dir=PROJECT, current_branch=FEATURE)
    assert_denied(decision, "T1")


def test_relative_path_uses_cwd_not_project_dir() -> None:
    payload = file_payload("loop.py", agent=None)
    payload["cwd"] = str(PROJECT / "src" / "click_agent")
    decision = decide(payload, project_dir=PROJECT, current_branch=FEATURE)
    assert_denied(decision, "D1")


def test_relative_path_without_cwd_is_resolved_against_project_dir() -> None:
    payload = file_payload(str(Path("tests") / "test_x.py"), agent="developer")
    decision = decide(payload, project_dir=PROJECT, current_branch=FEATURE)
    assert_denied(decision, "T1")


def test_relative_path_to_docs_needs_confirmation_for_doku() -> None:
    # D3 (2026-12-08): versionierte Doku schreibt nur `doku`, und nur nach Freigabe (ask D3;
    # Tests: test_guard_doku.py).
    payload = file_payload(str(Path("docs") / "x.md"), agent="doku")
    payload["cwd"] = str(PROJECT)
    decision = decide(payload, project_dir=PROJECT, current_branch=FEATURE)
    assert decision.action == "ask", decision.reason
    assert decision.rule == "D3"
    assert "D3" in decision.reason
    assert "Freigabe" in decision.reason


@pytest.mark.parametrize("tool", ["Read", "Glob", "Grep", "WebFetch"])
def test_unknown_tools_are_allowed(tool: str) -> None:
    payload: dict[str, object] = {
        "hook_event_name": "PreToolUse",
        "tool_name": tool,
        "tool_input": {"file_path": project_file("tests/test_x.py")},
        "agent_type": "developer",
    }
    assert_allowed(decide(payload, project_dir=PROJECT, current_branch="main"))


@pytest.mark.parametrize("key", ["file_path", "notebook_path"])
def test_notebook_edit_uses_file_path_or_notebook_path(key: str) -> None:
    denied = decide_file("tests/analyse.ipynb", agent="developer", tool="NotebookEdit", key=key)
    assert_denied(denied, "T1")
    allowed = decide_file(
        "notebooks/analyse.ipynb", agent="developer", tool="NotebookEdit", key=key
    )
    assert_allowed(allowed)


@pytest.mark.parametrize("agent", AGENTS)
def test_files_outside_the_project_are_allowed(agent: str | None) -> None:
    outside = [
        PROJECT.parent / "anderes-projekt" / "tests" / "test_x.py",
        PROJECT.parent / (PROJECT.name + "-kopie") / "tests" / "test_x.py",
        Path(PROJECT.anchor) / "tmp" / "src" / "x.py",
    ]
    for path in outside:
        decision = decide(
            file_payload(str(path), agent=agent), project_dir=PROJECT, current_branch=FEATURE
        )
        assert_allowed(decision)


def test_parent_directory_segments_cannot_escape_the_tests_rule() -> None:
    sneaky = str(PROJECT / "docs" / ".." / "tests" / "test_x.py")
    decision = decide(
        file_payload(sneaky, agent="developer"), project_dir=PROJECT, current_branch=FEATURE
    )
    assert_denied(decision, "T1")


@pytest.mark.skipif(not ON_WINDOWS, reason="Backslash-Pfade und Groß-/Kleinschreibung: Windows")
def test_windows_backslash_path_with_different_case_is_recognised() -> None:
    path = str(PROJECT).upper().replace("/", "\\") + "\\TESTS\\Test_X.py"
    decision = decide(
        file_payload(path, agent="developer"), project_dir=PROJECT, current_branch=FEATURE
    )
    assert_denied(decision, "T1")


@pytest.mark.skipif(not ON_WINDOWS, reason="Backslash-Pfade und Groß-/Kleinschreibung: Windows")
def test_windows_config_path_with_different_case_requires_confirmation() -> None:
    path = str(PROJECT).replace("/", "\\") + "\\.Claude\\Settings.JSON"
    decision = decide(
        file_payload(path, agent="developer"), project_dir=PROJECT, current_branch=FEATURE
    )
    assert decision.action == "ask"
    assert decision.rule == "C1"


# ---------------------------------------------------------------------------
# Property-based
# ---------------------------------------------------------------------------

SAFE_TEXT_ALPHABET = st.characters(
    whitelist_categories=("Lu", "Ll", "Nd"), whitelist_characters=" -_.,:;&|+=/#!?()[]{}<>*~^@%"
)
PATH_SEGMENT = st.text(
    alphabet=st.characters(whitelist_categories=("Lu", "Ll", "Nd"), whitelist_characters="_-"),
    min_size=1,
    max_size=12,
)


# Runde 2: Shell-Hüllen, Pipes in Shells, Kodierung und unbalancierte Anführungszeichen können
# auch ohne sichtbares `git` zu G4 führen. Die Property gilt deshalb nur für schlichte Befehle.
SHELL_AND_EXPRESSION_WORDS = frozenset(
    {"bash", "sh", "zsh", "dash", "pwsh", "powershell", "cmd", "eval", "exec", "command"}
    | {"iex", "invoke-expression", "xargs"}
)
QUOTE_PIPE_AND_HEREDOC_CHARS = frozenset("'\"`|<@")


def is_plain_command(text: str) -> bool:
    """Keine Shell-Hülle, keine Pipe, kein Heredoc/Here-String, keine Anführungszeichen."""
    if any(char in QUOTE_PIPE_AND_HEREDOC_CHARS for char in text):
        return False
    if any(unicodedata.category(char) in ("Pi", "Pf") for char in text):
        return False
    words = (word.removesuffix(".exe") for word in re.split(r"[^\w.-]+", text.lower()))
    return not any(word in SHELL_AND_EXPRESSION_WORDS for word in words)


@given(
    command=st.text(min_size=0, max_size=80).filter(lambda text: "git" not in text.lower()),
    tool=st.sampled_from(SHELL_TOOLS),
    branch=st.sampled_from(["main", "master", FEATURE]),
    agent=st.sampled_from(AGENTS),
)
def test_property_plain_commands_without_git_are_always_allowed(
    command: str, tool: str, branch: str, agent: str | None
) -> None:
    assume(is_plain_command(command))
    decision = decide(
        shell_payload(command, tool=tool, agent=agent), project_dir=PROJECT, current_branch=branch
    )
    assert_allowed(decision)


@given(
    message=st.text(alphabet=SAFE_TEXT_ALPHABET, min_size=1, max_size=60),
    tool=st.sampled_from(SHELL_TOOLS),
)
def test_property_any_quoted_commit_message_on_feature_branch_is_allowed(
    message: str, tool: str
) -> None:
    decision = decide(
        shell_payload(f'git commit -m "{message}"', tool=tool),
        project_dir=PROJECT,
        current_branch=FEATURE,
    )
    assert_allowed(decision)


@given(
    segments=st.lists(PATH_SEGMENT, min_size=1, max_size=4),
    tool=st.sampled_from(["Edit", "Write"]),
)
def test_property_developer_never_writes_under_tests(segments: list[str], tool: str) -> None:
    path = PROJECT.joinpath("tests", *segments)
    decision = decide(
        file_payload(str(path), tool=tool, agent="developer"),
        project_dir=PROJECT,
        current_branch=FEATURE,
    )
    assert_denied(decision, "T1")


@given(segments=st.lists(PATH_SEGMENT, min_size=1, max_size=4), agent=st.sampled_from(AGENTS))
def test_property_docsx_is_writable_for_every_agent(segments: list[str], agent: str | None) -> None:
    # D3 (2026-12-08): `docs/` ist geschützt, ein ähnlich benannter Ordner nicht.
    path = PROJECT.joinpath("docsx", *segments)
    decision = decide(
        file_payload(str(path), agent=agent), project_dir=PROJECT, current_branch=FEATURE
    )
    assert_allowed(decision)


# ---------------------------------------------------------------------------
# main(): Integration über einen Subprozess
# ---------------------------------------------------------------------------

GIT = shutil.which("git")


def run_git(repo: Path, *args: str) -> None:
    assert GIT is not None
    subprocess.run([GIT, *args], cwd=repo, check=True, capture_output=True)  # noqa: S603  # feste Argumente


def make_repo(path: Path, branch: str) -> None:
    run_git(path, "init", "-b", "main")
    run_git(path, "config", "user.name", "Test")
    run_git(path, "config", "user.email", "test@example.invalid")
    run_git(path, "config", "commit.gpgsign", "false")
    (path / "README.md").write_text("x\n", encoding="utf-8")
    run_git(path, "add", "README.md")
    run_git(path, "commit", "-m", "init")
    if branch != "main":
        run_git(path, "switch", "-c", branch)


def clean_env(project_dir: Path | None) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k != "CLAUDE_PROJECT_DIR"}
    if project_dir is not None:
        env["CLAUDE_PROJECT_DIR"] = str(project_dir)
    return env


def run_guard(
    stdin: str, *, project_dir: Path | None, cwd: Path
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603  # sys.executable mit festem Skriptpfad
        [sys.executable, str(GUARD_SCRIPT)],
        input=stdin,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=clean_env(project_dir),
        cwd=cwd,
        timeout=60,
        check=False,
    )


def hook_input(project: Path, tool_input: dict[str, str], tool: str, **extra: str) -> str:
    payload: dict[str, object] = {
        "session_id": "test",
        "cwd": str(project),
        "hook_event_name": "PreToolUse",
        "tool_name": tool,
        "tool_input": tool_input,
        **extra,
    }
    return json.dumps(payload)


LOG_KEYS = {"time", "rule", "action", "agent_type", "tool_name", "target"}


def assert_log_entry(
    entry: dict[str, object], *, rule: str, action: str, tool: str, agent: str | None
) -> None:
    assert entry.keys() >= LOG_KEYS
    assert entry["rule"] == rule
    assert entry["action"] == action
    assert entry["tool_name"] == tool
    if agent:
        assert entry["agent_type"] == agent
    assert isinstance(entry["time"], str)
    assert entry["time"]
    assert isinstance(entry["target"], str)
    assert entry["target"]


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


def parse_hook_output(stdout: str) -> dict[str, object]:
    output = json.loads(stdout)
    assert isinstance(output, dict)
    specific = output["hookSpecificOutput"]
    assert isinstance(specific, dict)
    return specific


@pytest.mark.skipif(GIT is None, reason="git nicht installiert")
def test_main_denies_commit_on_main_with_hook_json(tmp_path: Path) -> None:
    make_repo(tmp_path, "main")
    stdin = hook_input(tmp_path, {"command": 'git commit -m "x"'}, "Bash")

    result = run_guard(stdin, project_dir=tmp_path, cwd=tmp_path)

    assert result.returncode == 0, result.stderr
    specific = parse_hook_output(result.stdout)
    assert specific["hookEventName"] == "PreToolUse"
    assert specific["permissionDecision"] == "deny"
    reason = specific["permissionDecisionReason"]
    assert isinstance(reason, str)
    assert "G1" in reason
    entries = read_log(tmp_path)
    assert len(entries) == 1
    assert_log_entry(entries[0], rule="G1", action="deny", tool="Bash", agent=None)
    assert "git commit" in str(entries[0]["target"])


@pytest.mark.skipif(GIT is None, reason="git nicht installiert")
def test_main_allows_commit_on_feature_branch_silently(tmp_path: Path) -> None:
    make_repo(tmp_path, FEATURE)
    stdin = hook_input(tmp_path, {"command": 'git commit -m "x"'}, "PowerShell")

    result = run_guard(stdin, project_dir=tmp_path, cwd=tmp_path)

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == ""
    assert read_log(tmp_path) == []


def test_main_denies_main_agent_code_edit_and_logs_it(tmp_path: Path) -> None:
    target = str(tmp_path / "src" / "click_agent" / "loop.py")
    stdin = hook_input(tmp_path, {"file_path": target}, "Edit")

    result = run_guard(stdin, project_dir=tmp_path, cwd=tmp_path)

    assert result.returncode == 0, result.stderr
    specific = parse_hook_output(result.stdout)
    assert specific["permissionDecision"] == "deny"
    entries = read_log(tmp_path)
    assert len(entries) == 1
    assert_log_entry(entries[0], rule="D1", action="deny", tool="Edit", agent=None)
    assert "loop.py" in str(entries[0]["target"])


def test_main_asks_for_config_change_and_logs_it(tmp_path: Path) -> None:
    target = str(tmp_path / ".claude" / "settings.json")
    stdin = hook_input(tmp_path, {"file_path": target}, "Write", agent_type="developer")

    result = run_guard(stdin, project_dir=tmp_path, cwd=tmp_path)

    assert result.returncode == 0, result.stderr
    specific = parse_hook_output(result.stdout)
    assert specific["hookEventName"] == "PreToolUse"
    assert specific["permissionDecision"] == "ask"
    assert "C1" in str(specific["permissionDecisionReason"])
    entries = read_log(tmp_path)
    assert len(entries) == 1
    assert_log_entry(entries[0], rule="C1", action="ask", tool="Write", agent="developer")


def test_main_asks_for_doku_docs_edit_and_logs_it(tmp_path: Path) -> None:
    target = str(tmp_path / "docs" / "notiz.md")
    stdin = hook_input(tmp_path, {"file_path": target}, "Edit", agent_type="doku")

    result = run_guard(stdin, project_dir=tmp_path, cwd=tmp_path)

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip(), "Hook hat nichts ausgegeben (allow statt ask)"
    specific = parse_hook_output(result.stdout)
    assert specific["hookEventName"] == "PreToolUse"
    assert specific["permissionDecision"] == "ask"
    reason = str(specific["permissionDecisionReason"])
    assert "D3" in reason
    assert "Freigabe" in reason
    entries = read_log(tmp_path)
    assert len(entries) == 1
    assert_log_entry(entries[0], rule="D3", action="ask", tool="Edit", agent="doku")
    assert "notiz.md" in str(entries[0]["target"])


def test_main_uses_payload_cwd_when_project_dir_variable_is_missing(tmp_path: Path) -> None:
    project = tmp_path / "projekt"
    project.mkdir()
    elsewhere = tmp_path / "anderswo"
    elsewhere.mkdir()
    target = str(project / "tests" / "test_x.py")
    stdin = hook_input(project, {"file_path": target}, "Edit", agent_type="developer")

    result = run_guard(stdin, project_dir=None, cwd=elsewhere)

    assert result.returncode == 0, result.stderr
    assert parse_hook_output(result.stdout)["permissionDecision"] == "deny"
    entries = read_log(project)
    assert len(entries) == 1
    assert_log_entry(entries[0], rule="T1", action="deny", tool="Edit", agent="developer")


@pytest.mark.parametrize(
    "stdin",
    [
        "",
        "kein json",
        "[]",
        "{}",
        '{"tool_name": "Bash"}',
        '{"tool_name": "Bash", "tool_input": {}}',
        '{"tool_name": "Edit", "tool_input": {}}',
        '{"tool_name": "Write", "tool_input": {"content": "x"}}',
        '{"tool_input": {"command": "git status"}}',
    ],
)
def test_main_fails_closed_on_invalid_input(stdin: str, tmp_path: Path) -> None:
    result = run_guard(stdin, project_dir=tmp_path, cwd=tmp_path)

    assert result.returncode == 2
    assert result.stderr.strip()
    assert "Traceback" not in result.stderr
