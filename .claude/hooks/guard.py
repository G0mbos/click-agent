"""PreToolUse-Hook für Claude Code: erzwingt die Regeln G1-G4, M1, T1, D1, D2, D3 und C1.

Spezifikation: docs/HARNESS-REGELN.md, Abschnitt "Spezifikation .claude/hooks/guard.py".
Nur Python-Standardbibliothek, weil der Hook ohne virtuelle Umgebung läuft.

Aufbau:
    decide()  reine Entscheidung (Shell-Befehle und Dateizugriffe), gut testbar
    main()    Ein- und Ausgabe: JSON von stdin, Entscheidung auf stdout, Log, Exit-Code
    shell_parser.py, shell_analysis.py (daneben): zerlegen Shell-Befehle und finden git-Aufrufe,
    auch in verschachtelten Shells

Fail closed in drei Schichten (ein kaputter Guard darf nie erlauben):
    1. `onFailure: "block"` in `.claude/settings.json`. Laut offizieller Doku
       (https://code.claude.com/docs/en/hooks, ab Claude Code v2.1.295) macht ein Fehler
       dasselbe wie Exit-Code 2: "a failure does what exit code 2 does". Das gilt bei
       Startfehler, Exit-Code ungleich 0 und ungleich 2 sowie bei Timeout.
    2. Die Startprüfung unten (Python-Version, fehlende Module): Meldung, Exit 2.
    3. `main()` gibt bei jeder Exception 2 zurück.
"""

from __future__ import annotations

import sys

MIN_PYTHON: tuple[int, int] = (3, 12)


def python_too_old(version: tuple[int, ...]) -> str | None:
    """Meldung, wenn die Python-Version unter `MIN_PYTHON` liegt, sonst None."""
    if version >= MIN_PYTHON:
        return None
    found = ".".join(str(part) for part in version[:2])
    needed = f"{MIN_PYTHON[0]}.{MIN_PYTHON[1]}"
    return f"Guard: Python {needed} oder neuer erforderlich, gefunden {found}."


_startup_error = python_too_old(tuple(sys.version_info[:2]))
if _startup_error is not None:
    print(_startup_error, file=sys.stderr)
    sys.exit(2)

try:
    import json
    import os
    import re
    import shutil
    import subprocess
    from collections.abc import Mapping, Sequence
    from dataclasses import dataclass
    from datetime import UTC, datetime
    from pathlib import Path
    from typing import Literal

    from shell_analysis import GitCall, scan_command
    from shell_parser import POSIX, POWERSHELL, Dialect, UnverifiableCommandError
except ImportError as error:
    print(f"Guard: Import fehlgeschlagen, Modul '{error.name}' fehlt.", file=sys.stderr)
    sys.exit(2)

RULE_G1 = "G1"  # kein Commit/Push auf main, kein Push nach main
RULE_G2 = "G2"  # Hooks nicht umgehen
RULE_G3 = "G3"  # kein Force-Push, reset --hard, clean -f
RULE_G4 = "G4"  # Befehl nicht prüfbar (kodiert, zu tief verschachtelt, Pipe in Shell, Quotes)
RULE_M1 = "M1"  # mutmut print-time-estimates (zerstört die Test-Zuordnung in mutmut 3.10.0)
RULE_T1 = "T1"  # developer ändert keine Tests
RULE_D1 = "D1"  # Hauptagent schreibt keinen Code
RULE_D2 = "D2"  # Code nur durch die zuständigen Subagents
RULE_D3 = "D3"  # versionierte Doku nur durch den Subagent doku
RULE_C1 = "C1"  # Guard- und CI-Konfiguration nur mit Bestätigung

SHELL_DIALECTS: Mapping[str, Dialect] = {"Bash": POSIX, "PowerShell": POWERSHELL}
SHELL_TOOLS = frozenset(SHELL_DIALECTS)
FILE_TOOLS = frozenset({"Edit", "Write", "NotebookEdit"})
PROTECTED_BRANCHES = ("main", "master")
CODING_AGENTS = ("developer", "test-writer")
LOG_TARGET_MAX_LENGTH = 200

Action = Literal["allow", "deny", "ask"]


@dataclass(frozen=True)
class Decision:
    """Entscheidung des Guards für einen Tool-Aufruf."""

    action: Action
    rule: str | None
    reason: str


ALLOW = Decision(action="allow", rule=None, reason="")


def _deny(rule: str, reason: str) -> Decision:
    return Decision(action="deny", rule=rule, reason=f"Regel {rule}: {reason}")


def _ask(rule: str, reason: str) -> Decision:
    return Decision(action="ask", rule=rule, reason=f"Regel {rule}: {reason}")


# ---------------------------------------------------------------------------
# Eingabe prüfen
# ---------------------------------------------------------------------------


def _tool_input(payload: Mapping[str, object]) -> Mapping[str, object]:
    tool_input = payload.get("tool_input")
    if not isinstance(tool_input, Mapping):
        raise ValueError("tool_input fehlt oder ist kein Objekt")
    return tool_input


def _agent_type(payload: Mapping[str, object]) -> str:
    """Name des Subagents; leer beim Hauptagenten."""
    agent = payload.get("agent_type")
    if agent is None:
        return ""
    if not isinstance(agent, str):
        raise ValueError("agent_type ist kein Text")
    return agent


def _command(payload: Mapping[str, object]) -> str:
    command = _tool_input(payload).get("command")
    if not isinstance(command, str):
        raise ValueError("tool_input.command fehlt oder ist kein Text")
    return command


def _file_path(payload: Mapping[str, object]) -> str:
    tool_input = _tool_input(payload)
    for key in ("file_path", "notebook_path"):
        value = tool_input.get(key)
        if isinstance(value, str) and value:
            return value
    raise ValueError("tool_input.file_path bzw. notebook_path fehlt")


# ---------------------------------------------------------------------------
# Shell-Befehle: Optionen eines git-Unterbefehls
# ---------------------------------------------------------------------------

HOOKS_PATH_KEY = "core.hookspath"


@dataclass(frozen=True)
class Options:
    """Die Argumente eines git-Unterbefehls, getrennt in Optionen und Positionsargumente."""

    long: tuple[str, ...]
    short_letters: frozenset[str]
    positionals: tuple[str, ...]


def _parse_options(args: Sequence[str], *, value_long: frozenset[str], value_short: str) -> Options:
    """Trennt Optionen von Positionsargumenten; Werte von Optionen wie `-m` zählen nicht mit."""
    long: list[str] = []
    letters: set[str] = set()
    positionals: list[str] = []
    index = 0
    while index < len(args):
        arg = args[index]
        index += 1
        if arg == "--":
            positionals.extend(args[index:])
            break
        if arg.startswith("--"):
            long.append(arg)
            if arg in value_long:
                index += 1  # der nächste Token ist der Wert der Option
        elif arg.startswith("-") and len(arg) > 1:
            group = arg[1:]
            for position, letter in enumerate(group):
                if letter in value_short:
                    if position == len(group) - 1:
                        index += 1  # Wert steht im nächsten Token
                    break  # sonst hängt der Wert direkt dran (`-mText`)
                letters.add(letter)
        else:
            positionals.append(arg)
    return Options(tuple(long), frozenset(letters), tuple(positionals))


def _has_long(options: Options, *names: str) -> bool:
    """Prüft lange Optionen samt Abkürzungen: git akzeptiert jedes Präfix (`--ha` für `--hard`)."""
    for token in options.long:
        option = token.split("=")[0]
        if len(option) > len("--") and any(name.startswith(option) for name in names):
            return True
    return False


# ---------------------------------------------------------------------------
# Shell-Befehle: Regeln G1-G4
# ---------------------------------------------------------------------------

_COMMIT_VALUE_LONG = frozenset(
    {"--message", "--file", "--author", "--date", "--reuse-message", "--reedit-message"}
    | {"--template", "--fixup", "--squash", "--cleanup"}
)
_PUSH_VALUE_LONG = frozenset({"--push-option", "--repo", "--receive-pack", "--exec"})
_CLEAN_VALUE_LONG = frozenset({"--exclude"})


def _hooks_denied(what: str) -> Decision:
    return _deny(
        RULE_G2,
        f"Git-Hooks dürfen nicht umgangen werden ({what}). "
        "Behebe stattdessen die Ursache, die der Hook meldet.",
    )


def _destructive_denied(what: str) -> Decision:
    return _deny(
        RULE_G3,
        f"Destruktiver Git-Befehl nicht erlaubt ({what}). Nutze `git revert`, `git restore` "
        "oder einen normalen Push; bei echtem Bedarf frage den Nutzer.",
    )


def _branch_denied(branch: str | None) -> Decision | None:
    """G1: Commit und Push nur auf einem bekannten Feature-Branch."""
    if branch is None:
        return _deny(
            RULE_G1,
            "Der aktuelle Branch ist nicht bestimmbar (fail closed). Prüfe mit `git status`, "
            "dass ein Feature-Branch ausgecheckt ist.",
        )
    if branch in PROTECTED_BRANCHES:
        return _deny(
            RULE_G1,
            f"Commit und Push auf '{branch}' sind nicht erlaubt. "
            "Wechsle mit `git switch -c <feature-branch>` auf einen Feature-Branch.",
        )
    return None


def _pushes_to_protected_branch(refspecs: Sequence[str]) -> bool:
    for refspec in refspecs:
        destination = refspec.removeprefix("+").rsplit(":", 1)[-1].removeprefix("refs/heads/")
        if destination in PROTECTED_BRANCHES:
            return True
    return False


def _check_commit(call: GitCall, *, skip_is_set: bool, branch: str | None) -> Decision | None:
    options = _parse_options(call.args, value_long=_COMMIT_VALUE_LONG, value_short="mFCct")
    if _has_long(options, "--no-verify"):
        return _hooks_denied("--no-verify")
    if "n" in options.short_letters:
        return _hooks_denied("-n")
    if skip_is_set:
        return _hooks_denied("Umgebungsvariable SKIP")
    return _branch_denied(branch)


def _check_push(call: GitCall, *, branch: str | None) -> Decision | None:
    options = _parse_options(call.args, value_long=_PUSH_VALUE_LONG, value_short="o")
    if _has_long(options, "--no-verify"):
        return _hooks_denied("--no-verify")
    forced = (
        _has_long(options, "--force", "--force-with-lease")
        or "f" in options.short_letters
        or any(positional.startswith("+") for positional in options.positionals)
    )
    if forced:
        return _destructive_denied("Force-Push")
    branch_decision = _branch_denied(branch)
    if branch_decision is not None:
        return branch_decision
    if _pushes_to_protected_branch(options.positionals[1:]):  # [0] ist das Remote
        return _deny(
            RULE_G1,
            "Push nach 'main' bzw. 'master' ist nicht erlaubt. "
            "Pushe den Feature-Branch und öffne einen Pull Request.",
        )
    return None


def _check_git_call(call: GitCall, *, skip_is_set: bool, branch: str | None) -> Decision | None:
    if HOOKS_PATH_KEY in call.config_keys:
        return _hooks_denied("-c core.hooksPath")
    if call.subcommand == "config":
        if any(arg.lower().startswith(HOOKS_PATH_KEY) for arg in call.args):
            return _hooks_denied("core.hooksPath")
    elif call.subcommand == "commit":
        return _check_commit(call, skip_is_set=skip_is_set, branch=branch)
    elif call.subcommand == "push":
        return _check_push(call, branch=branch)
    elif call.subcommand == "reset":
        if _has_long(_parse_options(call.args, value_long=frozenset(), value_short=""), "--hard"):
            return _destructive_denied("reset --hard")
    elif call.subcommand == "clean":
        options = _parse_options(call.args, value_long=_CLEAN_VALUE_LONG, value_short="e")
        if "f" in options.short_letters or _has_long(options, "--force"):
            return _destructive_denied("clean -f")
    return None


MUTMUT_FORBIDDEN_SUBCOMMAND = "print-time-estimates"
_M1_REASON = (
    "mutmut print-time-estimates ist gesperrt (M1): In mutmut 3.10.0 leert der Befehl die "
    "Zuordnung Test -> Funktion in mutants/mutmut-stats.json, danach gilt jeder Mutant als "
    "'no tests'. Falls schon passiert: Ordner mutants/ löschen und mutmut run neu starten."
)


def _unverifiable(reason: str) -> Decision:
    return _deny(
        RULE_G4,
        f"Der Befehl lässt sich nicht prüfen ({reason}). Führe die Schritte einzeln und im "
        "Klartext aus (kein kodierter Befehl, höchstens drei verschachtelte Shells).",
    )


def _decide_shell(command: str, dialect: Dialect, *, current_branch: str | None) -> Decision:
    try:
        scan = scan_command(command, dialect)
    except UnverifiableCommandError as error:
        return _unverifiable(str(error))
    if MUTMUT_FORBIDDEN_SUBCOMMAND in scan.mutmut_subcommands:
        return _deny(RULE_M1, _M1_REASON)
    for call in scan.calls:
        decision = _check_git_call(call, skip_is_set=scan.skip_is_set, branch=current_branch)
        if decision is not None:
            return decision
    return ALLOW


# ---------------------------------------------------------------------------
# Dateizugriffe: Regeln T1, D1, D2, C1
# ---------------------------------------------------------------------------

_FOLD_CASE = sys.platform == "win32"
_PROTECTED_CONFIG_FILES = frozenset(
    {(".claude", "settings.json"), (".claude", "settings.local.json"), (".pre-commit-config.yaml",)}
)
_DOC_FILES = frozenset(
    {("claude.md",), ("readme.md",)} if _FOLD_CASE else {("CLAUDE.md",), ("README.md",)}
)
_PROTECTED_CONFIG_DIRS = frozenset(
    {(".claude", "agents"), (".claude", "rules"), (".github", "workflows")}
)


def _segments(path: str) -> tuple[str, ...]:
    """Normalisiert einen absoluten Pfad: `/` statt `\\`, `.` und `..` aufgelöst.

    Das erste Element ist die Wurzel (`""` bzw. `"D:"`). Unter Windows ohne Groß-/Kleinschreibung.
    """
    root, *parts = path.replace("\\", "/").split("/")
    stack: list[str] = []
    for part in parts:
        if part == "..":
            if stack:
                stack.pop()
        elif part not in ("", "."):
            stack.append(part)
    result = (root, *stack)
    return tuple(part.casefold() for part in result) if _FOLD_CASE else result


def _is_absolute(path: str) -> bool:
    return path.startswith(("/", "\\")) or bool(re.match(r"^[A-Za-z]:[/\\]", path))


def _relative_to_project(
    file_path: str, *, base_dir: str, project_dir: Path
) -> tuple[str, ...] | None:
    """Pfad relativ zum Projekt als Segmente; `None`, wenn er außerhalb des Projekts liegt."""
    absolute = file_path if _is_absolute(file_path) else f"{base_dir}/{file_path}"
    path_parts = _segments(absolute)
    project_parts = _segments(str(project_dir))
    if path_parts[: len(project_parts)] != project_parts:
        return None
    return path_parts[len(project_parts) :]


def _is_protected_config(relative: tuple[str, ...]) -> bool:
    return relative in _PROTECTED_CONFIG_FILES or relative[:2] in _PROTECTED_CONFIG_DIRS


def _is_doc(relative: tuple[str, ...]) -> bool:
    return relative[0] == "docs" or relative in _DOC_FILES


def _is_guard_code(relative: tuple[str, ...]) -> bool:
    return relative[0] == "scripts" or relative[:2] == (".claude", "hooks")


def _wrong_agent(agent: str, target: str, *, allowed: str) -> Decision:
    """Verweigert den Schreibzugriff: D1 für den Hauptagenten, D2 für fremde Subagents."""
    if not agent:
        return _deny(
            RULE_D1,
            f"Der Hauptagent schreibt keinen Code (Ziel: {target}). "
            f"Code schreibt der developer (Tests: test-writer). Bitte delegieren ({allowed}).",
        )
    return _deny(
        RULE_D2,
        f"Der Agent '{agent}' darf hier nicht schreiben (Ziel: {target}). "
        f"Code nur durch die zuständigen Subagents ({allowed}); bitte delegieren.",
    )


def _decide_file(relative: tuple[str, ...], agent: str) -> Decision:
    if not relative:
        return ALLOW
    target = "/".join(relative)
    if _is_protected_config(relative):
        return _ask(
            RULE_C1,
            f"Änderung an Guard- bzw. CI-Konfiguration ({target}) braucht die Bestätigung "
            "des Nutzers.",
        )
    area = relative[0]
    if area == "tests":
        if agent == "test-writer":
            return ALLOW
        if agent == "developer":
            return _deny(
                RULE_T1,
                f"Der developer ändert keine Dateien in tests/ ({target}). Die Tests sind "
                "vorgegeben. Hältst du einen Test für falsch, brich ab und melde es mit "
                "Begründung.",
            )
        return _wrong_agent(agent, target, allowed="tests/: test-writer")
    if area == "src":
        if agent in CODING_AGENTS:
            return ALLOW
        return _wrong_agent(agent, target, allowed="src/: developer")
    if _is_doc(relative):
        if agent == "doku":
            return _ask(
                RULE_D3,
                f"Doku-Änderung durch `doku` ({target}): Freigabe im Dialog "
                "erforderlich; nur den vorher im Chat freigegebenen Text bestätigen.",
            )
        return _deny(
            RULE_D3,
            f"Versionierte Doku ({target}) schreibt nur der Subagent doku. "
            "Bitte an `doku` delegieren.",
        )
    if _is_guard_code(relative):
        if agent in CODING_AGENTS:
            return _ask(
                RULE_C1,
                f"{target} gehört zu den Guard-Skripten und braucht die Bestätigung des Nutzers.",
            )
        return _wrong_agent(agent, target, allowed="scripts/ und Hooks: developer")
    return ALLOW


def decide(
    payload: Mapping[str, object], *, project_dir: Path, current_branch: str | None
) -> Decision:
    """Bewertet einen PreToolUse-Payload; reine Funktion ohne Seiteneffekte.

    Wirft `ValueError` bei fehlenden Pflichtfeldern; `main` macht daraus einen Block (fail closed).
    """
    tool_name = payload.get("tool_name")
    if not isinstance(tool_name, str):
        raise ValueError("tool_name fehlt oder ist kein Text")
    if tool_name in SHELL_TOOLS:
        return _decide_shell(
            _command(payload), SHELL_DIALECTS[tool_name], current_branch=current_branch
        )
    if tool_name in FILE_TOOLS:
        cwd = payload.get("cwd")
        base_dir = cwd if isinstance(cwd, str) and cwd else str(project_dir)
        relative = _relative_to_project(
            _file_path(payload), base_dir=base_dir, project_dir=project_dir
        )
        if relative is None:
            return ALLOW
        return _decide_file(relative, _agent_type(payload))
    return ALLOW


# ---------------------------------------------------------------------------
# Ein- und Ausgabe
# ---------------------------------------------------------------------------


def _load_payload(raw: str) -> Mapping[str, object]:
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("Eingabe ist kein JSON-Objekt")
    return data


def _project_dir(payload: Mapping[str, object], environment: Mapping[str, str]) -> Path:
    from_environment = environment.get("CLAUDE_PROJECT_DIR")
    if from_environment:
        return Path(from_environment)
    cwd = payload.get("cwd")
    if isinstance(cwd, str) and cwd:
        return Path(cwd)
    raise ValueError("Projektverzeichnis unbekannt (CLAUDE_PROJECT_DIR und cwd fehlen)")


def _needs_branch(payload: Mapping[str, object]) -> bool:
    if payload.get("tool_name") not in SHELL_TOOLS:
        return False
    command = _tool_input(payload).get("command")
    return isinstance(command, str) and "git" in command.lower()


def _current_branch(project_dir: Path) -> str | None:
    """Aktueller Branch oder `None`, wenn git fehlt bzw. fehlschlägt."""
    git = shutil.which("git")
    if git is None:
        return None
    try:
        result = subprocess.run(  # noqa: S603  # feste Argumente, kein shell=True
            [git, "rev-parse", "--abbrev-ref", "HEAD"],
            cwd=project_dir,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    branch = result.stdout.strip()
    return branch if result.returncode == 0 and branch else None


def _log_target(payload: Mapping[str, object]) -> str:
    tool_input = _tool_input(payload)
    command = tool_input.get("command")
    target = command if isinstance(command, str) else _file_path(payload)
    if len(target) > LOG_TARGET_MAX_LENGTH:
        return target[:LOG_TARGET_MAX_LENGTH] + "…"
    return target


def _write_log(project_dir: Path, payload: Mapping[str, object], decision: Decision) -> None:
    entry = {
        "time": datetime.now(UTC).isoformat(),
        "rule": decision.rule,
        "action": decision.action,
        "agent_type": _agent_type(payload),
        "tool_name": payload.get("tool_name"),
        "target": _log_target(payload),
    }
    log_file = project_dir / ".claude" / "hook-log.jsonl"
    log_file.parent.mkdir(parents=True, exist_ok=True)
    with log_file.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry, ensure_ascii=False) + "\n")


def _warn(message: str) -> None:
    """Schreibt auf stderr immer als UTF-8, unabhängig von der Konsolen-Codepage (Windows)."""
    sys.stderr.buffer.write(f"{message}\n".encode())
    sys.stderr.flush()


def _run(raw_input: str, environment: Mapping[str, str]) -> int:
    payload = _load_payload(raw_input)
    project_dir = _project_dir(payload, environment)
    branch = _current_branch(project_dir) if _needs_branch(payload) else None
    decision = decide(payload, project_dir=project_dir, current_branch=branch)
    if decision.action == "allow":
        return 0
    output = {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": decision.action,
            "permissionDecisionReason": decision.reason,
        }
    }
    sys.stdout.write(json.dumps(output) + "\n")
    try:
        _write_log(project_dir, payload, decision)
    except OSError as error:
        # Die Entscheidung gilt auch ohne Log; ein Logfehler soll sie nicht aufheben.
        _warn(f"guard.py: Log konnte nicht geschrieben werden: {error}")
    return 0


def main() -> int:
    """Liest den Hook-Payload von stdin, gibt die Entscheidung aus und liefert den Exit-Code.

    Fail closed: Jeder Fehler (ungültiges JSON, fehlende Felder, Ausnahme) blockiert mit Exit 2.
    """
    try:
        raw_input = sys.stdin.buffer.read().decode("utf-8")
        return _run(raw_input, os.environ)
    except Exception as error:
        _warn(
            f"guard.py: Eingabe ungültig oder interner Fehler ({type(error).__name__}: {error}). "
            "Aufruf wird blockiert (fail closed)."
        )
        return 2


if __name__ == "__main__":
    sys.exit(main())
