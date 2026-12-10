"""Integration: Laufkern + `X11Environment` (Fake-Runner) + `FileGoalCheck` (SPEC-SANDBOX.md, 10).

Der Fake-Runner spielt ein Programm: Er liefert feste PNG-Screenshots, die sich nach jedem Befehl
ändern, und schreibt getippten Text in eine Datei in `tmp_path`. Ein skriptgesteuerter Decider
klickt, tippt, speichert und meldet Erfolg. Erwartet: `ERFOLG` und genau die richtigen argv.
"""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal
from pathlib import Path

from sandbox_fakes import Argv, FakeCommandRunner, RecordingSleep

from click_agent.core.protocols import Decision, DecisionContext, Usage
from click_agent.core.runner import EndCause, RunnerDeps, run
from click_agent.core.state_machine import RunState
from click_agent.domain.actions import (
    Action,
    ActionKind,
    Click,
    Finish,
    Key,
    Point,
    TypeText,
    Wait,
)
from click_agent.domain.task import ScreenSize, Task
from click_agent.record.memory import InMemoryRecorder
from click_agent.sandbox.goal import FileGoalCheck
from click_agent.sandbox.x11 import X11Environment


class StepClock:
    def __init__(self) -> None:
        self.current = 0.0

    def now(self) -> float:
        self.current += 0.01
        return self.current


class ScriptDecider:
    def __init__(self, actions: Sequence[Action]) -> None:
        self.actions = list(actions)
        self.contexts: list[DecisionContext] = []

    def decide(self, ctx: DecisionContext) -> Decision:
        index = len(self.contexts)
        self.contexts.append(ctx)
        action = self.actions[min(index, len(self.actions) - 1)]
        return Decision(
            action=action,
            usage=Usage(input_tokens=10, output_tokens=2, cost_usd=Decimal("0.001")),
        )


class NoHuman:
    def confirm(self, action: object, reason: str) -> bool:
        raise AssertionError("keine Rückfrage erwartet")

    def ask(self, question: str) -> str | None:
        return None  # keine Antwort: Lauf endet in BRAUCHT_INPUT (SPEC-RUECKFRAGE, 1)


class EditorSimulator:
    """Merkt sich getippten Text und schreibt ihn bei Strg+S in die Datei."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.buffer = ""

    def __call__(self, argv: Argv) -> None:
        if argv[:2] == ("xdotool", "type"):
            self.buffer += argv[-1]
        if argv == ("xdotool", "key", "--", "ctrl+s"):
            self.path.write_bytes(self.buffer.encode("utf-8"))


def make_task() -> Task:
    return Task(
        id="editor",
        goal="Schreibe Hallo Welt und speichere.",
        screen=ScreenSize(width=64, height=40),
        allowed_kinds=frozenset(
            {ActionKind.CLICK, ActionKind.TYPE_TEXT, ActionKind.KEY, ActionKind.WAIT}
        ),
    )


def test_run_with_x11_environment_and_file_goal_reaches_erfolg(tmp_path: Path) -> None:
    target = tmp_path / "notiz.txt"
    runner = FakeCommandRunner(on_command=EditorSimulator(target))
    sleep = RecordingSleep()
    decider = ScriptDecider(
        [
            Click(point=Point(x=20, y=15)),
            TypeText(text="Hallo Welt"),
            Wait(seconds=0.5),
            Key(keys=("s", "ctrl")),
            Finish(claimed="success", reason="gespeichert"),
        ]
    )
    deps = RunnerDeps(
        decider=decider,
        environment=X11Environment(runner, make_task().screen, sleep=sleep, command_timeout=4.0),
        human=NoHuman(),
        goal_check=FileGoalCheck(target, ("Hallo Welt",)),
        recorder=InMemoryRecorder(),
        clock=StepClock(),
    )

    result = run(make_task(), deps)

    assert result.state == RunState.ERFOLG
    assert result.cause == EndCause.GOAL_MET
    assert runner.commands == [
        ("xdotool", "mousemove", "20", "15", "click", "--repeat", "1", "1"),
        ("xdotool", "type", "--delay", "20", "--", "Hallo Welt"),
        ("xdotool", "key", "--", "ctrl+s"),
    ]
    # Wait schläft genau einmal 0.5 s; die übrigen Sleeps sind das Warten nach Aktionen
    # (SPEC-ROBUSTHEIT.md, Abschnitt 2: Defaults 0.3 und 0.25).
    assert sleep.calls.count(0.5) == 1
    assert all(call.timeout == 4.0 for call in runner.calls)
    assert target.read_text(encoding="utf-8") == "Hallo Welt"


def test_screens_change_after_each_action_so_no_loop_is_detected(tmp_path: Path) -> None:
    target = tmp_path / "notiz.txt"
    runner = FakeCommandRunner(on_command=EditorSimulator(target))
    decider = ScriptDecider(
        [
            TypeText(text="Hallo "),
            TypeText(text="We"),
            TypeText(text="lt"),
            Key(keys=("ctrl", "s")),
            Finish(claimed="success", reason="gespeichert"),
        ]
    )
    deps = RunnerDeps(
        decider=decider,
        environment=X11Environment(runner, make_task().screen, sleep=RecordingSleep()),
        human=NoHuman(),
        goal_check=FileGoalCheck(target, ("Hallo Welt",)),
        recorder=InMemoryRecorder(),
        clock=StepClock(),
    )

    result = run(make_task(), deps)

    assert result.state == RunState.ERFOLG
    fingerprints = [ctx.observation.fingerprint for ctx in decider.contexts]
    assert len(set(fingerprints)) == len(fingerprints)


def test_goal_file_missing_does_not_reach_erfolg(tmp_path: Path) -> None:
    target = tmp_path / "notiz.txt"
    runner = FakeCommandRunner()  # simuliert kein Speichern
    decider = ScriptDecider([Finish(claimed="success", reason="angeblich fertig")])
    deps = RunnerDeps(
        decider=decider,
        environment=X11Environment(runner, make_task().screen, sleep=RecordingSleep()),
        human=NoHuman(),
        goal_check=FileGoalCheck(target, ("Hallo Welt",)),
        recorder=InMemoryRecorder(),
        clock=StepClock(),
    )

    result = run(make_task(), deps)

    # SPEC-LAUFKERN 3.4, Punkt 21: nach der 2. Ablehnung der Zielprüfung fragt der Lauf nach.
    assert result.state != RunState.ERFOLG
    assert result.state == RunState.BRAUCHT_INPUT
    assert result.cause == EndCause("goal_rejected")  # typneutral vor der Umsetzung (Punkt 21)
    assert result.question
    assert runner.screenshot_calls != []  # der Lauf hat wirklich beobachtet
