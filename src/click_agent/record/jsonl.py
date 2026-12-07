"""Aufzeichnung als JSON-Zeilen (Spezifikation: docs/SPEC-SANDBOX.md, Abschnitt 7)."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from click_agent.core.protocols import RecordedEvent


def events_path(out: Path, task_id: str, now: datetime) -> Path:
    """Eine Ereignisdatei pro Lauf (docs/SPEC-RUECKFRAGE.md, Abschnitt 2)."""
    return out / f"events-{task_id}-{now:%Y%m%d-%H%M%S}.jsonl"


class JsonlRecorder:
    def __init__(self, path: Path) -> None:
        self._path = path

    def append(self, event: RecordedEvent) -> None:
        line = event.model_dump_json() + "\n"
        # Binär, damit unter Windows kein `\r` entsteht; `with` flusht und schließt sofort.
        with self._path.open("ab") as file:
            file.write(line.encode("utf-8"))
