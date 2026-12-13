"""Messreihe mit Plan-Aufgaben (docs/SPEC-PLANER.md 1.1, 9).

Die Messreihe baut keinen Decider auf dem Host: Sie startet pro Lauf den Container, und darin baut
`click_agent run <aufgabe>.json` den Decider samt Plan (siehe `test_build_decider_plan.py`).
Hier geprüft:
- Eine Aufgabe mit Plan läuft wie jede andere, der docker-Aufruf bleibt unverändert.
- Ein kaputter Plan fällt beim Laden der Aufgaben auf (`ValueError`), bevor ein Container startet.
Kein echtes Docker, kein Netz.
"""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

import pytest
from eval_fakes import FakeDocker, task_data

from click_agent.eval.series import SeriesConfig, run_series
from click_agent.model_choice import ModelChoice

OWL: ModelChoice = "gui-owl"
TASK_ID = "gnucash-mit-plan"
PLAN_YAML = """\
plans:
  buchung:
    description: Barbuchung
    placeholders: {betrag: Betrag}
    steps:
      - kind: key
        keys: [ctrl, i]
      - kind: type_text
        text: "{betrag}"
"""


def reachable() -> bool:
    return True


def setup(root: Path, *, values: dict[str, str], plan_yaml: str = PLAN_YAML) -> SeriesConfig:
    tasks_dir = root / "tasks"
    tasks_dir.mkdir(parents=True)
    (root / "plans").mkdir()
    (root / "plans" / "gnucash.yaml").write_text(plan_yaml, encoding="utf-8")
    data = task_data(TASK_ID)
    data["plan"] = {"file": "gnucash.yaml", "name": "buchung", "values": values}
    (tasks_dir / f"{TASK_ID}.json").write_text(json.dumps(data), encoding="utf-8")
    return SeriesConfig(
        tasks=(TASK_ID,),
        models=(OWL,),
        repeat=1,
        max_total_cost=Decimal(5),
        out=root / "serie",
        image="click-agent-sandbox",
        tasks_dir=tasks_dir,
    )


def test_series_with_plan_task_runs_with_unchanged_docker_call(tmp_path: Path) -> None:
    config = setup(tmp_path, values={"betrag": "8,50"})
    docker = FakeDocker()

    runs = run_series(config, docker=docker, probe=reachable)

    assert [r.status for r in runs] == ["done"]
    assert len(docker.calls) == 1
    assert docker.calls[0].argv[-1] == TASK_ID
    assert "8,50" not in " ".join(docker.calls[0].argv)


@pytest.mark.parametrize(
    "values",
    [
        pytest.param({}, id="fehlender-wert"),
        pytest.param({"betrag": "8,50", "konto": "4910"}, id="unbekannter-wert"),
    ],
)
def test_series_with_broken_plan_values_fails_before_any_container(
    tmp_path: Path, values: dict[str, str]
) -> None:
    config = setup(tmp_path, values=values)
    docker = FakeDocker()

    with pytest.raises(ValueError, match=r"betrag|konto"):
        run_series(config, docker=docker, probe=reachable)

    assert docker.calls == []


def test_series_with_missing_plan_file_fails_before_any_container(tmp_path: Path) -> None:
    config = setup(tmp_path, values={"betrag": "8,50"})
    (tmp_path / "plans" / "gnucash.yaml").unlink()
    docker = FakeDocker()

    with pytest.raises(ValueError):  # noqa: PT011  # Meldungstext hier nicht festgelegt
        run_series(config, docker=docker, probe=reachable)

    assert docker.calls == []
