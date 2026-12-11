"""Zusammenfassung pro (Modell, Aufgabe) und je Modell gesamt (docs/SPEC-MESSREIHE.md, 3.2).

Festlegungen (wo die Spezifikation offen ist):
- `runs` zählt alle Läufe mit Status `done`, auch ungültige; übersprungene nicht.
- `success_rate` = Erfolge / `runs`; `None`, wenn `runs` 0 ist.
- `duration`, `steps` (und die `_success`-Varianten) über alle `done`-Läufe außer ungültigen;
  der Median ist der von `statistics.median` (bei gerader Anzahl Mittel der beiden mittleren).
- `cost_total` summiert alle `done`-Läufe einschließlich ungültiger (das Geld ist ausgegeben).
- `cost_per_success` = `cost_total` / Erfolge; `None` bei 0 Erfolgen.
- `stall_ratio` = Summe `stalled_actions` / Summe `actions` über alle `done`-Läufe;
  `None`, wenn keine Aktion ausgeführt wurde.
- `end_events` zählt das Endereignis jedes `done`-Laufs; ungültige Läufe unter dem Schlüssel
  `"ungueltig"`. Die Summe der Werte ist damit immer `runs`.
- Reihenfolge: Modelle in der Reihenfolge ihres ersten Auftretens in `runs`; je Modell zuerst
  die Aufgaben in der Reihenfolge ihres ersten Auftretens, danach die Gesamtzeile
  (`task_id=None`).
"""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from click_agent.eval.metrics import RunResult
from click_agent.model_choice import ModelChoice

UNGUELTIG_KEY = "ungueltig"


class SeriesRun(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    model: ModelChoice
    task_id: str
    repeat: int = Field(ge=1)
    status: Literal["done", "skipped_cost"]
    result: RunResult | None  # None genau bei skipped_cost


class Stats(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    median: float | None
    min: float | None
    max: float | None


class Summary(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    model: ModelChoice
    task_id: str | None  # None = Gesamtzeile des Modells
    runs: int
    successes: int
    success_rate: float | None
    invalid: int
    skipped_cost: int
    infrastructure: int
    duration: Stats
    duration_success: Stats
    steps: Stats
    steps_success: Stats
    cost_total: Decimal
    cost_per_success: Decimal | None
    stall_ratio: float | None
    end_events: dict[str, int]


def aggregate(runs: Sequence[SeriesRun]) -> list[Summary]:
    """Je (Modell, Aufgabe) eine Zeile plus je Modell eine Gesamtzeile (siehe Modul-Doc)."""
    raise NotImplementedError
