"""Rückfrage an den Menschen über die Konsole (Spezifikation: docs/SPEC-SANDBOX.md, Abschnitt 5)."""

from __future__ import annotations

from collections.abc import Callable

from click_agent.domain.actions import ExecutableAction


def _print_flushed(text: str) -> None:
    print(text, flush=True)


class ConsoleHumanGate:
    def __init__(
        self,
        read_line: Callable[[str], str] = input,
        write: Callable[[str], None] = _print_flushed,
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

    def ask(self, question: str) -> str | None:
        """Frage ausgeben, eine Zeile lesen (docs/SPEC-RUECKFRAGE.md, Abschnitt 1)."""
        self._write(f"Rückfrage des Agenten: {question}")
        try:
            line = self._read_line("Antwort: ")
        except (EOFError, KeyboardInterrupt):
            return None
        return line.strip() or None
