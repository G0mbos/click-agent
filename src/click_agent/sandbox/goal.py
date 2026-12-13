"""Zielprüfung über eine Datei, eine SQLite-Datei, die Zwischenablage oder den DOM.

Spezifikation: docs/SPEC-SANDBOX.md, Abschnitt 6, und docs/SPEC-RECHNER.md, Abschnitt 3.
"""

from __future__ import annotations

import sqlite3
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING

from click_agent.domain.task import Task
from click_agent.sandbox.commands import CommandError, CommandRunner
from click_agent.sandbox.dom import CdpPageReader, DomGoalCheck

if TYPE_CHECKING:
    from click_agent.cli import GoalSpec
    from click_agent.core.protocols import GoalCheck


class FileGoalCheck:
    def __init__(self, path: Path, contains: tuple[str, ...]) -> None:
        if not contains:
            raise ValueError("contains darf nicht leer sein")
        self._path = path
        self._contains = contains

    def check(self, task: Task) -> bool:
        try:
            content = self._path.read_text(encoding="utf-8")
        except (OSError, ValueError):
            return False
        return all(part in content for part in self._contains)


class SqliteGoalCheck:
    """Prüft eine SQLite-Datei nur lesend per SQL (Spezifikation: docs/SPEC-GNUCASH.md, 3).

    Je Check werden alle Ergebniszeilen zu einem Text (Spalten `|`, Zeilen `;`, NULL leer)
    und genau mit `equals` verglichen. Jede Ausnahme ergibt `False` (fail closed).
    """

    def __init__(
        self,
        path: Path,
        checks: Sequence[tuple[str, str] | tuple[str, str, Mapping[str, str]]],
        *,
        timeout: float = 2.0,
    ) -> None:
        if not checks:
            raise ValueError("checks darf nicht leer sein")
        self._path = path
        # Dritter Eintrag: gebundene benannte Parameter (SPEC-ZUORDNEN, 5), nie im SQL-Text.
        self._checks = tuple((c[0], c[1], dict(c[2]) if len(c) == 3 else {}) for c in checks)
        self._timeout = timeout

    def check(self, task: Task) -> bool:
        try:
            connection = sqlite3.connect(
                f"file:{self._path}?mode=ro", uri=True, timeout=self._timeout
            )
            try:
                connection.execute("PRAGMA query_only=ON")
                return all(
                    _rows_as_text(connection.execute(query, params).fetchall()) == equals
                    for query, equals, params in self._checks
                )
            finally:
                connection.close()
        except Exception:
            return False


def _rows_as_text(rows: Sequence[Sequence[object]]) -> str:
    return ";".join("|".join("" if value is None else str(value) for value in row) for row in rows)


class ClipboardGoalCheck:
    """Kopiert mit Strg+C den Anzeigewert des Programms und vergleicht ihn genau."""

    def __init__(
        self,
        runner: CommandRunner,
        window_class: str,
        expected: str,
        *,
        command_timeout: float = 5.0,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._runner = runner
        self._window_class = window_class
        self._expected = expected
        self._timeout = command_timeout
        self._sleep = sleep

    def check(self, task: Task) -> bool:
        try:
            return self._check()
        except CommandError:
            return False  # fail closed

    def _run(self, *argv: str) -> bytes:
        return self._runner.run(argv, timeout=self._timeout)

    def _copy_and_read(self, window_id: str) -> str | None:
        self._run("xdotool", "windowfocus", "--sync", window_id)
        self._run("xdotool", "key", "ctrl+c")
        self._sleep(0.3)
        raw = self._run("xclip", "-o", "-selection", "clipboard")
        try:
            return raw.decode("utf-8").strip()
        except UnicodeDecodeError:
            return None

    def _check(self) -> bool:
        # xclip bleibt im Hintergrund und würde die Pipes von `run` offen halten (Spez. 3).
        self._runner.run_detached(
            ("xclip", "-selection", "clipboard", "-i", "/dev/null"), timeout=self._timeout
        )
        found = self._run("xdotool", "search", "--onlyvisible", "--class", self._window_class)
        lines = found.decode("utf-8", errors="replace").split()
        if not lines:
            return False
        # Kurz nach dem Start kann ein zweites Fenster sichtbar sein: alle IDs probieren.
        return any(self._window_matches(window_id) for window_id in lines)

    def _window_matches(self, window_id: str) -> bool:
        try:
            text = self._copy_and_read(window_id)
            if text == "":
                text = self._copy_and_read(window_id)  # der erste Tastendruck kann verloren gehen
        except CommandError:
            return False
        return text == self._expected


def build_goal_check(spec: GoalSpec, runner: CommandRunner) -> GoalCheck:
    if spec.kind == "clipboard":
        return ClipboardGoalCheck(runner, spec.window_class, spec.equals)
    if spec.kind == "dom":
        return DomGoalCheck(CdpPageReader(spec.cdp_url), spec.heading, spec.lines)
    if spec.kind == "sqlite":
        return SqliteGoalCheck(
            Path(spec.path),
            tuple((check.query, check.equals, check.params) for check in spec.checks),
        )
    return FileGoalCheck(Path(spec.path), spec.contains)
