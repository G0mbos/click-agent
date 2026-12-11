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

from decimal import Decimal
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

type EndState = Literal["erfolg", "braucht_input", "fehlgeschlagen", "abgebrochen", "ungueltig"]

INFRASTRUCTURE_EVENTS: frozenset[str] = frozenset({"too_many_faults", "crash"})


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


def read_run(path: Path) -> RunResult:
    """Liest eine Ereignisdatei; kaputte oder unvollständige Dateien ergeben `"ungueltig"`."""
    raise NotImplementedError


def is_infrastructure_failure(result: RunResult) -> bool:
    """True, wenn der Lauf an Modell, Verbindung oder Absturz scheiterte (siehe Modul-Doc)."""
    raise NotImplementedError
