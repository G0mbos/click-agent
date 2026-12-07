"""Schleifenerkennung (intern, Spezifikation: docs/SPEC-LAUFKERN.md, Abschnitt 6)."""

from __future__ import annotations

from dataclasses import dataclass

from click_agent.domain.actions import ExecutableAction


@dataclass(frozen=True)
class _Execution:
    action: ExecutableAction  # ohne `expectation`, die zählt für die Gleichheit nicht
    screen_changed: bool


class LoopDetector:
    """Schlägt an, wenn die letzten `threshold` ausgeführten Aktionen gleich sind und der
    Bildschirm sich bei keiner davon geändert hat.
    """

    def __init__(self, threshold: int) -> None:
        self._threshold = threshold
        self._recent: list[_Execution] = []

    def record(self, action: ExecutableAction, *, screen_changed: bool) -> bool:
        """Meldet eine ausgeführte Aktion; gibt `True` zurück, wenn eine Schleife erkannt wurde."""
        comparable = action.model_copy(update={"expectation": None})
        self._recent.append(_Execution(comparable, screen_changed))
        del self._recent[: -self._threshold]
        if len(self._recent) < self._threshold:
            return False
        return all(
            entry.action == comparable and not entry.screen_changed for entry in self._recent
        )
