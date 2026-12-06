"""Aufzeichnung als JSON-Zeilen (Spezifikation: docs/SPEC-SANDBOX.md, Abschnitt 7)."""

from __future__ import annotations

from pathlib import Path

from click_agent.core.protocols import RecordedEvent


class JsonlRecorder:
    def __init__(self, path: Path) -> None:
        self._path = path

    def append(self, event: RecordedEvent) -> None:
        line = event.model_dump_json() + "\n"
        # Binär, damit unter Windows kein `\r` entsteht; `with` flusht und schließt sofort.
        with self._path.open("ab") as file:
            file.write(line.encode("utf-8"))
