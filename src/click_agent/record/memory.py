"""Aufzeichnung im Speicher (Spezifikation: docs/SPEC-LAUFKERN.md, Abschnitt 7)."""

from __future__ import annotations

from click_agent.core.protocols import RecordedEvent


class InMemoryRecorder:
    """Hält die Ereignisse eines Laufs im Speicher."""

    def __init__(self) -> None:
        self._events: list[RecordedEvent] = []

    @property
    def events(self) -> tuple[RecordedEvent, ...]:
        return tuple(self._events)

    def append(self, event: RecordedEvent) -> None:
        self._events.append(event)
