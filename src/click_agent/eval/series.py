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

import http.client
import re
import subprocess
import sys
import urllib.error
import urllib.request
import uuid
from collections.abc import Callable, Sequence
from decimal import Decimal
from pathlib import Path
from typing import Protocol, get_args

from pydantic import BaseModel, ConfigDict, Field, field_validator

from click_agent.eval.aggregate import SeriesRun, aggregate
from click_agent.eval.metrics import RunResult, invalid_result, read_run
from click_agent.eval.report import write_report
from click_agent.model_choice import ModelChoice
from click_agent.taskfile import TaskFile, load_task_file

SKIPPED_MARKER = "uebersprungen-kosten"
TUNNEL_HINT = "ssh -N -L 8000:localhost:8000 gpu"
DEFAULT_IMAGE = "click-agent-sandbox"
GUI_OWL_PROBE_URL = "http://127.0.0.1:8000/v1/models"
_TASK_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")
_CLOUD_MODELS: tuple[str, ...] = tuple(
    model for model in get_args(ModelChoice.__value__) if model != "gui-owl"
)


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

    @field_validator("tasks")
    @classmethod
    def _safe_task_ids(cls, tasks: tuple[str, ...]) -> tuple[str, ...]:
        # Die id wird Teil von Pfaden und des docker-Aufrufs.
        for task_id in tasks:
            if not _TASK_ID.fullmatch(task_id):
                msg = f"Ungültige Aufgaben-id: {task_id!r}"
                raise ValueError(msg)
        return tasks


class PreflightError(Exception):
    """Der GUI-Owl-Endpoint ist nicht erreichbar; die Meldung nennt den SSH-Tunnel."""


class SubprocessDocker:  # pragma: no cover  (startet echte Container; läuft nur im e2e-Betrieb)
    """Echtes Docker über die Befehlszeile; Ausgaben des Containers werden nicht übernommen."""

    def run(self, argv: Sequence[str], *, timeout_s: float) -> int | None:
        try:
            completed = subprocess.run(  # noqa: S603  (feste Argumentliste, keine Shell)
                list(argv),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=timeout_s,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return None
        return completed.returncode

    def kill(self, container_name: str) -> None:
        subprocess.run(  # noqa: S603  (feste Argumentliste, keine Shell)
            ["docker", "kill", container_name],  # noqa: S607  (docker aus dem PATH)
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )


def plan_runs(
    tasks: Sequence[str], models: Sequence[ModelChoice], repeat: int, out: Path
) -> list[RunSpec]:
    if repeat < 1:
        msg = "repeat muss mindestens 1 sein"
        raise ValueError(msg)
    return [
        RunSpec(
            model=model,
            task_id=task_id,
            repeat=number,
            run_dir=out / model / task_id / f"lauf-{number}",
        )
        for number in range(1, repeat + 1)
        for task_id in tasks
        for model in models
    ]


def docker_argv(
    spec: RunSpec, *, image: str, env_file: Path | None, container_name: str
) -> list[str]:
    argv = ["docker", "run", "--rm", "--name", container_name]
    if env_file is not None:
        argv += ["--env-file", str(env_file)]  # nur der Pfad, der Inhalt wird nie gelesen
    argv += ["-e", f"CLICK_AGENT_MODEL={spec.model}"]
    argv += ["-v", f"{spec.run_dir.resolve()}:/out", image, spec.task_id]
    return argv


def probe_endpoint(url: str, timeout_s: float) -> bool:
    """Jede HTTP-Antwort (auch 401) gilt als erreichbar; Verbindungsfehler nicht."""
    if not url.startswith("http://"):
        return False
    try:
        with urllib.request.urlopen(url, timeout=timeout_s):  # noqa: S310  (nur http, geprüft)
            return True
    except urllib.error.HTTPError:
        return True  # der Server hat geantwortet
    except (OSError, http.client.HTTPException):
        return False


def _events_files(run_dir: Path) -> list[Path]:
    return sorted(run_dir.glob("events-*.jsonl"))


def _latest_result(run_dir: Path, task_id: str) -> RunResult:
    files = _events_files(run_dir)
    return read_run(files[-1]) if files else invalid_result(task_id)


def _finished_result(spec: RunSpec) -> RunResult | None:
    """Ergebnis der neuesten Ereignisdatei, wenn sie einen Endzustand hat; sonst `None`."""
    if not _events_files(spec.run_dir):
        return None
    result = _latest_result(spec.run_dir, spec.task_id)
    return None if result.end_state == "ungueltig" else result


def _cloud_spent(out: Path) -> Decimal:
    """Kosten aller Ereignisdateien aller Cloud-Läufe, auch alter Versuche (fail closed)."""
    return sum(
        (
            read_run(path).cost_usd
            for model in _CLOUD_MODELS
            for path in (out / model).glob("*/lauf-*/events-*.jsonl")
        ),
        Decimal(0),
    )


def _load_tasks(config: SeriesConfig) -> dict[str, TaskFile]:
    return {
        task_id: load_task_file(config.tasks_dir / f"{task_id}.json") for task_id in config.tasks
    }


def _skipped(spec: RunSpec) -> SeriesRun:
    spec.run_dir.mkdir(parents=True, exist_ok=True)
    (spec.run_dir / SKIPPED_MARKER).write_bytes(b"")
    return SeriesRun(
        model=spec.model,
        task_id=spec.task_id,
        repeat=spec.repeat,
        status="skipped_cost",
        result=None,
    )


def _done(spec: RunSpec, result: RunResult) -> SeriesRun:
    return SeriesRun(
        model=spec.model, task_id=spec.task_id, repeat=spec.repeat, status="done", result=result
    )


def run_series(
    config: SeriesConfig, *, docker: Docker, probe: Callable[[], bool]
) -> list[SeriesRun]:
    tasks = _load_tasks(config)
    if "gui-owl" in config.models and not probe():
        msg = f"GUI-Owl ist nicht erreichbar. SSH-Tunnel starten: {TUNNEL_HINT}"
        raise PreflightError(msg)
    prefix = f"click-agent-eval-{uuid.uuid4().hex[:8]}"
    runs: list[SeriesRun] = []
    plan = plan_runs(config.tasks, config.models, config.repeat, config.out)
    for index, spec in enumerate(plan, start=1):
        existing = _finished_result(spec)
        if existing is not None:
            run = _done(spec, existing)
        else:
            task = tasks[spec.task_id]
            if spec.model != "gui-owl" and (
                _cloud_spent(config.out) + task.budget.max_cost_usd > config.max_total_cost
            ):
                run = _skipped(spec)
            else:
                name = f"{prefix}-{index}"
                (spec.run_dir / SKIPPED_MARKER).unlink(missing_ok=True)
                spec.run_dir.mkdir(parents=True, exist_ok=True)
                argv = docker_argv(
                    spec, image=config.image, env_file=config.env_file, container_name=name
                )
                timeout = task.budget.max_seconds + task.startup_seconds + config.timeout_buffer_s
                if docker.run(argv, timeout_s=timeout) is None:
                    docker.kill(name)
                run = _done(spec, _latest_result(spec.run_dir, spec.task_id))
        print(
            f"[{index}/{len(plan)}] {spec.model} {spec.task_id} lauf-{spec.repeat}: {run.status}",
            file=sys.stderr,
            flush=True,
        )
        runs.append(run)
    write_report(runs, aggregate(runs), config.out)
    return runs


def _parse_run_dir(path: Path, model: ModelChoice, task_id: str) -> SeriesRun | None:
    match = re.fullmatch(r"lauf-(\d+)", path.name)
    if not match or int(match[1]) < 1 or not path.is_dir():
        return None
    spec = RunSpec(model=model, task_id=task_id, repeat=int(match[1]), run_dir=path)
    if _events_files(path):
        return _done(spec, _latest_result(path, task_id))
    if (path / SKIPPED_MARKER).exists():
        return SeriesRun(
            model=model, task_id=task_id, repeat=spec.repeat, status="skipped_cost", result=None
        )
    return _done(spec, invalid_result(task_id))


def collect_runs(out: Path) -> list[SeriesRun]:
    runs: list[SeriesRun] = []
    for model in get_args(ModelChoice.__value__):
        for task_dir in sorted((out / model).glob("*")):
            if not task_dir.is_dir():
                continue
            for run_dir in task_dir.glob("lauf-*"):
                run = _parse_run_dir(run_dir, model, task_dir.name)
                if run is not None:
                    runs.append(run)
    return sorted(runs, key=lambda r: (r.model, r.task_id, r.repeat))
