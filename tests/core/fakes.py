"""Fakes für den Laufkern (Spezifikation: docs/SPEC-LAUFKERN.md, Abschnitte 2 und 7).

Alle Fakes erfüllen die Protocols aus `click_agent.core.protocols` (geprüft von mypy --strict in
`test_protocols.py`). Zeit vergeht nur, wenn ein Fake die `FakeClock` weiterstellt; kein Test hängt
davon ab, wie oft der Kern `now()` aufruft.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from click_agent.core.budget import BudgetLimits
from click_agent.core.policy import PolicyLimits, PolicyVerdict
from click_agent.core.policy import check as policy_check
from click_agent.core.protocols import (
    Decision,
    DecisionContext,
    DecisionError,
    Observation,
    RecordedEvent,
    Usage,
)
from click_agent.core.runner import RunConfig, RunnerDeps, RunResult, run
from click_agent.core.state_machine import RunEvent, RunState
from click_agent.domain.actions import (
    Action,
    ActionKind,
    Click,
    ExecutableAction,
    Finish,
    Point,
    RequestInput,
)
from click_agent.domain.task import ConfirmRule, ScreenSize, Task
from click_agent.record.memory import InMemoryRecorder

SCREEN = ScreenSize(width=100, height=80)
OTHER_SCREEN = ScreenSize(width=200, height=80)

EXECUTABLE_KINDS: frozenset[ActionKind] = frozenset(
    {
        ActionKind.CLICK,
        ActionKind.DRAG,
        ActionKind.SCROLL,
        ActionKind.TYPE_TEXT,
        ActionKind.KEY,
        ActionKind.WAIT,
    }
)


def make_task(
    *,
    allowed_kinds: frozenset[ActionKind] = EXECUTABLE_KINDS,
    confirm_rules: tuple[ConfirmRule, ...] = (),
    screen: ScreenSize = SCREEN,
) -> Task:
    return Task(
        id="t-1",
        goal="Testziel",
        screen=screen,
        allowed_kinds=allowed_kinds,
        confirm_rules=confirm_rules,
    )


def usage(cost: str = "0", input_tokens: int = 0, output_tokens: int = 0) -> Usage:
    return Usage(input_tokens=input_tokens, output_tokens=output_tokens, cost_usd=Decimal(cost))


def decision(
    action: Action, cost: str = "0", input_tokens: int = 0, output_tokens: int = 0
) -> Decision:
    return Decision(
        action=action,
        usage=usage(cost, input_tokens=input_tokens, output_tokens=output_tokens),
    )


def click(x: int = 10, y: int = 10, expectation: str | None = None) -> Click:
    return Click(point=Point(x=x, y=y), expectation=expectation)


def finish_success() -> Finish:
    return Finish(claimed="success", reason="fertig")


def finish_failure() -> Finish:
    return Finish(claimed="failure", reason="geht nicht")


def request_input(question: str = "Welches Konto?") -> RequestInput:
    return RequestInput(question=question)


class FakeClock:
    """Monotone Uhr, die nur weiterläuft, wenn ein Fake sie weiterstellt."""

    def __init__(self, start: float = 1000.0) -> None:
        self.current = start

    def now(self) -> float:
        return self.current

    def advance(self, seconds: float) -> None:
        self.current += seconds


@dataclass(frozen=True)
class Raise:
    """Skript-Eintrag: `decide` wirft `error`; `usage` ist die darin mitgegebene Nutzung."""

    error: Exception
    usage: Usage = field(default_factory=Usage)


def decision_error(cost: str = "0", input_tokens: int = 0, output_tokens: int = 0) -> Raise:
    u = usage(cost, input_tokens=input_tokens, output_tokens=output_tokens)
    return Raise(DecisionError("keine gültige Aktion", usage=u), u)


type ScriptItem = Decision | Raise


class ScriptedDecider:
    """Gibt die Einträge des Skripts der Reihe nach zurück; danach `default`."""

    def __init__(
        self,
        script: Sequence[ScriptItem],
        *,
        clock: FakeClock | None = None,
        seconds_per_call: float = 0.0,
        default: ScriptItem | None = None,
    ) -> None:
        self.script = list(script)
        self.clock = clock
        self.seconds_per_call = seconds_per_call
        self.default: ScriptItem = default if default is not None else decision(finish_failure())
        self.contexts: list[DecisionContext] = []
        self.cost_total = Decimal(0)
        self.tokens_total = 0

    @property
    def calls(self) -> int:
        return len(self.contexts)

    def decide(self, ctx: DecisionContext) -> Decision:
        index = len(self.contexts)
        self.contexts.append(ctx)
        if self.clock is not None:
            self.clock.advance(self.seconds_per_call)
        item = self.script[index] if index < len(self.script) else self.default
        item_usage = item.usage
        self.cost_total += item_usage.cost_usd
        self.tokens_total += item_usage.input_tokens + item_usage.output_tokens
        if isinstance(item, Raise):
            raise item.error
        return item


class FakeEnvironment:
    """Liefert Beobachtungen nach Skript und zeichnet jede Ausführung auf.

    - `fingerprints`: Fingerprint pro `observe()`-Aufruf, der letzte wiederholt sich.
      `None` heißt: jeder Aufruf liefert einen neuen Fingerprint (Bildschirm ändert sich immer).
    - `sizes`: Bildschirmgröße pro `observe()`-Aufruf, die letzte wiederholt sich.
    - `execute_results`: pro `execute()`-Aufruf `None` (Erfolg) oder eine Ausnahme, die geworfen
      wird; fehlende Einträge bedeuten Erfolg.
    - `observe_errors`: pro `observe()`-Aufruf `None` oder eine Ausnahme.
    - `windows`: sichtbare Fenstertitel pro `observe()`-Aufruf, der letzte Eintrag wiederholt sich.
      Leer: `Observation` ohne das Feld `windows` (Standard, wie vor Baustein „verbotene Fenster“).
    """

    def __init__(
        self,
        *,
        fingerprints: Sequence[str] | None = ("A",),
        sizes: Sequence[ScreenSize] = (SCREEN,),
        execute_results: Sequence[Exception | None] = (),
        observe_errors: Sequence[Exception | None] = (),
        clock: FakeClock | None = None,
        seconds_per_execute: float = 0.0,
        on_execute: Callable[[ExecutableAction], None] | None = None,
        windows: Sequence[tuple[str, ...]] = (),
    ) -> None:
        self.windows = list(windows)
        self.fingerprints = None if fingerprints is None else list(fingerprints)
        self.sizes = list(sizes)
        self.execute_results = list(execute_results)
        self.observe_errors = list(observe_errors)
        self.clock = clock
        self.seconds_per_execute = seconds_per_execute
        self.on_execute = on_execute
        self.observe_calls = 0
        self.observed: list[Observation] = []
        self.attempted: list[ExecutableAction] = []
        self.executed: list[ExecutableAction] = []

    def observe(self) -> Observation:
        index = self.observe_calls
        self.observe_calls += 1
        if index < len(self.observe_errors):
            error = self.observe_errors[index]
            if error is not None:
                raise error
        if self.fingerprints is None:
            fingerprint = f"fp-{index}"
        else:
            fingerprint = self.fingerprints[min(index, len(self.fingerprints) - 1)]
        size = self.sizes[min(index, len(self.sizes) - 1)]
        if self.windows:
            # Über `model_validate`, damit mypy auch ohne das neue Feld `windows` grün bleibt.
            observation = Observation.model_validate(
                {
                    "fingerprint": fingerprint,
                    "size": size,
                    "image": b"\x89PNG",
                    "windows": self.windows[min(index, len(self.windows) - 1)],
                }
            )
        else:
            observation = Observation(fingerprint=fingerprint, size=size, image=b"\x89PNG")
        self.observed.append(observation)
        return observation

    def execute(self, action: ExecutableAction) -> None:
        index = len(self.attempted)
        self.attempted.append(action)
        if self.on_execute is not None:
            self.on_execute(action)
        if self.clock is not None:
            self.clock.advance(self.seconds_per_execute)
        if index < len(self.execute_results):
            error = self.execute_results[index]
            if error is not None:
                raise error
        self.executed.append(action)


@dataclass(frozen=True)
class ConfirmCall:
    action: ExecutableAction
    reason: str
    answer: bool | None  # None: der Fake hat eine Ausnahme geworfen


class FakeHumanGate:
    """Antwortet nach Skript (`True`, `False` oder Ausnahme); danach `default`."""

    def __init__(
        self,
        answers: Sequence[bool | Exception] = (),
        *,
        default: bool = True,
        clock: FakeClock | None = None,
        seconds_per_call: float = 0.0,
        ask_answers: Sequence[str | Exception | None] = (),
        seconds_per_ask: float = 0.0,
    ) -> None:
        self.answers = list(answers)
        self.default = default
        self.clock = clock
        self.seconds_per_call = seconds_per_call
        self.calls: list[ConfirmCall] = []
        # docs/SPEC-RUECKFRAGE.md, Abschnitt 1: ohne Skript keine Antwort (`None`).
        self.ask_answers = list(ask_answers)
        self.seconds_per_ask = seconds_per_ask
        self.questions: list[str] = []

    def ask(self, question: str) -> str | None:
        index = len(self.questions)
        self.questions.append(question)
        if self.clock is not None:
            self.clock.advance(self.seconds_per_ask)
        answer = self.ask_answers[index] if index < len(self.ask_answers) else None
        if isinstance(answer, Exception):
            raise answer
        return answer

    def confirm(self, action: ExecutableAction, reason: str) -> bool:
        index = len(self.calls)
        if self.clock is not None:
            self.clock.advance(self.seconds_per_call)
        answer = self.answers[index] if index < len(self.answers) else self.default
        if isinstance(answer, Exception):
            self.calls.append(ConfirmCall(action, reason, None))
            raise answer
        self.calls.append(ConfirmCall(action, reason, answer))
        return answer

    @property
    def approved(self) -> list[ExecutableAction]:
        return [call.action for call in self.calls if call.answer is True]


class FakeGoalCheck:
    """Antwortet nach Skript (`True`, `False` oder Ausnahme); danach `default`."""

    def __init__(self, answers: Sequence[bool | Exception] = (), *, default: bool = True) -> None:
        self.answers = list(answers)
        self.default = default
        self.calls = 0
        self.results: list[bool | None] = []
        self.tasks: list[Task] = []  # die Aufgabe, die der Kern bei jedem Aufruf übergeben hat

    def check(self, task: Task) -> bool:
        index = self.calls
        self.calls += 1
        self.tasks.append(task)
        answer = self.answers[index] if index < len(self.answers) else self.default
        if isinstance(answer, Exception):
            self.results.append(None)
            raise answer
        self.results.append(answer)
        return answer


class FailingRecorder:
    """Zeichnet auf wie `InMemoryRecorder`, wirft aber beim Aufruf Nummer `fail_at` (ab 1)."""

    def __init__(self, fail_at: int) -> None:
        self.fail_at = fail_at
        self.calls = 0
        self.events: list[RecordedEvent] = []

    def append(self, event: RecordedEvent) -> None:
        self.calls += 1
        if self.calls == self.fail_at:
            raise OSError("Datenträger voll")
        self.events.append(event)


@dataclass
class PolicyCall:
    action: ExecutableAction
    limits: PolicyLimits


class RecordingPolicy:
    """Policy-Ersatz: zeichnet jeden Aufruf auf, delegiert an die echte Policy oder wirft."""

    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.calls: list[PolicyCall] = []

    def __call__(self, task: Task, action: ExecutableAction, limits: PolicyLimits) -> PolicyVerdict:
        self.calls.append(PolicyCall(action, limits))
        if self.error is not None:
            raise self.error
        return policy_check(task, action, limits)


@dataclass
class Harness:
    """Bündelt Fakes und Recorder für einen Lauf."""

    clock: FakeClock
    decider: ScriptedDecider
    environment: FakeEnvironment
    human: FakeHumanGate
    goal_check: FakeGoalCheck
    recorder: InMemoryRecorder
    # docs/SPEC-DEMO-UI.md, Abschnitt 2. `None`: Feld nicht übergeben (Standard des Runners).
    stop_requested: Callable[[], bool] | None = None

    def deps(
        self,
        policy: Callable[[Task, ExecutableAction, PolicyLimits], PolicyVerdict] | None = None,
    ) -> RunnerDeps:
        if self.stop_requested is not None:
            return RunnerDeps(
                decider=self.decider,
                environment=self.environment,
                human=self.human,
                goal_check=self.goal_check,
                recorder=self.recorder,
                clock=self.clock,
                policy=policy if policy is not None else policy_check,
                stop_requested=self.stop_requested,
            )
        if policy is None:
            return RunnerDeps(
                decider=self.decider,
                environment=self.environment,
                human=self.human,
                goal_check=self.goal_check,
                recorder=self.recorder,
                clock=self.clock,
            )
        return RunnerDeps(
            decider=self.decider,
            environment=self.environment,
            human=self.human,
            goal_check=self.goal_check,
            recorder=self.recorder,
            clock=self.clock,
            policy=policy,
        )

    def run(
        self,
        task: Task | None = None,
        config: RunConfig | None = None,
        policy: Callable[[Task, ExecutableAction, PolicyLimits], PolicyVerdict] | None = None,
    ) -> RunResult:
        return run(task if task is not None else make_task(), self.deps(policy), config)

    def transitions(self) -> list[tuple[RunState, RunEvent, RunState]]:
        return [(e.from_state, e.event, e.to_state) for e in self.recorder.events]


def harness(
    script: Sequence[ScriptItem] = (),
    *,
    default: ScriptItem | None = None,
    seconds_per_decide: float = 0.0,
    fingerprints: Sequence[str] | None = ("A",),
    sizes: Sequence[ScreenSize] = (SCREEN,),
    execute_results: Sequence[Exception | None] = (),
    observe_errors: Sequence[Exception | None] = (),
    seconds_per_execute: float = 0.0,
    confirm_answers: Sequence[bool | Exception] = (),
    confirm_default: bool = True,
    seconds_per_confirm: float = 0.0,
    goal_answers: Sequence[bool | Exception] = (),
    goal_default: bool = True,
    ask_answers: Sequence[str | Exception | None] = (),
    seconds_per_ask: float = 0.0,
    windows: Sequence[tuple[str, ...]] = (),
) -> Harness:
    clock = FakeClock()
    return Harness(
        clock=clock,
        decider=ScriptedDecider(
            script, clock=clock, seconds_per_call=seconds_per_decide, default=default
        ),
        environment=FakeEnvironment(
            fingerprints=fingerprints,
            sizes=sizes,
            execute_results=execute_results,
            observe_errors=observe_errors,
            clock=clock,
            seconds_per_execute=seconds_per_execute,
            windows=windows,
        ),
        human=FakeHumanGate(
            confirm_answers,
            default=confirm_default,
            clock=clock,
            seconds_per_call=seconds_per_confirm,
            ask_answers=ask_answers,
            seconds_per_ask=seconds_per_ask,
        ),
        goal_check=FakeGoalCheck(goal_answers, default=goal_default),
        recorder=InMemoryRecorder(),
    )


def deps_with_human_goal_check(h: Harness) -> RunnerDeps:
    """`RunnerDeps` ohne Zielprüfung (`goal_check=None`): Der Mensch bestätigt das Ziel.

    docs/SPEC-LAUFKERN.md, Version 3.4, Punkt 23. Die Antworten kommen aus `h.human.ask_answers`.
    """
    # Typneutral über `**kwargs`: Heute hat `RunnerDeps.goal_check` noch den Typ `GoalCheck`,
    # nach der Umsetzung `GoalCheck | None`. Ein direktes `goal_check=None` wäre vorher ein
    # mypy-Fehler, ein `# type: ignore` danach ein „unused ignore“ (warn_unused_ignores).
    kwargs: dict[str, Any] = {
        "decider": h.decider,
        "environment": h.environment,
        "human": h.human,
        "goal_check": None,
        "recorder": h.recorder,
        "clock": h.clock,
    }
    return RunnerDeps(**kwargs)


def rejection_config(
    max_goal_rejections: int,
    *,
    budget: BudgetLimits | None = None,
    max_consecutive_faults: int = 3,
) -> RunConfig:
    """`RunConfig` mit `max_goal_rejections` (Version 3.4, Punkt 21).

    Über `model_validate`, damit die Tests schon vor der Umsetzung typsauber sind; solange das Feld
    fehlt, lehnt `RunConfig` (`extra="forbid"`) es mit `ValidationError` ab.
    """
    return RunConfig.model_validate(
        {
            "budget": budget if budget is not None else BudgetLimits(),
            "max_consecutive_faults": max_consecutive_faults,
            "max_goal_rejections": max_goal_rejections,
        }
    )


def assert_valid_recording(
    events: Sequence[RecordedEvent],
    result: RunResult,
    transitions: Mapping[tuple[RunState, RunEvent], RunState],
) -> None:
    """Abschnitt 7 und 8.8: lückenlose `seq` ab 0, gültiger Pfad ab INIT, Ende in `result.state`."""
    assert events, "kein Ereignis aufgezeichnet"
    assert [e.seq for e in events] == list(range(len(events)))
    assert events[0].from_state == RunState.INIT
    previous = RunState.INIT
    for e in events:
        assert e.from_state == previous
        assert transitions.get((e.from_state, e.event)) == e.to_state, (
            e.from_state,
            e.event,
            e.to_state,
        )
        previous = e.to_state
    assert events[-1].to_state == result.state
    steps = [e.step for e in events]
    assert steps == sorted(steps), "step darf nicht sinken"
    assert steps[0] == 0
    assert steps[-1] == result.steps
    timestamps = [e.timestamp for e in events]
    assert timestamps == sorted(timestamps), "Zeitstempel müssen monoton sein"
