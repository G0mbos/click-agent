"""Aufzeichnung im Speicher (Spezifikation: docs/SPEC-LAUFKERN.md, Abschnitt 7). Platzhalter."""

from __future__ import annotations

from click_agent.core.protocols import RecordedEvent


class InMemoryRecorder:
    """Hält die Ereignisse eines Laufs im Speicher."""

    @property
    def events(self) -> tuple[RecordedEvent, ...]:
        raise NotImplementedError

    def append(self, event: RecordedEvent) -> None:
        raise NotImplementedError
