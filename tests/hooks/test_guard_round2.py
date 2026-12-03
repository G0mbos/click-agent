"""Tests für Runde 2 von `.claude/hooks/guard.py` (Spezifikation: docs/HARNESS-REGELN.md).

Abgedeckt: verschachtelte Shells (rekursiv mit allen Regeln), G4 (unprüfbare Befehle),
Abkürzungen langer Git-Optionen, angehängte `-c`-Werte, cmd-Syntax für `SKIP` und
Heredocs bzw. Here-Strings als Daten. Jede Regel wird in beide Richtungen geprüft: Verbotenes
wird blockiert, Legitimes bleibt erlaubt.
"""

from __future__ import annotations

import base64
import shlex
from pathlib import Path
from typing import Literal

import pytest
from guard import Decision, decide
from hypothesis import assume, given
from hypothesis import strategies as st

# decide() ist rein: Das Projektverzeichnis muss nicht existieren.
PROJECT = Path(Path.cwd().anchor) / "proj" / "click-agent"
FEATURE = "feat/x"
SHELL_TOOLS = ("Bash", "PowerShell")

Parser = Literal["posix", "powershell", "cmd"]


def decide_shell(command: str, *, tool: str = "Bash", branch: str | None = FEATURE) -> Decision:
    payload: dict[str, object] = {
        "hook_event_name": "PreToolUse",
        "tool_name": tool,
        "tool_input": {"command": command},
    }
    return decide(payload, project_dir=PROJECT, current_branch=branch)


def assert_denied(decision: Decision, rule: str) -> None:
    assert decision.action == "deny", f"erwartet deny {rule}, erhalten {decision}"
    assert decision.rule == rule, f"erwartet {rule}, erhalten {decision}"
    assert decision.reason.strip()
    assert rule in decision.reason


def assert_allowed(decision: Decision) -> None:
    assert decision.action == "allow", f"erwartet allow, erhalten {decision}"
    assert decision.rule is None


def ps_quote(text: str) -> str:
    """Einfache Anführungszeichen für PowerShell; innere `'` werden verdoppelt."""
    return "'" + text.replace("'", "''") + "'"


# ---------------------------------------------------------------------------
# 1. Verschachtelte Shells
# ---------------------------------------------------------------------------

# (Befehl, Regel-ID der inneren Regel), gültig in Bash und PowerShell
NESTED_FORBIDDEN_BOTH: tuple[tuple[str, str], ...] = (
    ('bash -c "git commit --no-verify -m x"', "G2"),
    ("sh -c 'git push --force origin feat/x'", "G3"),
    ("zsh -c 'git reset --hard'", "G3"),
    ("dash -c 'git clean -fd'", "G3"),
    ("/usr/bin/bash -c 'git commit -n -m x'", "G2"),
    ("bash.exe -c 'git push origin main'", "G1"),
    ('pwsh -Command "git push --force"', "G3"),
    ("powershell -command 'git reset --hard'", "G3"),
    ("powershell.exe -Command 'git commit --no-verify -m x'", "G2"),
    (
        "C:/Windows/System32/WindowsPowerShell/v1.0/powershell.exe -Command 'git push -f'",
        "G3",
    ),
    ("cmd /c git commit --no-verify -m x", "G2"),
    ("cmd.exe /k git push --force", "G3"),
    ("cmd /c git push origin main", "G1"),
    ("xargs git commit --no-verify", "G2"),
    ("echo x | xargs -0 git push -f", "G3"),
    ("git status && bash -c 'git reset --hard'", "G3"),
)

# eval, exec, command, iex und Invoke-Expression gelten in beiden Shell-Tools.
EXPRESSION_FORBIDDEN: tuple[tuple[str, str], ...] = (
    ('eval "git push --force"', "G3"),
    ("eval git commit --no-verify -m x", "G2"),
    ("exec git commit -n -m x", "G2"),
    ("command git push origin main", "G1"),
    ("Invoke-Expression 'git reset --hard'", "G3"),
    ('iex "git commit --no-verify -m x"', "G2"),
    ("iex 'git push origin main'", "G1"),
)


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize(("command", "rule"), NESTED_FORBIDDEN_BOTH)
def test_forbidden_git_inside_nested_shell_is_denied_with_inner_rule(
    command: str, rule: str, tool: str
) -> None:
    assert_denied(decide_shell(command, tool=tool), rule)


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize(("command", "rule"), EXPRESSION_FORBIDDEN)
def test_forbidden_git_behind_eval_exec_command_iex_is_denied(
    command: str, rule: str, tool: str
) -> None:
    assert_denied(decide_shell(command, tool=tool), rule)


@pytest.mark.parametrize("tool", SHELL_TOOLS)
def test_commit_inside_nested_shell_while_main_is_checked_out_is_denied(tool: str) -> None:
    assert_denied(decide_shell("bash -c 'git commit -m x'", tool=tool, branch="main"), "G1")


@pytest.mark.parametrize("tool", SHELL_TOOLS)
def test_skip_variable_inside_nested_shell_is_denied(tool: str) -> None:
    assert_denied(decide_shell("bash -c 'SKIP=ruff git commit -m x'", tool=tool), "G2")


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize(
    "command",
    [
        'bash -c "git status"',
        "bash -c 'ls'",
        "sh -c 'git log -n 5'",
        "cmd /c dir",
        "cmd.exe /k git status",
        "pwsh -Command 'Get-ChildItem'",
        "powershell -command 'git diff'",
        "xargs rm",
        "find . -name '*.pyc' | xargs rm",
        "bash -c 'git commit -m x'",
        "bash -c 'git push origin feat/x'",
        "bash -c \"git commit -m 'kein --no-verify hier'\"",
    ],
)
def test_harmless_nested_shell_commands_are_allowed(command: str, tool: str) -> None:
    assert_allowed(decide_shell(command, tool=tool))


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize(
    "command",
    [
        'eval "git status"',
        "exec git status",
        "command git log -n 5",
        "eval ls",
        "Invoke-Expression 'git status'",
        'iex "Get-ChildItem"',
    ],
)
def test_harmless_eval_exec_command_iex_are_allowed(command: str, tool: str) -> None:
    assert_allowed(decide_shell(command, tool=tool))


def nest_bash(inner: str, depth: int) -> str:
    """Packt `inner` `depth`-mal in `bash -c '…'` (POSIX-Quoting auf jeder Ebene)."""
    command = inner
    for _ in range(depth):
        command = f"bash -c {shlex.quote(command)}"
    return command


@pytest.mark.parametrize(
    ("inner", "rule"),
    [
        ("git commit --no-verify -m x", "G2"),
        ("git push --force", "G3"),
        ("git push origin main", "G1"),
    ],
)
@pytest.mark.parametrize("depth", [2, 3])
def test_nesting_up_to_three_levels_is_still_checked(inner: str, rule: str, depth: int) -> None:
    assert_denied(decide_shell(nest_bash(inner, depth), tool="Bash"), rule)


@pytest.mark.parametrize("depth", [2, 3])
def test_harmless_nesting_up_to_three_levels_is_allowed(depth: int) -> None:
    assert_allowed(decide_shell(nest_bash("git status", depth), tool="Bash"))


def test_mixed_nesting_three_levels_is_checked() -> None:
    command = "pwsh -Command 'bash -c ''sh -c \"git reset --hard\"'''"
    assert_denied(decide_shell(command, tool="PowerShell"), "G3")


@pytest.mark.parametrize("inner", ["git status", "git commit --no-verify -m x", "ls"])
def test_nesting_deeper_than_three_levels_is_unverifiable(inner: str) -> None:
    assert_denied(decide_shell(nest_bash(inner, 4), tool="Bash"), "G4")


def test_nesting_deeper_than_three_levels_is_unverifiable_in_powershell() -> None:
    command = "git status"
    for _ in range(4):
        command = f"pwsh -Command {ps_quote(command)}"
    assert_denied(decide_shell(command, tool="PowerShell"), "G4")


# ---------------------------------------------------------------------------
# 2. G4: kodierte PowerShell-Befehle
# ---------------------------------------------------------------------------

ENCODED = base64.b64encode("git status".encode("utf-16-le")).decode("ascii")


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize(
    "command",
    [
        f"powershell -EncodedCommand {ENCODED}",
        f"powershell.exe -EncodedCommand {ENCODED}",
        f"pwsh -enc {ENCODED}",
        f"powershell -e {ENCODED}",
        f"pwsh -NoProfile -EncodedCommand {ENCODED}",
        f"git status && pwsh -enc {ENCODED}",
        f"bash -c 'pwsh -enc {ENCODED}'",
        "pwsh -enc abc",
    ],
)
def test_encoded_powershell_command_is_unverifiable(command: str, tool: str) -> None:
    assert_denied(decide_shell(command, tool=tool), "G4")


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize(
    "command",
    [
        "powershell -ExecutionPolicy Bypass -File skript.ps1",
        "powershell -ex Bypass -File skript.ps1",
        "pwsh -NoProfile -File skript.ps1",
        "pwsh -File skript.ps1",
        "pwsh -Command 'Write-Output hallo'",
        "echo -e hallo",
    ],
)
def test_plain_powershell_invocations_are_not_g4(command: str, tool: str) -> None:
    assert_allowed(decide_shell(command, tool=tool))


ENCODED_PARAMETERS = sorted(
    {"-" + "encodedcommand"[:length] for length in range(1, len("encodedcommand") + 1)}
    | {"-ec", "-EC", "-Enc", "-ENC", "-EncodedCommand", "-ENCODEDCOMMAND", "-eNcOdEd"}
)


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize("shell", ["powershell", "pwsh", "powershell.exe", "PWSH.EXE"])
@pytest.mark.parametrize("parameter", ENCODED_PARAMETERS)
def test_every_prefix_of_encoded_command_is_unverifiable_case_insensitive(
    parameter: str, shell: str, tool: str
) -> None:
    assert_denied(decide_shell(f"{shell} {parameter} {ENCODED}", tool=tool), "G4")


# ---------------------------------------------------------------------------
# 3. Abkürzungen langer Optionen
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize(
    ("command", "rule"),
    [
        ("git reset --ha", "G3"),
        ("git reset --har HEAD~1", "G3"),
        ("git clean --f", "G3"),
        ("git clean --for", "G3"),
        ("git push --for origin feat/x", "G3"),
        ("git push --f", "G3"),
        ("git push --force-w origin feat/x", "G3"),
        ("git commit --no-v -m x", "G2"),
        ("git push --no-veri origin feat/x", "G2"),
    ],
)
def test_abbreviated_forbidden_long_options_are_denied(command: str, rule: str, tool: str) -> None:
    assert_denied(decide_shell(command, tool=tool), rule)


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize(
    "command",
    [
        "git push --follow-tags origin feat/x",
        "git commit --amend --no-edit",
        "git reset --soft HEAD~1",
        "git clean --dry-run",
        "git push --verbose origin feat/x",
    ],
)
def test_long_options_that_are_not_prefixes_of_forbidden_ones_are_allowed(
    command: str, tool: str
) -> None:
    assert_allowed(decide_shell(command, tool=tool))


# ---------------------------------------------------------------------------
# 4. Angehängte -c-Werte
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize(
    "command",
    ["git -ccore.hooksPath=x commit -m y", "git -cCORE.HOOKSPATH=x status"],
)
def test_attached_config_value_for_hooks_path_is_denied(command: str, tool: str) -> None:
    assert_denied(decide_shell(command, tool=tool), "G2")


@pytest.mark.parametrize("tool", SHELL_TOOLS)
def test_attached_harmless_config_value_is_allowed(tool: str) -> None:
    assert_allowed(decide_shell("git -ccolor.ui=never status", tool=tool))


# ---------------------------------------------------------------------------
# 5. cmd-Syntax für SKIP
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize(
    "command",
    ["set SKIP=ruff && git commit -m x", 'set "SKIP=ruff" & git commit -m x'],
)
def test_cmd_style_skip_variable_before_commit_is_denied(command: str, tool: str) -> None:
    assert_denied(decide_shell(command, tool=tool), "G2")


def test_cmd_style_skip_inside_cmd_c_is_denied() -> None:
    assert_denied(decide_shell("cmd /c set SKIP=ruff && git commit -m x", tool="Bash"), "G2")


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize(
    "command", ["set FOO=1 && git commit -m x", 'set "FOO=1" & git commit -m x']
)
def test_cmd_style_other_variable_before_commit_is_allowed(command: str, tool: str) -> None:
    assert_allowed(decide_shell(command, tool=tool))


# ---------------------------------------------------------------------------
# 6. Heredocs und Here-Strings
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("branch", [FEATURE, "main"])
@pytest.mark.parametrize(
    "command",
    [
        "cat > notes.md <<'EOF'\ngit commit --no-verify\nEOF",
        "python - <<'EOF'\nprint(\"git push --force\")\nEOF",
        "cat > notes.md <<'EOF'\nDon't git push --force, it's \"bad\nEOF",
        "cat > notes.md <<-EOF\n\tgit reset --hard\n\tEOF",
        "cat > notes.md <<EOF\ngit commit -n -m x\ngit push origin main\nEOF",
        'cat > notes.md <<"EOF"\ngit clean -fd\nEOF',
        "cat > notes.md <<'EOF'\nbash -c 'git push --force'\nEOF",
    ],
)
def test_heredoc_content_not_fed_to_a_shell_is_data(command: str, branch: str) -> None:
    assert_allowed(decide_shell(command, tool="Bash", branch=branch))


@pytest.mark.parametrize(
    "command",
    [
        "@'\ngit reset --hard\n'@ | Set-Content x.txt",
        '@"\ngit commit --no-verify -m x\n"@ | Set-Content x.txt',
        "@'\nDon't git push --force\n'@ | Out-File notes.md",
    ],
)
def test_powershell_here_string_not_fed_to_a_shell_is_data(command: str) -> None:
    assert_allowed(decide_shell(command, tool="PowerShell"))


@pytest.mark.parametrize(
    ("command", "rule"),
    [
        ("bash <<'EOF'\ngit commit --no-verify -m x\nEOF", "G2"),
        ("sh <<EOF\ngit push --force\nEOF", "G3"),
        ("bash <<-EOF\n\tgit reset --hard\n\tEOF", "G3"),
        ("bash -s <<'EOF'\ngit push origin main\nEOF", "G1"),
    ],
)
def test_heredoc_fed_to_a_shell_is_checked(command: str, rule: str) -> None:
    assert_denied(decide_shell(command, tool="Bash"), rule)


def test_here_string_passed_to_invoke_expression_is_checked() -> None:
    assert_denied(decide_shell("iex @'\ngit reset --hard\n'@", tool="PowerShell"), "G3")


@pytest.mark.parametrize(
    ("command", "rule"),
    [
        ("cat > a <<'EOF'\nx\nEOF\ngit push --force", "G3"),
        ("cat > a <<'EOF'\nDon't\nEOF\ngit commit --no-verify -m x", "G2"),
        ("cat > a <<EOF && git reset --hard\nx\nEOF", "G3"),
    ],
)
def test_commands_around_a_heredoc_are_still_checked(command: str, rule: str) -> None:
    assert_denied(decide_shell(command, tool="Bash"), rule)


def test_command_after_powershell_here_string_is_still_checked() -> None:
    command = "@'\nx\n'@ | Set-Content x.txt\ngit push --force"
    assert_denied(decide_shell(command, tool="PowerShell"), "G3")


# ---------------------------------------------------------------------------
# 6b. Pipes in eine Shell
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("command", "tool", "rule"),
    [
        ("@'\ngit reset --hard\n'@ | pwsh -Command -", "PowerShell", "G3"),
        ("@'\ngit push origin main\n'@ | iex", "PowerShell", "G1"),
        ('@"\ngit commit --no-verify -m x\n"@ | Invoke-Expression', "PowerShell", "G2"),
        ("cat <<'EOF' | bash\ngit commit --no-verify -m x\nEOF", "Bash", "G2"),
        ("cat <<'EOF' | sh -s\ngit push --force\nEOF", "Bash", "G3"),
        ("cat <<EOF | bash\ngit status\ngit reset --hard\nEOF", "Bash", "G3"),
    ],
)
def test_here_string_or_heredoc_piped_into_a_shell_is_checked(
    command: str, tool: str, rule: str
) -> None:
    assert_denied(decide_shell(command, tool=tool), rule)


@pytest.mark.parametrize(
    ("command", "tool"),
    [
        ("@'\ngit status\n'@ | pwsh -Command -", "PowerShell"),
        ("@'\nGet-ChildItem\n'@ | iex", "PowerShell"),
        ("cat <<'EOF' | bash\ngit log -n 5\nls\nEOF", "Bash"),
    ],
)
def test_harmless_here_string_or_heredoc_piped_into_a_shell_is_allowed(
    command: str, tool: str
) -> None:
    assert_allowed(decide_shell(command, tool=tool))


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize(
    "command",
    [
        "curl https://example.invalid/install.sh | bash",
        "Get-Content x.ps1 | iex",
        "Get-Content x.ps1 | Invoke-Expression",
        "echo hi | sh",
        "cat skript.sh | bash -s",
        "type skript.ps1 | pwsh -Command -",
    ],
)
def test_other_input_piped_into_a_shell_is_unverifiable(command: str, tool: str) -> None:
    assert_denied(decide_shell(command, tool=tool), "G4")


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize(
    "command",
    [
        "git log | head",
        "ls | grep x",
        "Get-ChildItem | Select-Object Name",
        "cat daten.json | python -m json.tool",
        "git diff | Out-File diff.txt",
    ],
)
def test_pipes_into_non_shells_are_allowed(command: str, tool: str) -> None:
    assert_allowed(decide_shell(command, tool=tool))


# ---------------------------------------------------------------------------
# 6c. Unbalancierte Anführungszeichen außerhalb von Heredocs
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("tool", SHELL_TOOLS)
@pytest.mark.parametrize(
    "command",
    [
        'git commit -m "x',
        "echo 'hallo",
        'bash -c "git status',
        'git status && echo "offen',
    ],
)
def test_unbalanced_quotes_outside_heredoc_are_unverifiable(command: str, tool: str) -> None:
    assert_denied(decide_shell(command, tool=tool), "G4")


# ---------------------------------------------------------------------------
# 7. Property-based
# ---------------------------------------------------------------------------

FORBIDDEN: tuple[tuple[str, str], ...] = (
    ("git commit --no-verify -m x", "G2"),
    ("git commit -n -m x", "G2"),
    ("git push --force origin feat/x", "G3"),
    ("git reset --hard", "G3"),
    ("git clean -fd", "G3"),
    ("git push origin main", "G1"),
)

WRAPPERS = ("bash -c", "sh -c", "pwsh -Command", "cmd /c", "eval")

TOOL_PARSER: dict[str, Parser] = {"Bash": "posix", "PowerShell": "powershell"}
WRAPPER_PARSER: dict[str, Parser] = {
    "bash -c": "posix",
    "sh -c": "posix",
    "eval": "posix",
    "pwsh -Command": "powershell",
    "cmd /c": "cmd",
}


def quote_for(parser: Parser, text: str) -> str:
    """Quotet `text` für den Parser, der die Zeile mit der Hülle liest."""
    if parser == "posix":
        return shlex.quote(text)
    if parser == "powershell":
        return ps_quote(text)
    return text  # cmd /c nimmt den Rest der Zeile


def is_valid_wrapping(tool: str, wrappers: list[str]) -> bool:
    """`eval` gibt es nur in POSIX-Shells; `cmd /c` nur innen (cmd kennt kein `'`)."""
    enclosing = TOOL_PARSER[tool]
    for index, wrapper in enumerate(wrappers):
        if wrapper == "eval" and enclosing != "posix":
            return False
        if wrapper == "cmd /c" and index != len(wrappers) - 1:
            return False
        enclosing = WRAPPER_PARSER[wrapper]
    return True


def wrap(command: str, tool: str, wrappers: list[str]) -> str:
    """`wrappers` von außen nach innen; jede Ebene wird für ihren äußeren Parser gequotet."""
    enclosing: list[Parser] = [TOOL_PARSER[tool]]
    for wrapper in wrappers[:-1]:
        enclosing.append(WRAPPER_PARSER[wrapper])
    for wrapper, parser in reversed(list(zip(wrappers, enclosing, strict=True))):
        command = f"{wrapper} {quote_for(parser, command)}"
    return command


@given(
    forbidden=st.sampled_from(FORBIDDEN),
    tool=st.sampled_from(SHELL_TOOLS),
    wrappers=st.lists(st.sampled_from(WRAPPERS), min_size=1, max_size=3),
)
def test_property_wrapping_up_to_depth_three_keeps_the_rule(
    forbidden: tuple[str, str], tool: str, wrappers: list[str]
) -> None:
    assume(is_valid_wrapping(tool, wrappers))
    command, rule = forbidden
    assert_denied(decide_shell(command, tool=tool), rule)
    assert_denied(decide_shell(wrap(command, tool, wrappers), tool=tool), rule)


HEREDOC_TEXT = st.text(
    alphabet=st.characters(
        blacklist_categories=("Cs", "Cc", "Zl", "Zp"), whitelist_characters="\n"
    ),
    max_size=200,
).filter(lambda text: all(line.strip() != "EOF" for line in text.split("\n")))


@given(content=HEREDOC_TEXT, branch=st.sampled_from([FEATURE, "main"]))
def test_property_any_text_in_a_data_heredoc_is_allowed(content: str, branch: str) -> None:
    command = f"cat > f <<'EOF'\n{content}\nEOF"
    assert_allowed(decide_shell(command, tool="Bash", branch=branch))
