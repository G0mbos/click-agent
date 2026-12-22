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


class CycleDetector:
    """Erkennt Rückkehren des Bildschirms in einen früheren Zustand (docs/SPEC-ZYKLUS.md)."""

    def __init__(self, window: int, limit: int, span: int) -> None:
        self._window = window
        self._limit = limit
        self._span = span
        self._states: list[str] = []
        self._actions: list[ExecutableAction] = []
        self._seen: set[tuple[ExecutableAction, ...]] = set()
        self._repeated_at: list[int] = []  # Aktionsnummern wiederholter Rückkehren

    def record(
        self, action: ExecutableAction, *, before: str, after: str
    ) -> tuple[int, bool] | None:
        """Meldet eine ausgeführte Aktion.

        Gibt bei einer Rückkehr `(k, ende)` zurück, sonst `None`. `ende` ist `True`, wenn
        genug wiederholte Rückkehren im Fenster liegen.
        """
        if not self._states:
            self._states.append(before)
        self._states.append(after)
        self._actions.append(action.model_copy(update={"expectation": None}))
        n = len(self._states) - 1
        if after == self._states[n - 1]:
            return None
        k = next(
            (k for k in range(2, min(self._window, n) + 1) if self._states[n - k] == after),
            None,
        )
        if k is None:
            return None
        sequence = tuple(self._actions[n - k : n])
        if sequence in self._seen:
            self._repeated_at.append(n)
        self._seen.add(sequence)
        recent = [i for i in self._repeated_at if i > n - self._span]
        return k, len(recent) >= self._limit
