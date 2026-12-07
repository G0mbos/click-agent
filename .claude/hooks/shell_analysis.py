"""Findet alle `git`-Aufrufe in einem Shell-Befehl, auch in verschachtelten Shells.

Wird von `guard.py` benutzt. Nur Python-Standardbibliothek.

Aufbau:
    scan_command()  Einstieg: zerlegt den Befehl und läuft rekursiv in Shell-Hüllen
                    (`bash -c`, `pwsh -Command`, `cmd /c`, `eval`, `iex`, `xargs`, Heredocs).
    UnverifiableCommandError (aus shell_parser) bedeutet: nicht prüfbar, der Guard verweigert (G4).
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field

from shell_parser import (
    CMD,
    POSIX,
    POWERSHELL,
    Dialect,
    Segment,
    UnverifiableCommandError,
    split_command,
)

MAX_NESTING_DEPTH = 3  # eine Shell-Hülle = eine Ebene

_WRAPPERS = frozenset(
    {"export", "env", "command", "sudo", "nohup", "time", "exec", "if", "while", "until", "then"}
    | {"do", "else", "!"}
)
_ASSIGNMENT = re.compile(r"^\$?(env:)?[A-Za-z_]\w*=")
_SKIP_VARIABLE = re.compile(r"^(\$env:)?SKIP(=|$)", re.IGNORECASE)
_CMD_SKIP_ASSIGNMENT = re.compile(r"^SKIP=", re.IGNORECASE)
_GLOBAL_OPTIONS_WITH_VALUE = frozenset(
    {"-C", "--git-dir", "--work-tree", "--namespace", "--super-prefix"}
)

_POSIX_SHELLS = frozenset({"bash", "sh", "zsh", "dash"})
_POWERSHELLS = frozenset({"pwsh", "powershell"})
_POWERSHELL_EXPRESSIONS = frozenset({"iex", "invoke-expression"})
_POSIX_OPTIONS_WITH_VALUE = frozenset({"-o", "+o", "-O", "+O"})
_ENCODED_COMMAND = "encodedcommand"  # `-ec` ist der Alias, jedes Präfix gilt ebenfalls
_POWERSHELL_PARAMETERS_WITH_VALUE = (
    "executionpolicy",
    "windowstyle",
    "inputformat",
    "outputformat",
    "version",
    "configurationname",
    "workingdirectory",
    "settingsfile",
    "custompipename",
)
_PYTHONS = frozenset({"python", "python3", "py"})
_PYTHON_OPTIONS_WITH_VALUE = frozenset({"-X", "-W", "-c"})
_CMD_SPECIAL = frozenset(" \t;&|()<>\n")
_XARGS_OPTIONS_WITH_VALUE = frozenset({"-n", "-I", "-L", "-P", "-s", "-d", "-E", "-a"})


@dataclass(frozen=True)
class GitCall:
    """Ein `git`-Aufruf: Unterbefehl, seine Argumente und per `-c` gesetzte Konfiguration."""

    subcommand: str
    args: tuple[str, ...]
    config_keys: tuple[str, ...]


@dataclass
class Scan:
    """Ergebnis: git-Aufrufe, mutmut-Unterbefehle und ob irgendwo im Befehl `SKIP` gesetzt wird."""

    calls: list[GitCall] = field(default_factory=list)
    mutmut_subcommands: list[str] = field(default_factory=list)
    skip_is_set: bool = False


@dataclass(frozen=True)
class _ShellInvocation:
    """Was eine Shell ausführt: den Text hinter `-c`/`-Command`, sonst ihre Standardeingabe."""

    command: str | None
    reads_stdin: bool


def scan_command(command: str, dialect: Dialect) -> Scan:
    """Sammelt die git-Aufrufe des Befehls und seiner verschachtelten Shells.

    Wirft `UnverifiableCommandError`, wenn etwas nicht prüfbar ist (zu tief verschachtelt, kodiert,
    Pipe unbekannter Eingabe in eine Shell, unbalancierte Anführungszeichen).
    """
    scan = Scan()
    _scan_nested(command, dialect, depth=0, scan=scan)
    return scan


# ---------------------------------------------------------------------------
# Befehlsteile durchlaufen
# ---------------------------------------------------------------------------


def _scan_nested(command: str, dialect: Dialect, *, depth: int, scan: Scan) -> None:
    if depth > MAX_NESTING_DEPTH:
        raise UnverifiableCommandError(
            f"Shells sind tiefer als {MAX_NESTING_DEPTH} Ebenen verschachtelt"
        )
    segments = split_command(command, dialect)
    for position, segment in enumerate(segments):
        source = segments[position - 1] if segment.piped and position > 0 else None
        _scan_segment(segment, source, depth=depth, scan=scan)


def _executable_name(token: str) -> str:
    name = re.split(r"[/\\]", token)[-1].lower()
    return name.removesuffix(".exe")


def _command_index(words: Sequence[str]) -> tuple[int, bool]:
    """Index des eigentlichen Befehlsworts (nach Wrappern, Zuweisungen) und ob SKIP gesetzt wird."""
    skip_is_set = False
    index = 0
    while index < len(words):
        word = words[index]
        is_skip = bool(_SKIP_VARIABLE.match(word))
        if word not in _WRAPPERS and not is_skip and not _ASSIGNMENT.match(word):
            break
        skip_is_set = skip_is_set or is_skip
        index += 1
    return index, skip_is_set


def _scan_segment(segment: Segment, source: Segment | None, *, depth: int, scan: Scan) -> None:
    words = segment.words
    index, sets_skip = _command_index(words)
    scan.skip_is_set = scan.skip_is_set or sets_skip
    if index >= len(words):
        return
    name = _executable_name(words[index])
    arguments = words[index + 1 :]
    subcommand = _mutmut_subcommand(name, arguments)
    if subcommand is not None:
        scan.mutmut_subcommands.append(subcommand)
    if name == "git":
        scan.calls.append(_parse_git_call(words[index:]))
    elif name == "set":  # cmd: `set SKIP=...`
        scan.skip_is_set = scan.skip_is_set or any(
            _CMD_SKIP_ASSIGNMENT.match(argument) for argument in arguments[:1]
        )
    elif name == "eval":
        text = _join_with_documents(arguments, segment)
        _scan_nested(text, POSIX, depth=depth + 1, scan=scan)
    elif name in _POWERSHELL_EXPRESSIONS:
        _scan_expression(segment, arguments, source, depth=depth, scan=scan)
    elif name in _POSIX_SHELLS or name in _POWERSHELLS:
        _scan_shell(name, segment, arguments, source, depth=depth, scan=scan)
    elif name == "cmd":
        _scan_cmd(arguments, depth=depth, scan=scan)
    elif name == "xargs":
        rest = _after_xargs_options(arguments)
        _scan_segment(Segment(words=list(rest)), None, depth=depth, scan=scan)


def _mutmut_subcommand(name: str, arguments: Sequence[str]) -> str | None:
    """Erster Unterbefehl, wenn der Befehl mutmut aufruft (direkt, `uv run`, `python -m`)."""
    if name == "uv":
        if "run" not in arguments:
            return None
        rest = arguments[arguments.index("run") + 1 :]
        position = next((i for i, word in enumerate(rest) if not word.startswith("-")), None)
        if position is None:
            return None
        return _mutmut_subcommand(_executable_name(rest[position]), rest[position + 1 :])
    if name in _PYTHONS:
        position = 0
        while position < len(arguments) and arguments[position] != "-m":
            if not arguments[position].startswith("-"):
                return None  # Skript statt Modul
            position += 2 if arguments[position] in _PYTHON_OPTIONS_WITH_VALUE else 1
        module = arguments[position + 1 : position + 2]
        if not module or _executable_name(module[0]) != "mutmut":
            return None
        return _first_argument(arguments[position + 2 :])
    if name == "mutmut":
        return _first_argument(arguments)
    return None


def _first_argument(arguments: Sequence[str]) -> str | None:
    return arguments[0] if arguments else None


def _join_with_documents(arguments: Sequence[str], segment: Segment) -> str:
    return " ".join([*arguments, *segment.documents])


def _scan_expression(
    segment: Segment, arguments: Sequence[str], source: Segment | None, *, depth: int, scan: Scan
) -> None:
    """`iex`/`Invoke-Expression`: Argumente, Here-String oder Pipe-Eingabe sind der Befehl."""
    if arguments or segment.documents:
        text = _join_with_documents(arguments, segment)
        _scan_nested(text, POWERSHELL, depth=depth + 1, scan=scan)
    else:
        _scan_stdin(segment, source, POWERSHELL, depth=depth, scan=scan)


def _scan_shell(
    name: str,
    segment: Segment,
    arguments: Sequence[str],
    source: Segment | None,
    *,
    depth: int,
    scan: Scan,
) -> None:
    is_powershell = name in _POWERSHELLS
    invocation = (
        _powershell_invocation(arguments) if is_powershell else _posix_invocation(arguments)
    )
    dialect = POWERSHELL if is_powershell else POSIX
    if invocation.command is not None:
        _scan_nested(invocation.command, dialect, depth=depth + 1, scan=scan)
    if invocation.reads_stdin:
        _scan_stdin(segment, source, dialect, depth=depth, scan=scan)


def _scan_stdin(
    segment: Segment, source: Segment | None, dialect: Dialect, *, depth: int, scan: Scan
) -> None:
    """Die Eingabe einer Shell: Heredocs sind prüfbar, andere Pipes nicht."""
    documents = list(segment.documents)
    if segment.piped:
        piped_documents = source.documents if source is not None else []
        if not piped_documents and not documents:
            raise UnverifiableCommandError("Eine Pipe mit unbekannter Eingabe geht in eine Shell")
        documents += piped_documents
    for document in documents:
        _scan_nested(document, dialect, depth=depth + 1, scan=scan)


def _posix_invocation(words: Sequence[str]) -> _ShellInvocation:
    """`bash [Optionen] -c BEFEHL`, `bash SKRIPT` oder `bash` bzw. `bash -s` (liest stdin)."""
    index = 0
    while index < len(words):
        word = words[index]
        if word in _POSIX_OPTIONS_WITH_VALUE:
            index += 2
            continue
        if word == "--" or not word.startswith(("-", "+")):
            return _ShellInvocation(None, reads_stdin="s" in _short_letters(words[:index]))
        if not word.startswith("--") and "c" in word[1:]:
            command = words[index + 1] if index + 1 < len(words) else None
            return _ShellInvocation(command, reads_stdin=False)
        index += 1
    return _ShellInvocation(None, reads_stdin=True)


def _short_letters(options: Sequence[str]) -> str:
    return "".join(word[1:] for word in options if word.startswith("-") and word[1:2] != "-")


def _powershell_invocation(words: Sequence[str]) -> _ShellInvocation:
    """PowerShell-Parameter dürfen abgekürzt werden; kodierte Befehle sind nicht prüfbar."""
    index = 0
    while index < len(words):
        word = words[index]
        if not word.startswith("-") or len(word) == 1:
            return _powershell_command(words[index:])  # erstes Positionsargument = Befehl
        parameter = word[1:].split(":")[0].lower()
        if parameter == "ec" or _ENCODED_COMMAND.startswith(parameter):
            raise UnverifiableCommandError("kodierter PowerShell-Befehl (-EncodedCommand)")
        if "command".startswith(parameter):
            return _powershell_command(words[index + 1 :])
        if "file".startswith(parameter):
            return _ShellInvocation(None, reads_stdin=False)
        takes_value = any(name.startswith(parameter) for name in _POWERSHELL_PARAMETERS_WITH_VALUE)
        index += 2 if takes_value else 1
    return _ShellInvocation(None, reads_stdin=True)


def _powershell_command(words: Sequence[str]) -> _ShellInvocation:
    text = " ".join(words)
    if text == "-":
        return _ShellInvocation(None, reads_stdin=True)
    return _ShellInvocation(text if words else None, reads_stdin=not words)


def _scan_cmd(arguments: Sequence[str], *, depth: int, scan: Scan) -> None:
    """`cmd /c` bzw. `/k`: der Rest der Argumente ist die Befehlszeile."""
    for position, argument in enumerate(arguments):
        if argument.lower() in ("/c", "/k"):
            _scan_nested(_cmd_line(arguments[position + 1 :]), CMD, depth=depth + 1, scan=scan)
            return


def _cmd_line(words: Sequence[str]) -> str:
    """Befehlszeile für cmd: ein einzelnes Argument gilt als ganze Zeile (`cmd /c "a b"`)."""
    if len(words) == 1:
        return words[0]
    return " ".join(_quote_for_cmd(word) for word in words)


def _quote_for_cmd(word: str) -> str:
    """Setzt Wörter mit Leerzeichen oder Trennzeichen wieder in Anführungszeichen (wie Windows)."""
    if not word or any(char in _CMD_SPECIAL for char in word):
        return f'"{word}"'
    return word


def _after_xargs_options(arguments: Sequence[str]) -> Sequence[str]:
    index = 0
    while index < len(arguments) and arguments[index].startswith("-"):
        takes_value = arguments[index] in _XARGS_OPTIONS_WITH_VALUE
        index += 2 if takes_value else 1
    return arguments[index:]


# ---------------------------------------------------------------------------
# git-Aufruf lesen
# ---------------------------------------------------------------------------


def _parse_git_call(words: Sequence[str]) -> GitCall:
    """Liest `git [globale Optionen] Unterbefehl Argumente`; `words[0]` ist `git`."""
    config_keys: list[str] = []
    index = 1
    while index < len(words) and words[index].startswith("-"):
        option = words[index]
        value = words[index + 1] if index + 1 < len(words) else ""
        if option in ("-c", "--config-env"):
            config_keys.append(value.split("=")[0].lower())
            index += 2
        elif option.startswith("--config-env="):
            config_keys.append(option.split("=")[1].lower())
            index += 1
        elif option.startswith("-c") and not option.startswith("--"):
            config_keys.append(option[2:].split("=")[0].lower())  # angehängt: `-ccore.x=y`
            index += 1
        elif option in _GLOBAL_OPTIONS_WITH_VALUE:
            index += 2
        else:
            index += 1
    subcommand = words[index] if index < len(words) else ""
    return GitCall(subcommand, tuple(words[index + 1 :]), tuple(config_keys))
