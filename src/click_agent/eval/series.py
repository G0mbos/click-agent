"""Messreihe über `docker run` (docs/SPEC-MESSREIHE.md, Abschnitt 3.4).

Festlegungen (wo die Spezifikation offen ist):
- `plan_runs`: Wiederholung außen, dann Aufgabe, dann Modell (je in der übergebenen
  Reihenfolge); `run_dir` = `<out>/<modell>/<aufgabe>/lauf-<n>`; `repeat < 1` → `ValueError`.
- `docker_argv`: beginnt mit `docker run`; enthält `--name <container_name>`,
  `--env-file <pfad>` nur wenn gesetzt, `-e CLICK_AGENT_MODEL=<modell>`,
  `-v <run_dir absolut>:/out`, danach Image und als letztes Element die Aufgaben-id.
  Der Inhalt der env-Datei wird nie gelesen oder in argv übernommen.
- `run_series`:
  - Containernamen sind innerhalb einer Serie eindeutig.
  - Timeout pro Lauf = `max_seconds` + `startup_seconds` + `timeout_buffer_s` der Aufgabe.
  - Ergebnis eines Laufs: die neueste (nach Namen) `events-*.jsonl` im `run_dir`; fehlt sie,
    gilt der Lauf als `done` mit `end_state="ungueltig"` und Nullwerten.
  - Fortsetzen: Ein `run_dir` mit gültiger Ereignisdatei wird nicht neu gestartet; eine
    vorhandene Markierung `uebersprungen-kosten` wird neu bewertet (passt das Budget jetzt,
    läuft der Lauf und die Markierung wird entfernt).
  - Kostendeckel nur für Cloud-Modelle (alles außer `gui-owl`). Bisherige Kosten = Summe über
    ALLE `events-*.jsonl` aller Cloud-Läufe, auch alter, ungültiger Versuche (fail closed).
  - Neustart eines ungültigen Laufs: alte Ereignisdateien bleiben liegen (nicht löschen,
    nicht überschreiben); das Ergebnis kommt aus der neuesten Datei.
  - Rückgabe in Planreihenfolge; danach `write_report` nach `config.out`.
- `collect_runs`: sortiert nach (Modell, Aufgabe, Wiederholung); ein `lauf-<n>`-Ordner ohne
  Ereignisdatei und ohne Markierung zählt als `done`/`"ungueltig"`, nie stillschweigend weg.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from decimal import Decimal
from pathlib import Path
from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field

from click_agent.eval.aggregate import SeriesRun
from click_agent.model_choice import ModelChoice

SKIPPED_MARKER = "uebersprungen-kosten"
TUNNEL_HINT = "ssh -N -L 8000:localhost:8000 gpu"
DEFAULT_IMAGE = "click-agent-sandbox"


class RunSpec(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    model: ModelChoice
    task_id: str
    repeat: int = Field(ge=1)
    run_dir: Path


class Docker(Protocol):
    def run(self, argv: Sequence[str], *, timeout_s: float) -> int | None:
        """Startet den Container; `None` bedeutet Timeout."""
        ...

    def kill(self, container_name: str) -> None: ...


class SeriesConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    tasks: tuple[str, ...] = Field(min_length=1)
    models: tuple[ModelChoice, ...] = Field(min_length=1)
    repeat: int = Field(ge=1)
    max_total_cost: Decimal = Field(ge=0)
    out: Path
    image: str = DEFAULT_IMAGE
    env_file: Path | None = None
    tasks_dir: Path = Path("sandbox/tasks")
    timeout_buffer_s: float = Field(default=60.0, ge=0)


class PreflightError(Exception):
    """Der GUI-Owl-Endpoint ist nicht erreichbar; die Meldung nennt den SSH-Tunnel."""


def plan_runs(
    tasks: Sequence[str], models: Sequence[ModelChoice], repeat: int, out: Path
) -> list[RunSpec]:
    raise NotImplementedError


def docker_argv(
    spec: RunSpec, *, image: str, env_file: Path | None, container_name: str
) -> list[str]:
    raise NotImplementedError


def probe_endpoint(url: str, timeout_s: float) -> bool:
    """Jede HTTP-Antwort (auch 401) gilt als erreichbar; Verbindungsfehler nicht."""
    raise NotImplementedError


def run_series(
    config: SeriesConfig, *, docker: Docker, probe: Callable[[], bool]
) -> list[SeriesRun]:
    raise NotImplementedError


def collect_runs(out: Path) -> list[SeriesRun]:
    raise NotImplementedError
