"""Eine Ereignisdatei pro Lauf (Spezifikation: docs/SPEC-RUECKFRAGE.md, Abschnitt 2).

`out/events-<task_id>-<JJJJMMTT-HHMMSS>.jsonl`, als reine Funktion `events_path`.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from click_agent.record.jsonl import events_path


def test_events_path_has_task_id_and_timestamp() -> None:
    out = Path("out")
    path = events_path(out, "rechner", datetime(2026, 12, 7, 9, 5, 3))
    assert path == out / "events-rechner-20261207-090503.jsonl"
