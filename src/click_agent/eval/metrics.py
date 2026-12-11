"""Kennzahlen eines Laufs aus seiner Ereignisdatei (docs/SPEC-MESSREIHE.md, Abschnitt 3.1).

Rein: kein Seiteneffekt außer dem Lesen der Datei.

Festlegungen (wo die Spezifikation offen ist):
- `EndState` nutzt die echten Werte von `RunState` (klein geschrieben) plus `"ungueltig"`.
- `task_id` kommt aus dem Dateinamen `events-<aufgabe>-<JJJJMMTT-hhmmss>.jsonl`.
- `end_event` ist das Ereignis des letzten Eintrags, wenn dieser in einen Endzustand führt;
  bei `"ungueltig"` ist es `None`.
- Ungültig ist eine Datei, wenn sie leer ist, eine Zeile kein gültiges `RecordedEvent` ist
  (auch eine abgeschnittene letzte Zeile) oder der letzte Eintrag in keinen Endzustand führt.
  Es gibt dann keine Exception.
- Auch bei ungültigen Dateien werden Kosten und Tokens über alle gültigen Zeilen summiert,
  damit der Kostendeckel bereits verbrauchtes Geld mitzählt (fail closed).
- `steps` ist das Feld `step` des letzten gültigen Eintrags (0 bei leerer Datei).
- `duration_s` ist letzter minus erster Zeitstempel der gültigen Einträge (0 bei leerer Datei).
- `actions` zählt die Ereignisse `executed`. Eine Aktion ist `stalled`, wenn der nächste
  Eintrag, der VERIFY verlässt, denselben (nicht leeren) Fingerabdruck trägt wie ihr
  `executed`-Eintrag (dort steht der Bildschirm vorher, nach VERIFY der Bildschirm nachher).
- Infrastrukturfehler (`is_infrastructure_failure`): Endereignis `too_many_faults` oder
  `crash`. Ein Modell- oder Verbindungsfehler (z. B. Tunnel weg) wird im Kern zu `fault` und
  nach mehreren Fehlern zu `too_many_faults`; ein Absturz zu `crash`.
"""

from __future__ import annotations

import re
from decimal import Decimal
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, ValidationError

from click_agent.core.protocols import RecordedEvent
from click_agent.core.state_machine import RunEvent, RunState

type EndState = Literal["erfolg", "braucht_input", "fehlgeschlagen", "abgebrochen", "ungueltig"]

INFRASTRUCTURE_EVENTS: frozenset[str] = frozenset({"too_many_faults", "crash"})

_END_STATE_OF: dict[RunState, EndState] = {
    RunState.ERFOLG: "erfolg",
    RunState.BRAUCHT_INPUT: "braucht_input",
    RunState.FEHLGESCHLAGEN: "fehlgeschlagen",
    RunState.ABGEBROCHEN: "abgebrochen",
}
_FILE_NAME = re.compile(r"^events-(?P<task>.+)-\d{8}-\d{6}$")


class RunResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    task_id: str
    end_state: EndState
    end_event: str | None
    steps: int
    duration_s: float
    cost_usd: Decimal
    input_tokens: int
    output_tokens: int
    actions: int
    stalled_actions: int


def task_id_of(path: Path) -> str:
    match = _FILE_NAME.match(path.stem)
    return match["task"] if match else path.stem


def invalid_result(task_id: str) -> RunResult:
    """Ergebnis für einen Lauf ohne auswertbare Ereignisdatei (Nullwerte)."""
    return RunResult(
        task_id=task_id,
        end_state="ungueltig",
        end_event=None,
        steps=0,
        duration_s=0.0,
        cost_usd=Decimal(0),
        input_tokens=0,
        output_tokens=0,
        actions=0,
        stalled_actions=0,
    )


def _parse_lines(path: Path) -> tuple[list[RecordedEvent], bool]:
    """Alle gültigen Zeilen und ob mindestens eine Zeile kaputt war."""
    try:
        text = path.read_bytes().decode("utf-8", errors="replace")
    except OSError:
        return [], True
    events: list[RecordedEvent] = []
    broken = False
    for line in text.splitlines():
        if not line.strip():
            continue
        try:
            events.append(RecordedEvent.model_validate_json(line))
        except ValidationError:
            broken = True
    return events, broken


def _count_actions(events: list[RecordedEvent]) -> tuple[int, int]:
    actions = 0
    stalled = 0
    before: str | None = None
    pending = False
    for event in events:
        if event.event is RunEvent.EXECUTED:
            actions += 1
            before = event.fingerprint
            pending = True
        elif pending and event.from_state is RunState.VERIFY:
            if before and event.fingerprint == before:
                stalled += 1
            pending = False
    return actions, stalled


def read_run(path: Path) -> RunResult:
    """Liest eine Ereignisdatei; kaputte oder unvollständige Dateien ergeben `"ungueltig"`."""
    events, broken = _parse_lines(path)
    task_id = task_id_of(path)
    if not events:
        return invalid_result(task_id)
    last = events[-1]
    end_state = None if broken else _END_STATE_OF.get(last.to_state)
    usages = [event.usage for event in events if event.usage is not None]
    actions, stalled = _count_actions(events)
    return RunResult(
        task_id=task_id,
        end_state=end_state or "ungueltig",
        end_event=last.event.value if end_state else None,
        steps=last.step,
        duration_s=last.timestamp - events[0].timestamp,
        cost_usd=sum((usage.cost_usd for usage in usages), Decimal(0)),
        input_tokens=sum(usage.input_tokens for usage in usages),
        output_tokens=sum(usage.output_tokens for usage in usages),
        actions=actions,
        stalled_actions=stalled,
    )


def is_infrastructure_failure(result: RunResult) -> bool:
    """True, wenn der Lauf an Modell, Verbindung oder Absturz scheiterte (siehe Modul-Doc)."""
    return result.end_event in INFRASTRUCTURE_EVENTS
