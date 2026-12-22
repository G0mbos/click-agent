"""`click-agent run` schreibt die Logs des Loggers `click_agent` in `{out}/{task.id}-agent.log`.

Festgelegt (Entscheidung des Nutzers 2026-12-17):
- Logger `click_agent` ab Level INFO, Datei `{out}/{task.id}-agent.log`, UTF-8, Zeilenformat
  `%(asctime)s %(levelname)s %(name)s %(message)s`.
- Der Handler hängt, sobald der Lauf startet, und wird am Ende des Laufs entfernt und geschlossen,
  auch bei Fehler oder Abbruch. Keine doppelten Handler bei mehreren Läufen im selben Prozess.
- Der Root-Logger wird nicht verändert.

Getestet über `cli._run_task` ohne Programmstart, X11 oder Modell: Programmstart, Umgebung,
Schlussbild und der Runner sind ersetzt; der Entscheider ist ein echter `PlanDecider` mit
Wächter und einem Fake-Ausführer, damit eine echte „verworfen“-Zeile entsteht.
"""

from __future__ import annotations

import io
import json
import logging
import re
import subprocess
import time
from collections.abc import Iterator, Sequence
from pathlib import Path

import pytest

from click_agent import cli
from click_agent.core.protocols import (
    Decider,
    Decision,
    DecisionContext,
    Observation,
    Usage,
)
from click_agent.core.runner import EndCause, RunConfig, RunnerDeps, RunResult
from click_agent.core.state_machine import RunState
from click_agent.deciders.plan import PlanDecider
from click_agent.domain.actions import Action, Click, Point, TypeText
from click_agent.domain.task import Task
from click_agent.planfile import ResolvedPlan
from click_agent.taskfile import TaskFile, load_task_file

AGENT_LOGGER = "click_agent"
TASK_ID = "probe-log"
PLANNED_TEXT = "wert-geheim-42"
REJECTED = "Plan probe, Schritt 1/1: Aktion click statt type_text verworfen, Versuch 1/2"
LINE_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2},\d{3} INFO click_agent\.deciders\.plan "
    + re.escape(REJECTED)
    + r"$"
)


class SequenceExecutor:
    def __init__(self, answers: Sequence[Action]) -> None:
        self.answers = list(answers)
        self.calls = 0

    def decide(self, ctx: DecisionContext) -> Decision:
        del ctx
        answer = self.answers[self.calls]
        self.calls += 1
        return Decision(action=answer, usage=Usage(), rationale="r")


def guarded_decider() -> PlanDecider:
    """Erster Versuch falsch (Klick statt Tippen) → genau eine „verworfen“-Zeile."""
    plan = ResolvedPlan(name="probe", steps=(TypeText(text=PLANNED_TEXT),))
    executor = SequenceExecutor([Click(point=Point(x=1, y=2)), TypeText(text=PLANNED_TEXT)])
    return PlanDecider(plan, executor, versuche=2)


class FakeProcess:
    def terminate(self) -> None:
        return None

    def wait(self, timeout: float | None = None) -> int:
        del timeout
        return 0

    def kill(self) -> None:
        return None


class FakeRun:
    """Ersetzt den Runner: fragt den Entscheider einmal und schreibt zusätzliche Logzeilen."""

    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.calls = 0

    def __call__(self, task: Task, deps: RunnerDeps, config: RunConfig | None = None) -> RunResult:
        del config
        self.calls += 1
        ctx = DecisionContext(
            task=task,
            observation=Observation(fingerprint="fp", size=task.screen, image=b"\x89PNG"),
            history=(),
        )
        deps.decider.decide(ctx)
        logging.getLogger("click_agent.probe").info("Prüfung äöüß")
        logging.getLogger("click_agent.probe").debug("debug-zeile-unsichtbar")
        logging.getLogger("fremd.paket").warning("fremd-zeile-unsichtbar")
        if self.fail:
            raise RuntimeError("Abbruch im Lauf")
        return RunResult(
            state=RunState.ERFOLG,
            cause=EndCause.GOAL_MET,
            reason="ok",
            steps=1,
            usage=Usage(),
            question=None,
            history=(),
        )


def _write_task(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    data: dict[str, object] = {
        "task": {
            "id": TASK_ID,
            "goal": "Probe.",
            "screen": {"width": 1280, "height": 800},
            "allowed_kinds": ["click", "type_text", "key", "wait"],
        },
        "goal": {"kind": "file", "path": "/out/x.txt", "contains": ["x"]},
        "launch": ["/bin/true"],
    }
    path = root / "probe.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


@pytest.fixture
def agent_logger() -> Iterator[logging.Logger]:
    """Stellt Level und Handler der Logger `click_agent` und Root nach dem Test wieder her."""
    logger = logging.getLogger(AGENT_LOGGER)
    root = logging.getLogger()
    saved = (logger.level, list(logger.handlers), root.level, list(root.handlers))
    yield logger
    logger.setLevel(saved[0])
    for handler in list(logger.handlers):
        if handler not in saved[1]:
            logger.removeHandler(handler)
            handler.close()
    root.setLevel(saved[2])


@pytest.fixture
def isolated(monkeypatch: pytest.MonkeyPatch, agent_logger: logging.Logger) -> FakeRun:
    def forbidden(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("Programmstart im Test")

    def fake_launch(argv: Sequence[str], log: io.BufferedWriter) -> FakeProcess:
        del argv, log
        return FakeProcess()

    def fake_decider(*_args: object, **_kwargs: object) -> Decider:
        return guarded_decider()

    fake_run = FakeRun()
    monkeypatch.setattr(subprocess, "Popen", forbidden)
    monkeypatch.setattr(time, "sleep", lambda _seconds: None)
    monkeypatch.setattr(cli, "launch_logged", fake_launch)
    monkeypatch.setattr(cli, "_stop", lambda _process: None)
    monkeypatch.setattr(cli, "_save_final_screenshot", lambda _path: None)
    monkeypatch.setattr(cli, "make_environment", lambda *_args: object())
    monkeypatch.setattr(cli, "build_goal_check", lambda *_args: None)
    monkeypatch.setattr(cli, "decider_for_task", fake_decider)
    monkeypatch.setattr(cli, "run", fake_run)
    return fake_run


def _taskfile(tmp_path: Path) -> tuple[TaskFile, Path]:
    path = _write_task(tmp_path / "sandbox")
    return load_task_file(path), path


def _run(tmp_path: Path, out: Path) -> int:
    taskfile, path = _taskfile(tmp_path)
    return cli._run_task(out, "gui-owl", None, None, taskfile, path, waechter=True)


def _file_handlers(logger: logging.Logger) -> list[logging.FileHandler]:
    return [h for h in logger.handlers if isinstance(h, logging.FileHandler)]


# --- Datei und Inhalt ----------------------------------------------------------------------------


def test_run_writes_agent_log_with_rejected_line(isolated: FakeRun, tmp_path: Path) -> None:
    out = tmp_path / "out"

    code = _run(tmp_path, out)

    log = out / f"{TASK_ID}-agent.log"
    assert code == 0
    assert isolated.calls == 1
    assert log.is_file()
    lines = log.read_text(encoding="utf-8").splitlines()
    assert [line for line in lines if LINE_RE.match(line)] != []


def test_agent_log_has_exactly_one_rejected_line_in_specified_format(
    isolated: FakeRun, tmp_path: Path
) -> None:
    out = tmp_path / "out"

    _run(tmp_path, out)

    lines = (out / f"{TASK_ID}-agent.log").read_text(encoding="utf-8").splitlines()
    rejected = [line for line in lines if "verworfen" in line]
    assert len(rejected) == 1
    assert LINE_RE.match(rejected[0]), rejected[0]


def test_agent_log_is_utf8(isolated: FakeRun, tmp_path: Path) -> None:
    out = tmp_path / "out"

    _run(tmp_path, out)

    text = (out / f"{TASK_ID}-agent.log").read_bytes().decode("utf-8")
    assert re.search(r" INFO click_agent\.probe Prüfung äöüß$", text, re.MULTILINE)


def test_agent_log_skips_debug_and_foreign_loggers(isolated: FakeRun, tmp_path: Path) -> None:
    out = tmp_path / "out"

    _run(tmp_path, out)

    text = (out / f"{TASK_ID}-agent.log").read_text(encoding="utf-8")
    assert "debug-zeile-unsichtbar" not in text
    assert "fremd-zeile-unsichtbar" not in text


# --- Handler wird entfernt und geschlossen --------------------------------------------------------


def test_handler_is_removed_after_run(
    isolated: FakeRun, tmp_path: Path, agent_logger: logging.Logger
) -> None:
    before = list(agent_logger.handlers)

    _run(tmp_path, tmp_path / "out")

    assert agent_logger.handlers == before


def test_agent_log_file_is_closed_after_run(isolated: FakeRun, tmp_path: Path) -> None:
    out = tmp_path / "out"
    _run(tmp_path, out)
    log = out / f"{TASK_ID}-agent.log"

    logging.getLogger("click_agent.probe").warning("nach-dem-lauf")

    assert "nach-dem-lauf" not in log.read_text(encoding="utf-8")
    log.unlink()  # unter Windows nur möglich, wenn die Datei geschlossen ist
    assert not log.exists()


def test_handler_is_removed_when_run_raises(
    monkeypatch: pytest.MonkeyPatch,
    isolated: FakeRun,
    tmp_path: Path,
    agent_logger: logging.Logger,
) -> None:
    before = list(agent_logger.handlers)
    monkeypatch.setattr(cli, "run", FakeRun(fail=True))
    out = tmp_path / "out"

    with pytest.raises(RuntimeError):
        _run(tmp_path, out)

    assert agent_logger.handlers == before
    log = out / f"{TASK_ID}-agent.log"
    assert "verworfen" in log.read_text(encoding="utf-8")
    log.unlink()


def test_handler_is_removed_when_program_start_fails(
    monkeypatch: pytest.MonkeyPatch,
    isolated: FakeRun,
    tmp_path: Path,
    agent_logger: logging.Logger,
) -> None:
    before = list(agent_logger.handlers)

    def failing_launch(argv: Sequence[str], log: io.BufferedWriter) -> FakeProcess:
        del argv, log
        raise OSError("kein Programm")

    monkeypatch.setattr(cli, "launch_logged", failing_launch)

    code = _run(tmp_path, tmp_path / "out")

    assert code == 2
    assert agent_logger.handlers == before


def test_two_runs_in_one_process_do_not_duplicate_lines(
    isolated: FakeRun, tmp_path: Path, agent_logger: logging.Logger
) -> None:
    before = list(agent_logger.handlers)
    first, second = tmp_path / "out1", tmp_path / "out2"

    _run(tmp_path, first)
    _run(tmp_path, second)

    for out in (first, second):
        text = (out / f"{TASK_ID}-agent.log").read_text(encoding="utf-8")
        assert text.count("verworfen") == 1
        assert text.count("Prüfung äöüß") == 1
    assert agent_logger.handlers == before
    assert _file_handlers(agent_logger) == [h for h in before if isinstance(h, logging.FileHandler)]


def test_handler_is_attached_while_run_is_active(
    monkeypatch: pytest.MonkeyPatch,
    isolated: FakeRun,
    tmp_path: Path,
    agent_logger: logging.Logger,
) -> None:
    seen: list[Path] = []
    inner = FakeRun()

    def spying_run(task: Task, deps: RunnerDeps, config: RunConfig | None = None) -> RunResult:
        seen.extend(Path(h.baseFilename) for h in _file_handlers(agent_logger))
        return inner(task, deps, config)

    monkeypatch.setattr(cli, "run", spying_run)
    out = tmp_path / "out"

    _run(tmp_path, out)

    assert (out / f"{TASK_ID}-agent.log").resolve() in [p.resolve() for p in seen]


# --- Root-Logger bleibt unverändert --------------------------------------------------------------


def test_root_logger_is_not_changed(
    monkeypatch: pytest.MonkeyPatch, isolated: FakeRun, tmp_path: Path
) -> None:
    root = logging.getLogger()
    level, handlers = root.level, list(root.handlers)
    seen: list[tuple[int, list[logging.Handler]]] = []

    def spying_run(task: Task, deps: RunnerDeps, config: RunConfig | None = None) -> RunResult:
        seen.append((root.level, list(root.handlers)))
        return isolated(task, deps, config)

    monkeypatch.setattr(cli, "run", spying_run)

    _run(tmp_path, tmp_path / "out")

    assert seen == [(level, handlers)]
    assert root.level == level
    assert root.handlers == handlers


# --- Sicherheit ----------------------------------------------------------------------------------


def test_agent_log_contains_no_planned_text(isolated: FakeRun, tmp_path: Path) -> None:
    out = tmp_path / "out"

    _run(tmp_path, out)

    assert PLANNED_TEXT not in (out / f"{TASK_ID}-agent.log").read_text(encoding="utf-8")
