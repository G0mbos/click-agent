"""Tests für Regel M1 von `.claude/hooks/guard.py` (Spezifikation: docs/HARNESS-REGELN.md).

M1: Ein Befehlsteil, der mutmut mit dem Unterbefehl `print-time-estimates` aufruft, wird
blockiert, weil mutmut 3.10.0 dabei die Zuordnung Test → Funktion in
`mutants/mutmut-stats.json` leert. Alle anderen mutmut-Unterbefehle und Text in
Anführungszeichen bleiben erlaubt. Die Regel gilt für alle Agenten und beide Shell-Tools.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from guard import Decision, decide
from hypothesis import given
from hypothesis import strategies as st

# decide() ist rein: Das Projektverzeichnis muss nicht existieren.
PROJECT = Path(Path.cwd().anchor) / "proj" / "click-agent"
FEATURE = "feat/x"
SHELL_TOOLS = ("Bash", "PowerShell")
# None = Hauptagent (agent_type fehlt), "" = Hauptagent (agent_type leer)
AGENTS: tuple[str | None, ...] = (None, "", "developer", "test-writer", "verifier", "researcher")


def decide_shell(
    command: str,
    *,
    tool: str = "Bash",
    agent: str | None = None,
    branch: str | None = FEATURE,
) -> Decision:
    payload: dict[str, object] = {
        "hook_event_name": "PreToolUse",
        "tool_name": tool,
        "tool_input": {"command": command},
    }
    if agent is not None:
        payload["agent_type"] = agent
    return decide(payload, project_dir=PROJECT, current_branch=branch)


def assert_denied_m1(decision: Decision) -> None:
    assert decision.action == "deny", f"erwartet deny M1, erhalten {decision}"
    assert decision.rule == "M1", f"erwartet M1, erhalten {decision}"
    assert "M1" in decision.reason


def assert_allowed(decision: Decision) -> None:
    assert decision.action == "allow", f"erwartet allow, erhalten {decision}"
    assert decision.rule is None


# ---------------------------------------------------------------------------
# deny: Aufrufe von `mutmut print-time-estimates`
# ---------------------------------------------------------------------------

# Formen, die in Bash und PowerShell gleich geschrieben werden
FORBIDDEN_BOTH: tuple[str, ...] = (
    "mutmut print-time-estimates",
    "uv run mutmut print-time-estimates",
    "python -m mutmut print-time-estimates",
    "uv run python -m mutmut print-time-estimates",
    "mutmut print-time-estimates click_agent.domain.task",
    ".venv/Scripts/mutmut.exe print-time-estimates",
    ".venv/Scripts/mutmut print-time-estimates",
    # Ketten: der verbotene Teil steht hinten bzw. vorne
    "cd x && mutmut print-time-estimates",
    "mutmut print-time-estimates; git status",
    "git status || uv run mutmut print-time-estimates",
    "uv run mutmut print-time-estimates | tail -n 5",
    "git status\nmutmut print-time-estimates",
)


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize("command", FORBIDDEN_BOTH)
def test_mutmut_print_time_estimates_is_denied(command: str, tool: str) -> None:
    assert_denied_m1(decide_shell(command, tool=tool))


@pytest.mark.parametrize(
    "command",
    [
        "/usr/local/bin/mutmut print-time-estimates",
        "./.venv/bin/mutmut print-time-estimates",
    ],
)
def test_mutmut_with_posix_path_is_denied_in_bash(command: str) -> None:
    assert_denied_m1(decide_shell(command, tool="Bash"))


@pytest.mark.parametrize(
    "command",
    [
        r".venv\Scripts\mutmut print-time-estimates",
        r".venv\Scripts\mutmut.exe print-time-estimates",
        r"cd D:\proj; .venv\Scripts\mutmut.exe print-time-estimates",
        r"D:\proj\.venv\Scripts\python.exe -m mutmut print-time-estimates",
    ],
)
def test_mutmut_with_windows_path_is_denied_in_powershell(command: str) -> None:
    assert_denied_m1(decide_shell(command, tool="PowerShell"))


@pytest.mark.parametrize(
    ("command", "tool"),
    [
        ('bash -c "mutmut print-time-estimates"', "Bash"),
        ("bash -c 'uv run mutmut print-time-estimates'", "Bash"),
        ("sh -c 'cd x && mutmut print-time-estimates'", "Bash"),
        ("eval 'mutmut print-time-estimates'", "Bash"),
        ('pwsh -Command "uv run mutmut print-time-estimates"', "PowerShell"),
        ("powershell -Command 'python -m mutmut print-time-estimates'", "PowerShell"),
        ("cmd /c mutmut print-time-estimates", "PowerShell"),
        ("Invoke-Expression 'mutmut print-time-estimates'", "PowerShell"),
        ('bash -c "mutmut print-time-estimates"', "PowerShell"),
    ],
)
def test_mutmut_print_time_estimates_in_nested_shell_is_denied(command: str, tool: str) -> None:
    assert_denied_m1(decide_shell(command, tool=tool))


# Festlegungen M1 (docs/HARNESS-REGELN.md, vom Nutzer bestätigt am 2026-12-06)

# (1) Optionen von uv bzw. python vor mutmut werden übersprungen
# (2) Interpreter python, python3, py, python.exe, mit und ohne Pfad
# (4) Programmname ohne Beachtung der Groß-/Kleinschreibung
FORBIDDEN_FESTLEGUNGEN_BOTH: tuple[str, ...] = (
    "uv run --frozen mutmut print-time-estimates",
    "uv run --no-sync mutmut print-time-estimates",
    "uv run --frozen python -m mutmut print-time-estimates",
    "python -X utf8 -m mutmut print-time-estimates",
    "uv run python -X utf8 -m mutmut print-time-estimates",
    "python3 -m mutmut print-time-estimates",
    "py -m mutmut print-time-estimates",
    "python.exe -m mutmut print-time-estimates",
    ".venv/Scripts/python.exe -m mutmut print-time-estimates",
    "/usr/bin/python3 -m mutmut print-time-estimates",
    "uv run python3 -m mutmut print-time-estimates",
    "MUTMUT print-time-estimates",
    "MutMut.exe print-time-estimates",
    "uv run Mutmut print-time-estimates",
    "Python -m mutmut print-time-estimates",
    "python -m MUTMUT print-time-estimates",
    ".venv/Scripts/MUTMUT.EXE print-time-estimates",
)


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize("command", FORBIDDEN_FESTLEGUNGEN_BOTH)
def test_m1_special_forms_are_denied(command: str, tool: str) -> None:
    assert_denied_m1(decide_shell(command, tool=tool))


@pytest.mark.parametrize(
    "command",
    [
        r"& .venv\Scripts\mutmut.exe print-time-estimates",
        r"& .venv\Scripts\python.exe -m mutmut print-time-estimates",
        r"& 'D:\proj\.venv\Scripts\mutmut.exe' print-time-estimates",
        r"py.exe -m mutmut print-time-estimates",
        r"D:\proj\.venv\Scripts\PYTHON.EXE -m mutmut print-time-estimates",
    ],
)
def test_m1_powershell_call_operator_and_windows_interpreters_are_denied(command: str) -> None:
    assert_denied_m1(decide_shell(command, tool="PowerShell"))


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize(
    "command",
    [
        # (4) Der Unterbefehl wird exakt geprüft.
        "mutmut Print-Time-Estimates",
        "mutmut PRINT-TIME-ESTIMATES",
        # (5) Nur der erste Unterbefehl zählt.
        "mutmut show print-time-estimates",
        "uv run mutmut show print-time-estimates",
        "mutmut tests-for-mutant print-time-estimates",
    ],
)
def test_m1_only_exact_first_subcommand_counts(command: str, tool: str) -> None:
    assert_allowed(decide_shell(command, tool=tool))


@pytest.mark.parametrize("agent", AGENTS)
def test_m1_applies_to_every_agent(agent: str | None) -> None:
    assert_denied_m1(decide_shell("uv run mutmut print-time-estimates", agent=agent))


@pytest.mark.parametrize("branch", [FEATURE, "main", None])
def test_m1_does_not_depend_on_branch(branch: str | None) -> None:
    assert_denied_m1(decide_shell("mutmut print-time-estimates", branch=branch))


def test_m1_reason_names_the_remedy() -> None:
    """Die Meldung nennt die Abhilfe: `mutants/` löschen und neu laufen lassen."""
    decision = decide_shell("mutmut print-time-estimates")
    assert_denied_m1(decision)
    assert "mutants" in decision.reason


# ---------------------------------------------------------------------------
# allow: andere mutmut-Unterbefehle und Text in Anführungszeichen
# ---------------------------------------------------------------------------

ALLOWED_BOTH: tuple[str, ...] = (
    "mutmut run",
    'uv run mutmut run --max-children 4 "click_agent.domain.task*"',
    "uv run mutmut run --max-children 4 'click_agent.domain.task*'",
    "mutmut results",
    "uv run mutmut results",
    "mutmut show x",
    "mutmut tests-for-mutant x",
    "python -m mutmut run",
    "uv run python -m mutmut results",
    ".venv/Scripts/mutmut.exe run",
    'echo "mutmut print-time-estimates"',
    "echo 'mutmut print-time-estimates'",
    'git commit -m "mutmut print-time-estimates meiden"',
    "rg print-time-estimates docs",
    "rg 'mutmut print-time-estimates' docs",
    "uv run pytest -q",
)


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize("command", ALLOWED_BOTH)
def test_other_mutmut_commands_and_quoted_text_are_allowed(command: str, tool: str) -> None:
    assert_allowed(decide_shell(command, tool=tool))


@pytest.mark.parametrize("agent", AGENTS)
def test_mutmut_run_is_allowed_for_every_agent(agent: str | None) -> None:
    assert_allowed(decide_shell("uv run mutmut run", agent=agent))


def test_nested_allowed_mutmut_command_stays_allowed() -> None:
    assert_allowed(decide_shell("bash -c 'uv run mutmut results'"))


# ---------------------------------------------------------------------------
# Property: Zitierter Text löst M1 nie aus
# ---------------------------------------------------------------------------

_WORD = st.text(alphabet="abcdefghijklmnopqrstuvwxyz-.", min_size=1, max_size=12)


@given(
    before=st.lists(_WORD, max_size=3),
    after=st.lists(_WORD, max_size=3),
    tool=st.sampled_from(SHELL_TOOLS),
)
def test_quoted_mention_of_print_time_estimates_is_always_allowed(
    before: list[str], after: list[str], tool: str
) -> None:
    text = " ".join([*before, "mutmut", "print-time-estimates", *after])
    assert_allowed(decide_shell(f"echo '{text}'", tool=tool))
