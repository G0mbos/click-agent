"""Rückfrage an den Menschen über die Konsole (Spezifikation: docs/SPEC-SANDBOX.md, Abschnitt 5)."""

from __future__ import annotations

from collections.abc import Callable

from click_agent.domain.actions import ExecutableAction


class ConsoleHumanGate:
    def __init__(
        self,
        read_line: Callable[[str], str] = input,
        write: Callable[[str], None] = print,
    ) -> None:
        self._read_line = read_line
        self._write = write

    def confirm(self, action: ExecutableAction, reason: str) -> bool:
        self._write(f"Rückfrage: Soll diese Aktion ausgeführt werden? {action.model_dump_json()}")
        self._write(f"Grund: {reason}")
        try:
            answer = self._read_line("Antwort (ja/nein): ")
        except (EOFError, KeyboardInterrupt):
            return False
        return answer.strip().lower() == "ja"
