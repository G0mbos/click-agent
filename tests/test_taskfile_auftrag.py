"""Aufgabe für den Lauf mit festem Auftragssatz (docs/SPEC-PLANER.md, Abschnitt 15).

`task_for_run` ersetzt nur mit `ohne_plan=True` und vorhandenem Auftragssatz den Aufgabentext.
Integration: `cli._run_task` übergibt diese Aufgabe an den Runner, für alle Modelle; Programmstart,
Umgebung, Entscheider und Runner sind ersetzt (kein Modell, kein Netz).
"""

from __future__ import annotations

import io
import json
import subprocess
import time
from collections.abc import Sequence
from pathlib import Path

import pytest

from click_agent import cli
from click_agent.core.protocols import Usage
from click_agent.core.runner import EndCause, RunConfig, RunnerDeps, RunResult
from click_agent.core.state_machine import RunState
from click_agent.domain.task import Task
from click_agent.planfile import PlanError
from click_agent.taskfile import TaskFile, load_task_file, task_for_run

ORIGINAL_GOAL = "Verbuche die Ausgabe (ursprünglicher Text)."
FILLED = "Buche 8,50 € auf das Konto 4910."
PLAN_YAML = """\
plans:
  buchung:
    description: Testplan
    placeholders:
      konto: Kontonummer
      betrag: Geldbetrag
    steps:
      - kind: double_click
        target: "Konto {konto}"
      - kind: type_text
        text: "{betrag}"
"""
AUFTRAG_YAML = '    auftrag: "Buche {betrag} € auf das Konto {konto}."\n'


def setup_task(
    root: Path, *, plan: bool = True, auftrag: bool = True, values: dict[str, str] | None = None
) -> tuple[TaskFile, Path]:
    """Legt `<root>/tasks/t.json` und `<root>/plans/programm.yaml` an und lädt die Aufgabe."""
    data: dict[str, object] = {
        "task": {
            "id": "gnucash-test",
            "goal": ORIGINAL_GOAL,
            "screen": {"width": 1280, "height": 800},
            "allowed_kinds": ["click", "type_text", "key"],
            "confirm_rules": [{"keys": ["ctrl", "q"]}, {"kind": "click"}],
            "forbidden_windows": ["Einstellungen", "Speichern unter"],
        },
        "goal": {"kind": "file", "path": "/out/x.txt", "contains": ["x"]},
        "launch": ["/bin/true"],
    }
    if plan:
        data["plan"] = {
            "file": "programm.yaml",
            "name": "buchung",
            "values": values or {"konto": "4910", "betrag": "8,50"},
        }
    (root / "tasks").mkdir(parents=True)
    (root / "plans").mkdir()
    content = PLAN_YAML + (AUFTRAG_YAML if auftrag else "")
    (root / "plans" / "programm.yaml").write_text(content, encoding="utf-8")
    path = root / "tasks" / "t.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return load_task_file(path), path


# --- task_for_run ---------------------------------------------------------------------------------


def test_without_plan_mode_uses_the_filled_sentence_as_goal(tmp_path: Path) -> None:
    taskfile, path = setup_task(tmp_path)
    assert task_for_run(taskfile, path, ohne_plan=True).goal == FILLED


def test_only_the_goal_changes(tmp_path: Path) -> None:
    taskfile, path = setup_task(tmp_path)
    task = task_for_run(taskfile, path, ohne_plan=True)
    original = taskfile.task
    assert original.confirm_rules
    assert original.forbidden_windows
    assert task.id == original.id
    assert task.screen == original.screen
    assert task.allowed_kinds == original.allowed_kinds
    assert task.confirm_rules == original.confirm_rules
    assert task.forbidden_windows == original.forbidden_windows
    assert task.model_dump(exclude={"goal"}) == original.model_dump(exclude={"goal"})


def test_original_taskfile_is_not_modified(tmp_path: Path) -> None:
    taskfile, path = setup_task(tmp_path)
    before = taskfile.model_dump()
    task_for_run(taskfile, path, ohne_plan=True)
    assert taskfile.task.goal == ORIGINAL_GOAL
    assert taskfile.model_dump() == before


def test_values_with_braces_reach_the_goal_literally(tmp_path: Path) -> None:
    taskfile, path = setup_task(tmp_path, values={"konto": "{betrag}", "betrag": "{konto}"})
    goal = task_for_run(taskfile, path, ohne_plan=True).goal
    assert goal == "Buche {konto} € auf das Konto {betrag}."


@pytest.mark.parametrize(
    ("plan", "auftrag", "ohne_plan"),
    [
        pytest.param(True, True, False, id="mit-plan"),
        pytest.param(True, False, True, id="kein-auftrag"),
        pytest.param(True, False, False, id="mit-plan-kein-auftrag"),
        pytest.param(False, False, True, id="kein-plan"),
        pytest.param(False, False, False, id="kein-plan-mit-plan-modus"),
    ],
)
def test_task_is_unchanged_in_all_other_cases(
    tmp_path: Path, plan: bool, auftrag: bool, ohne_plan: bool
) -> None:
    taskfile, path = setup_task(tmp_path, plan=plan, auftrag=auftrag)
    assert task_for_run(taskfile, path, ohne_plan=ohne_plan) == taskfile.task


def test_unreadable_plan_fails_closed_instead_of_using_the_old_goal(tmp_path: Path) -> None:
    taskfile, path = setup_task(tmp_path)
    (tmp_path / "plans" / "programm.yaml").unlink()
    with pytest.raises(PlanError):
        task_for_run(taskfile, path, ohne_plan=True)


# --- CLI übergibt die Aufgabe an den Runner -------------------------------------------------------


class RecordingRun:
    """Ersetzt den Runner und merkt sich die übergebenen Aufgaben."""

    def __init__(self) -> None:
        self.tasks: list[Task] = []

    def __call__(self, task: Task, deps: RunnerDeps, config: RunConfig | None = None) -> RunResult:
        del deps, config
        self.tasks.append(task)
        return RunResult(
            state=RunState.ERFOLG,
            cause=EndCause.GOAL_MET,
            reason="ok",
            steps=1,
            usage=Usage(),
            question=None,
            history=(),
        )


@pytest.fixture
def recording_run(monkeypatch: pytest.MonkeyPatch) -> RecordingRun:
    def forbidden(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("Programmstart im Test")

    def fake_launch(argv: Sequence[str], log: io.BufferedWriter) -> object:
        del argv, log
        return object()

    fake = RecordingRun()
    monkeypatch.setattr(subprocess, "Popen", forbidden)
    monkeypatch.setattr(time, "sleep", lambda _seconds: None)
    monkeypatch.setattr(cli, "launch_logged", fake_launch)
    monkeypatch.setattr(cli, "_stop", lambda _process: None)
    monkeypatch.setattr(cli, "_save_final_screenshot", lambda _path: None)
    monkeypatch.setattr(cli, "make_environment", lambda *_args: object())
    monkeypatch.setattr(cli, "build_goal_check", lambda *_args: None)
    monkeypatch.setattr(cli, "decider_for_task", lambda *_args, **_kwargs: object())
    monkeypatch.setattr(cli, "run", fake)
    return fake


@pytest.mark.parametrize("model", ["gui-owl", "sonnet", "haiku"])
def test_cli_run_without_plan_gives_the_sentence_to_the_runner(
    recording_run: RecordingRun, tmp_path: Path, model: cli.ModelChoice
) -> None:
    taskfile, path = setup_task(tmp_path)
    code = cli._run_task(tmp_path / "out", model, None, None, taskfile, path, ohne_plan=True)
    assert code == 0
    assert recording_run.tasks == [taskfile.task.model_copy(update={"goal": FILLED})]


def test_cli_run_with_plan_keeps_the_original_goal(
    recording_run: RecordingRun, tmp_path: Path
) -> None:
    taskfile, path = setup_task(tmp_path)
    cli._run_task(tmp_path / "out", "gui-owl", None, None, taskfile, path, ohne_plan=False)
    assert recording_run.tasks == [taskfile.task]
