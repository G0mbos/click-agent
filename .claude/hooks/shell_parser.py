"""Zerlegt Shell-Befehle (Bash, PowerShell, cmd) in Befehlsteile aus Wörtern.

Wird von `guard.py` benutzt. Nur Python-Standardbibliothek.

Warum ein eigener Parser: `shlex` kennt weder PowerShell-Quoting noch Heredocs, und es
unterscheidet Trennzeichen in Anführungszeichen nicht von echten.

Aufbau:
    Dialect           Quoting-Regeln einer Shell (POSIX, POWERSHELL, CMD)
    Segment           Ergebnis: ein Befehlsteil mit Wörtern und angehängten Heredoc-Inhalten
    split_command()   Einstieg; wirft `UnverifiableCommandError` bei offenen Anführungszeichen
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field


class UnverifiableCommandError(Exception):
    """Der Befehl lässt sich nicht sicher prüfen (Regel G4, fail closed)."""


@dataclass(frozen=True)
class Dialect:
    """Quoting-Regeln einer Shell."""

    single_quotes: bool  # `'...'` ist ein Quote (cmd kennt es nicht)
    backslash_escapes: bool  # `\` schützt Sonderzeichen (POSIX)
    backtick_escapes: bool  # `` ` `` schützt das nächste Zeichen (PowerShell)
    doubled_quotes: bool  # `''` in `'...'` bzw. `""` in `"..."` ist ein Zeichen (PowerShell)
    heredocs: bool  # `<<EOF` (POSIX)
    here_strings: bool  # `@' ... '@` (PowerShell)


POSIX = Dialect(True, True, False, False, True, False)
POWERSHELL = Dialect(True, False, True, True, False, True)
CMD = Dialect(False, False, False, False, False, False)

_SEPARATORS = frozenset(";&()")  # beenden einen Befehlsteil (zusammen mit `|` und Zeilenumbruch)
_BLANKS = frozenset(" \t\r")
# Der Backslash schützt nur diese Zeichen; sonst bleibt er stehen (Windows-Pfade).
_ESCAPABLE = frozenset(" \t\"'\\;&|()")
_ESCAPABLE_IN_DOUBLE_QUOTES = frozenset('"\\')
_HEREDOC_DELIMITER_END = frozenset(" \t\r\n;&|()<>")
_HERE_STRING_OPENER = re.compile(r"@(['\"])[ \t]*\r?\n")


@dataclass
class Segment:
    """Ein Befehlsteil (zwischen `;`, `&&`, `|`, Zeilenumbruch).

    `documents` sind Heredocs bzw. Here-Strings, die an diesem Teil hängen. `piped` heißt: Die
    Eingabe kommt aus dem Befehlsteil davor (`a | b`).
    """

    piped: bool = False
    words: list[str] = field(default_factory=list)
    documents: list[str] = field(default_factory=list)

    @property
    def is_empty(self) -> bool:
        return not self.words and not self.documents


@dataclass
class _PendingHeredoc:
    delimiter: str
    strip_tabs: bool
    owner: Segment


class _Scanner:
    """Liest einen Befehl Zeichen für Zeichen und baut die Segmente."""

    def __init__(self, command: str, dialect: Dialect) -> None:
        self._text = command
        self._dialect = dialect
        self._index = 0
        self._segments = [Segment()]
        self._word: list[str] = []
        self._in_word = False
        self._pending: list[_PendingHeredoc] = []

    def scan(self) -> list[Segment]:
        while self._index < len(self._text):
            self._step()
        self._end_word()
        return [segment for segment in self._segments if not segment.is_empty]

    # -- Wörter und Befehlsteile ------------------------------------------------------------

    def _add_to_word(self, text: str) -> None:
        self._in_word = True
        self._word.append(text)

    def _end_word(self) -> None:
        if self._in_word:
            self._segments[-1].words.append("".join(self._word))
            self._word.clear()
            self._in_word = False

    def _break(self, *, piped: bool) -> None:
        """Beendet den Befehlsteil; ein leerer Teil bleibt bestehen (`a |` + Zeilenumbruch)."""
        self._end_word()
        current = self._segments[-1]
        if not current.is_empty:
            self._segments.append(Segment(piped=piped))
        elif piped:
            current.piped = True

    # -- ein Schritt ---------------------------------------------------------------------------

    def _peek(self, offset: int = 1) -> str:
        position = self._index + offset
        return self._text[position] if position < len(self._text) else ""

    def _step(self) -> None:
        char = self._text[self._index]
        following = self._peek()
        if char == '"' or (char == "'" and self._dialect.single_quotes):
            self._read_quoted(char)
        elif self._escapes_next(char, following, in_double_quotes=False):
            self._add_escaped(following)
        elif char == "<" and following == "<" and self._dialect.heredocs and self._peek(2) != "<":
            self._read_heredoc_operator()
        elif char == "@" and self._dialect.here_strings and not self._in_word:
            self._read_here_string_or_plain_char()
        elif char in _BLANKS:
            self._end_word()
            self._index += 1
        elif char == "\n":
            self._break(piped=False)
            self._index += 1
            self._read_pending_heredocs()
        elif char == "|":
            self._read_pipe(following)
        elif char in _SEPARATORS:
            self._break(piped=False)
            self._index += 1
        else:
            self._add_to_word(char)
            self._index += 1

    def _escapes_next(self, char: str, following: str, *, in_double_quotes: bool) -> bool:
        """Schützt `char` (Backslash bzw. Backtick) das folgende Zeichen?"""
        if char == "\\" and self._dialect.backslash_escapes:
            return following in (_ESCAPABLE_IN_DOUBLE_QUOTES if in_double_quotes else _ESCAPABLE)
        return char == "`" and self._dialect.backtick_escapes and bool(following)

    def _add_escaped(self, escaped: str) -> None:
        self._add_to_word(escaped)
        self._index += 2

    def _read_pipe(self, following: str) -> None:
        if following == "|":  # `||` ist kein Pipe
            self._break(piped=False)
            self._index += 2
        else:
            self._break(piped=True)
            self._index += 1

    def _read_quoted(self, quote: str) -> None:
        """Liest bis zum schließenden Anführungszeichen; sonst `UnverifiableCommandError`."""
        self._add_to_word("")  # leeres Quote (`""`) ist trotzdem ein Wort
        self._index += 1
        dialect = self._dialect
        while self._index < len(self._text):
            char = self._text[self._index]
            following = self._peek()
            if char == quote:
                if dialect.doubled_quotes and following == quote:
                    self._word.append(quote)
                    self._index += 2
                    continue
                self._index += 1
                return
            if quote == '"' and self._escapes_next(char, following, in_double_quotes=True):
                self._word.append(following)
                self._index += 2
                continue
            self._word.append(char)
            self._index += 1
        raise UnverifiableCommandError("Anführungszeichen im Befehl nicht geschlossen")

    # -- Heredocs (POSIX) -----------------------------------------------------------------------

    def _read_heredoc_operator(self) -> None:
        """Liest `<<[-]WORT`; der Inhalt folgt erst nach dem Ende der Zeile."""
        self._end_word()
        self._index += 2
        strip_tabs = self._peek(0) == "-"
        if strip_tabs:
            self._index += 1
        while self._peek(0) in (" ", "\t"):
            self._index += 1
        delimiter = self._read_heredoc_delimiter()
        self._pending.append(_PendingHeredoc(delimiter, strip_tabs, self._segments[-1]))

    def _read_heredoc_delimiter(self) -> str:
        quote = self._peek(0)
        if quote in ("'", '"'):
            end = self._text.find(quote, self._index + 1)
            if end == -1:
                raise UnverifiableCommandError("Anführungszeichen im Befehl nicht geschlossen")
            delimiter = self._text[self._index + 1 : end]
            self._index = end + 1
            return delimiter
        start = self._index
        while self._index < len(self._text) and self._text[self._index] not in (
            _HEREDOC_DELIMITER_END
        ):
            self._index += 1
        return self._text[start : self._index]

    def _read_pending_heredocs(self) -> None:
        """Liest die Inhalte der Heredocs der gerade beendeten Zeile (Index steht nach `\\n`)."""
        for pending in self._pending:
            pending.owner.documents.append(self._read_heredoc_body(pending))
        self._pending.clear()

    def _read_heredoc_body(self, pending: _PendingHeredoc) -> str:
        lines: list[str] = []
        while self._index < len(self._text):
            line_end = self._text.find("\n", self._index)
            if line_end == -1:
                line_end = len(self._text)
            line = self._text[self._index : line_end]
            self._index = line_end + 1
            candidate = line.rstrip("\r")
            if pending.strip_tabs:
                candidate = candidate.lstrip("\t")
            if candidate == pending.delimiter:
                break
            lines.append(line)
        return "\n".join(lines)

    # -- Here-Strings (PowerShell) ---------------------------------------------------------------

    def _read_here_string_or_plain_char(self) -> None:
        opener = _HERE_STRING_OPENER.match(self._text, self._index)
        if opener is not None:
            quote = opener.group(1)
            body_start = opener.end()
            terminator = self._text.find(f"\n{quote}@", body_start - 1)
            if terminator != -1:
                self._segments[-1].documents.append(
                    self._text[body_start : max(terminator, body_start)]
                )
                self._index = terminator + 3
                return
        self._add_to_word("@")
        self._index += 1


def split_command(command: str, dialect: Dialect) -> list[Segment]:
    """Zerlegt einen Shell-Befehl in Befehlsteile.

    Text in Anführungszeichen bleibt ein Wort und kann keinen Befehlsteil beenden. Heredocs und
    Here-Strings landen in `Segment.documents`, nicht als Wörter. Unbalancierte Anführungszeichen
    lösen `UnverifiableCommandError` aus (fail closed).
    """
    return _Scanner(command, dialect).scan()
