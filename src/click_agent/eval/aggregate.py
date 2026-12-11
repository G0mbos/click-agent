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

import statistics
from collections.abc import Sequence
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from click_agent.eval.metrics import RunResult, is_infrastructure_failure
from click_agent.model_choice import ModelChoice

UNGUELTIG_KEY = "ungueltig"


class SeriesRun(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    model: ModelChoice
    task_id: str
    repeat: int = Field(ge=1)
    status: Literal["done", "skipped_cost"]
    result: RunResult | None  # None genau bei skipped_cost

    @model_validator(mode="after")
    def _result_matches_status(self) -> SeriesRun:
        if (self.status == "skipped_cost") != (self.result is None):
            msg = "Ein übersprungener Lauf hat kein Ergebnis, ein erledigter braucht eines."
            raise ValueError(msg)
        return self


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


def _stats(values: Sequence[float]) -> Stats:
    if not values:
        return Stats(median=None, min=None, max=None)
    return Stats(median=statistics.median(values), min=min(values), max=max(values))


def _summarize(model: ModelChoice, task_id: str | None, runs: Sequence[SeriesRun]) -> Summary:
    results = [run.result for run in runs if run.result is not None]
    valid = [r for r in results if r.end_state != "ungueltig"]
    wins = [r for r in valid if r.end_state == "erfolg"]
    cost_total = sum((r.cost_usd for r in results), Decimal(0))
    actions = sum(r.actions for r in results)
    end_events: dict[str, int] = {}
    for r in results:
        name = UNGUELTIG_KEY if r.end_state == "ungueltig" else r.end_event or r.end_state
        end_events[name] = end_events.get(name, 0) + 1
    return Summary(
        model=model,
        task_id=task_id,
        runs=len(results),
        successes=len(wins),
        success_rate=len(wins) / len(results) if results else None,
        invalid=len(results) - len(valid),
        skipped_cost=len(runs) - len(results),
        infrastructure=sum(1 for r in results if is_infrastructure_failure(r)),
        duration=_stats([r.duration_s for r in valid]),
        duration_success=_stats([r.duration_s for r in wins]),
        steps=_stats([r.steps for r in valid]),
        steps_success=_stats([r.steps for r in wins]),
        cost_total=cost_total,
        cost_per_success=cost_total / len(wins) if wins else None,
        stall_ratio=sum(r.stalled_actions for r in results) / actions if actions else None,
        end_events=end_events,
    )


def aggregate(runs: Sequence[SeriesRun]) -> list[Summary]:
    """Je (Modell, Aufgabe) eine Zeile plus je Modell eine Gesamtzeile (siehe Modul-Doc)."""
    by_model: dict[ModelChoice, dict[str, list[SeriesRun]]] = {}
    for run in runs:
        by_model.setdefault(run.model, {}).setdefault(run.task_id, []).append(run)
    summaries: list[Summary] = []
    for model, tasks in by_model.items():
        summaries.extend(_summarize(model, task_id, group) for task_id, group in tasks.items())
        summaries.append(_summarize(model, None, [r for group in tasks.values() for r in group]))
    return summaries
