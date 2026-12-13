"""Zyklus-Erkennung mit Rückmeldung (docs/SPEC-ZYKLUS.md, Baustein 16), nur über `run` getestet.

Die Bildschirm-Fakes hier bilden einen echten Bildschirm nach: Der Fingerprint ändert sich nur,
wenn eine Aktion erfolgreich ausgeführt wird (`ScreenEnvironment`). So hängen die Tests nicht davon
ab, wie oft der Kern `observe()` aufruft, und nicht ausgeführte Schritte (Deny, Fehler, abgelehntes
Ziel) lassen den Bildschirm wie in Wirklichkeit unverändert.

Schreibweise in den Kommentaren: `S0` ist der Bildschirm vor der ersten ausgeführten Aktion, `S_n`
der nach der n-ten ausgeführten Aktion (Abschnitt 2).
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal

import pytest
from fakes import (
    OTHER_SCREEN,
    SCREEN,
    FakeClock,
    FakeGoalCheck,
    FakeHumanGate,
    ScriptedDecider,
    ScriptItem,
    assert_valid_recording,
    click,
    decision,
    decision_error,
    finish_success,
    make_task,
)
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError
from spec_tables import TRANSITIONS

from click_agent.core.budget import BudgetLimits
from click_agent.core.protocols import (
    ExecutionError,
    Observation,
    RecordedEvent,
    StepOutcome,
    StepRecord,
    Usage,
)
from click_agent.core.runner import EndCause, RunConfig, RunnerDeps, RunResult, run
from click_agent.core.state_machine import RunEvent, RunState
from click_agent.domain.actions import ExecutableAction
from click_agent.record.memory import InMemoryRecorder
from click_agent.ui.events import to_ui_event

S = RunState
E = RunEvent
OUT = StepOutcome
OUTSIDE = click(500, 5)  # außerhalb des Bildschirms 100x80 → Deny


# --- Fakes und Helfer ----------------------------------------------------------------------------


class ScreenEnvironment:
    """Bildschirm mit Zustand: `observe()` liefert den aktuellen Fingerprint.

    - `start`: Fingerprint vor der ersten Aktion (`S0`).
    - `after`: Fingerprint nach der n-ten **erfolgreichen** Ausführung (`S_n`); fehlt ein Eintrag,
      ist der Bildschirm danach neu und einmalig (`auto-n`).
    - `execute_errors`: pro `execute()`-Aufruf `None` oder eine Ausnahme; bei einer Ausnahme bleibt
      der Bildschirm unverändert.
    - `observe_error_at`: Nummer des `observe()`-Aufrufs (ab 0), der abstürzt.
    - `mismatch_after`: ab der n-ten erfolgreichen Ausführung hat der Bildschirm die falsche Größe.
    """

    def __init__(
        self,
        start: str,
        after: Sequence[str] = (),
        *,
        execute_errors: Sequence[Exception | None] = (),
        observe_error_at: int | None = None,
        mismatch_after: int | None = None,
    ) -> None:
        self.current = start
        self.after = list(after)
        self.execute_errors = list(execute_errors)
        self.observe_error_at = observe_error_at
        self.mismatch_after = mismatch_after
        self.observe_calls = 0
        self.attempted: list[ExecutableAction] = []
        self.executed: list[ExecutableAction] = []

    def observe(self) -> Observation:
        index = self.observe_calls
        self.observe_calls += 1
        if index == self.observe_error_at:
            msg = "Screenshot fehlgeschlagen"
            raise RuntimeError(msg)
        mismatch = self.mismatch_after is not None and len(self.executed) >= self.mismatch_after
        size = OTHER_SCREEN if mismatch else SCREEN
        return Observation(fingerprint=self.current, size=size, image=b"\x89PNG")

    def execute(self, action: ExecutableAction) -> None:
        index = len(self.attempted)
        self.attempted.append(action)
        if index < len(self.execute_errors):
            error = self.execute_errors[index]
            if error is not None:
                raise error
        number = len(self.executed)
        self.current = self.after[number] if number < len(self.after) else f"auto-{number + 1}"
        self.executed.append(action)


@dataclass
class CycleRun:
    result: RunResult
    events: tuple[RecordedEvent, ...]
    environment: ScreenEnvironment
    decider: ScriptedDecider

    @property
    def outcomes(self) -> list[StepOutcome]:
        return [record.outcome for record in self.result.history]

    def transitions(self) -> list[tuple[RunState, RunEvent, RunState]]:
        return [(e.from_state, e.event, e.to_state) for e in self.events]

    def no_progress_events(self) -> list[RecordedEvent]:
        return [e for e in self.events if e.event == E.NO_PROGRESS]


def run_cycle(
    script: Sequence[ScriptItem],
    start: str = "S0",
    after: Sequence[str] = (),
    *,
    config: RunConfig | None = None,
    default: ScriptItem | None = None,
    execute_errors: Sequence[Exception | None] = (),
    observe_error_at: int | None = None,
    mismatch_after: int | None = None,
    goal_answers: Sequence[bool | Exception] = (),
) -> CycleRun:
    """Führt `run` mit Skript-Decider aus; nach dem Skript meldet das Modell Erfolg."""
    clock = FakeClock()
    decider = ScriptedDecider(
        script,
        clock=clock,
        default=default if default is not None else decision(finish_success()),
    )
    environment = ScreenEnvironment(
        start,
        after,
        execute_errors=execute_errors,
        observe_error_at=observe_error_at,
        mismatch_after=mismatch_after,
    )
    recorder = InMemoryRecorder()
    deps = RunnerDeps(
        decider=decider,
        environment=environment,
        human=FakeHumanGate(clock=clock),
        goal_check=FakeGoalCheck(goal_answers),
        recorder=recorder,
        clock=clock,
    )
    result = run(make_task(), deps, config)
    return CycleRun(result, recorder.events, environment, decider)


def check(cr: CycleRun) -> None:
    """Allgemeine Garantien des Laufkerns (SPEC-LAUFKERN Abschnitte 7 und 8)."""
    assert cr.result.steps == cr.decider.calls
    assert len(cr.result.history) == cr.result.steps
    assert [r.step for r in cr.result.history] == list(range(1, cr.result.steps + 1))
    assert_valid_recording(cr.events, cr.result, TRANSITIONS)


def clicks(count: int, *, cost: str = "0") -> list[ScriptItem]:
    """`count` verschiedene Klicks, damit die alte Schleifenregel schweigt."""
    return [decision(click(1 + n % 90, 1 + n // 90), cost=cost) for n in range(count)]


def numbers_in(text: str) -> set[int]:
    return {int(n) for n in re.findall(r"\d+", text)}


def assert_record_k(record: StepRecord, k: int) -> None:
    """Abschnitt 3 und 7: Ausgang `no_progress`, `k` im Feld `cycle_steps` (Entscheidung
    2026-12-11); `detail` bleibt ein deutscher Freitext und wird nur auf „nicht leer“ geprüft."""
    assert record.outcome == OUT.NO_PROGRESS
    assert record.cycle_steps == k
    assert record.detail.strip(), "detail ist leer"


def assert_event_reports_k(detail: str, k: int) -> None:
    """Abschnitt 7 und Demo-UI (Entscheidung 2026-12-11): Text enthält „Kein Fortschritt“ und `k`
    (Schlüsselteile, nicht der Wortlaut)."""
    assert "Kein Fortschritt" in detail, detail
    assert k in numbers_in(detail), f"k={k} fehlt in {detail!r}"


def assert_cycle_end(cr: CycleRun, steps: int) -> None:
    """Abschnitt 3, Ende: wie die bisherige Schleife, mit Frage an den Menschen."""
    check(cr)
    assert cr.result.state == S.BRAUCHT_INPUT
    assert cr.result.cause == EndCause.LOOP
    assert cr.result.steps == steps
    assert cr.outcomes[-1] == OUT.LOOP_DETECTED
    assert cr.transitions()[-1] == (S.VERIFY, E.LOOP_DETECTED, S.BRAUCHT_INPUT)
    question = cr.result.question
    assert question is not None
    assert question.strip()
    assert "Zyklus" in question or "Schleife" in question, question


def screens_with_returns(total: int, returns: Mapping[int, int]) -> tuple[str, list[str]]:
    """Zustandsfolge `S0..S_total` mit einmaligen Bildschirmen, außer `S_n = S_(n-k)` für
    `returns = {n: k}`. Liefert `(S0, [S1, ..., S_total])`."""
    states = ["s0"]
    for n in range(1, total + 1):
        states.append(states[n - returns[n]] if n in returns else f"s{n}")
    return states[0], states[1:]


# --- Werte in RunConfig (Abschnitt 3 und 5) ------------------------------------------------------


def test_run_config_has_cycle_defaults() -> None:
    config = RunConfig()
    assert config.cycle_window == 8
    assert config.cycle_limit == 3
    assert config.cycle_span == 10


@pytest.mark.parametrize(
    "values",
    [
        {"cycle_window": 0},
        {"cycle_window": -1},
        {"cycle_window": 1},  # cycle_window >= 2
        {"cycle_limit": 0},
        {"cycle_limit": -3},
        {"cycle_span": 0},
        {"cycle_span": -1},
        {"cycle_limit": 4, "cycle_span": 3},  # cycle_limit <= cycle_span
        {"cycle_limit": 11},  # gegen die Voreinstellung cycle_span=10
        {"cycle_span": 2},  # gegen die Voreinstellung cycle_limit=3
    ],
    ids=str,
)
def test_invalid_cycle_values_are_rejected(values: dict[str, int]) -> None:
    with pytest.raises(ValidationError):
        RunConfig.model_validate(values)


@pytest.mark.parametrize(
    "values",
    [
        {"cycle_window": 2},
        {"cycle_limit": 1},
        {"cycle_limit": 1, "cycle_span": 1},
        {"cycle_limit": 5, "cycle_span": 5},  # Grenze: cycle_limit == cycle_span
        {"cycle_window": 30, "cycle_limit": 10, "cycle_span": 30},
    ],
    ids=str,
)
def test_valid_cycle_values_are_accepted(values: dict[str, int]) -> None:
    config = RunConfig.model_validate(values)
    for name, value in values.items():
        assert getattr(config, name) == value


# --- Rückkehr erkennen (Abschnitt 2 und 8) -------------------------------------------------------


def test_return_after_two_steps_is_no_progress() -> None:
    # Auf- und Zuklappen: dieselbe Aktion, Bildschirm A → B → A.
    toggle = decision(click(5, 5))
    cr = run_cycle([toggle, toggle], "A", ["B", "A"])
    check(cr)
    assert cr.result.state == S.ERFOLG
    assert cr.outcomes == [OUT.EXECUTED, OUT.NO_PROGRESS, OUT.GOAL_MET]
    assert_record_k(cr.result.history[1], 2)


def test_return_after_three_different_actions_is_no_progress() -> None:
    # Menü-Kreis: drei verschiedene Aktionen, Bildschirm P → A → B → C → A.
    cr = run_cycle(clicks(4), "P", ["A", "B", "C", "A"])
    check(cr)
    assert cr.result.state == S.ERFOLG
    assert cr.outcomes == [OUT.EXECUTED] * 3 + [OUT.NO_PROGRESS, OUT.GOAL_MET]
    assert_record_k(cr.result.history[3], 3)
    others = [r for r in cr.result.history if r.outcome != OUT.NO_PROGRESS]
    assert [r.cycle_steps for r in others] == [None] * 4  # nur bei no_progress gesetzt


def test_plain_run_has_no_cycle_steps() -> None:
    cr = run_cycle(clicks(3), "A", ["B", "C", "D"])
    check(cr)
    assert [r.cycle_steps for r in cr.result.history] == [None] * 4


def test_unchanged_screen_k_1_is_no_return() -> None:
    # A → B → B: S2 == S1 (k = 1), S2 != S0. Keine Rückkehr.
    cr = run_cycle(clicks(2), "A", ["B", "B"])
    check(cr)
    assert cr.result.state == S.ERFOLG
    assert cr.outcomes == [OUT.EXECUTED, OUT.EXECUTED, OUT.GOAL_MET]
    assert cr.no_progress_events() == []


@pytest.mark.parametrize(
    ("start", "after"),
    [("A", ["A"] * 5), ("A", ["B"] * 5)],
    ids=["A-A-A", "A-B-B-B"],
)
def test_unchanged_screen_with_different_actions_is_no_return(start: str, after: list[str]) -> None:
    # Entscheidung 2026-12-11: Rückkehr nur, wenn S_n != S_(n-1). Bei A, A, A gilt zwar S2 == S0,
    # der Bildschirm hat sich aber nicht verändert; verschiedene Aktionen, also schweigt auch die
    # alte Schleifenregel.
    cr = run_cycle(clicks(5), start, after)
    check(cr)
    assert cr.result.state == S.ERFOLG
    assert cr.outcomes == [OUT.EXECUTED] * 5 + [OUT.GOAL_MET]
    assert cr.no_progress_events() == []
    assert OUT.LOOP_DETECTED not in cr.outcomes


def test_return_to_s0_counts() -> None:
    # A → B → C → D → A: S4 == S0 (k = 4 = n).
    cr = run_cycle(clicks(4), "A", ["B", "C", "D", "A"])
    check(cr)
    assert cr.outcomes == [OUT.EXECUTED] * 3 + [OUT.NO_PROGRESS, OUT.GOAL_MET]
    assert_record_k(cr.result.history[3], 4)


def test_return_exactly_at_cycle_window_counts() -> None:
    # S8 == S0, k = 8 = cycle_window (Voreinstellung): Grenze zählt noch.
    start, after = screens_with_returns(8, {8: 8})
    cr = run_cycle(clicks(8), start, after)
    check(cr)
    assert cr.outcomes == [OUT.EXECUTED] * 7 + [OUT.NO_PROGRESS, OUT.GOAL_MET]
    assert_record_k(cr.result.history[7], 8)


def test_return_further_back_than_cycle_window_does_not_count() -> None:
    # S9 == S0, k = 9 > cycle_window = 8.
    start, after = screens_with_returns(9, {9: 9})
    cr = run_cycle(clicks(9), start, after)
    check(cr)
    assert cr.result.state == S.ERFOLG
    assert OUT.NO_PROGRESS not in cr.outcomes
    assert cr.no_progress_events() == []


def test_cycle_window_is_configurable() -> None:
    # Rückkehr mit k = 3; mit cycle_window = 2 zählt sie nicht, mit 3 schon.
    start, after = screens_with_returns(3, {3: 3})
    narrow = run_cycle(clicks(3), start, after, config=RunConfig(cycle_window=2))
    check(narrow)
    assert OUT.NO_PROGRESS not in narrow.outcomes
    wide = run_cycle(clicks(3), start, after, config=RunConfig(cycle_window=3))
    check(wide)
    assert wide.outcomes[2] == OUT.NO_PROGRESS


def test_smallest_matching_k_is_reported() -> None:
    # P → X → Y → X → Z → X: Bei Schritt 5 passen k = 2 (S3) und k = 4 (S1); gemeldet wird 2.
    cr = run_cycle(clicks(5), "P", ["X", "Y", "X", "Z", "X"])
    check(cr)
    assert cr.outcomes[2] == OUT.NO_PROGRESS
    assert cr.outcomes[4] == OUT.NO_PROGRESS
    assert_record_k(cr.result.history[4], 2)


# --- Ende nach cycle_limit wiederholten Rückkehren in cycle_span Aktionen (Abschnitt 3) ----------
#
# Entscheidung 2026-12-13: Die Aktionsfolge einer Rückkehr sind die k ausgeführten Aktionen seit
# S_(n-k). Für das Ende zählt eine Rückkehr nur, wenn dieselbe Aktionsfolge schon bei einer
# früheren Rückkehr im Lauf vorkam ("wiederholte Rückkehr"). Die Warnung gibt es bei jeder.

PAIR_X = click(95, 70)
PAIR_Y = click(96, 70)
TOGGLE = click(5, 5)
CLOSE = click(99, 79)  # dieselbe Schließen-Schaltfläche in jedem Dialog


def pair_script(total: int, returns: Sequence[int]) -> list[ScriptItem]:
    """`total` Aktionen; vor jeder Rückkehr `n` in `returns` sind die Aktionen n-1, n das Paar
    (PAIR_X, PAIR_Y), alle anderen sind verschiedene Klicks. Mit `screens_with_returns(total,
    {n: 2})` hat jede Rückkehr die Aktionsfolge (PAIR_X, PAIR_Y)."""
    actions = [click(1 + n % 90, 1 + n // 90) for n in range(total)]
    for n in returns:
        actions[n - 2] = PAIR_X
        actions[n - 1] = PAIR_Y
    return [decision(action) for action in actions]


def pair_run(total: int, returns: Sequence[int], config: RunConfig | None = None) -> CycleRun:
    start, after = screens_with_returns(total, dict.fromkeys(returns, 2))
    return run_cycle(pair_script(total, returns), start, after, config=config)


def no_progress_steps(cr: CycleRun) -> list[int]:
    return [i + 1 for i, o in enumerate(cr.outcomes) if o == OUT.NO_PROGRESS]


def test_toggle_ends_at_third_repeated_return() -> None:
    # Auf- und Zuklappen mit immer demselben Klick: A → B → A → B → A → B.
    # Rückkehren bei 2, 3, 4, 5; ab 3 wiederholt (Folge (T, T)), also Ende bei Aktion 5.
    cr = run_cycle([], "A", ["B", "A", "B", "A", "B", "A"], default=decision(TOGGLE))
    assert_cycle_end(cr, steps=5)
    assert cr.outcomes == [OUT.EXECUTED] + [OUT.NO_PROGRESS] * 3 + [OUT.LOOP_DETECTED]
    assert len(cr.environment.executed) == 5
    assert len(cr.no_progress_events()) == 3


def test_first_return_with_a_sequence_does_not_count_second_does() -> None:
    # cycle_limit = 1: Rückkehr bei 2 mit (X, Y) ist neu → Warnung; Rückkehr bei 4 mit (P, Q) ist
    # neu → Warnung; Rückkehr bei 6 mit (X, Y) ist wiederholt → Ende.
    p, q = click(10, 60), click(11, 60)
    script = [decision(a) for a in (PAIR_X, PAIR_Y, p, q, PAIR_X, PAIR_Y)]
    start, after = screens_with_returns(6, {2: 2, 4: 2, 6: 2})
    cr = run_cycle(script, start, after, config=RunConfig(cycle_limit=1))
    assert_cycle_end(cr, steps=6)
    assert no_progress_steps(cr) == [2, 4]
    assert [r.cycle_steps for r in cr.result.history[1:4:2]] == [2, 2]


def test_returns_with_distinct_action_sequences_only_warn() -> None:
    # Zehn verschiedene Dialoge öffnen und schließen, jeweils zurück ins Hauptfenster M:
    # Rückkehr bei jeder zweiten Aktion (5 in jedem Fenster aus 10), aber jede Aktionsfolge
    # (Öffnen_i, Schließen) ist neu → nur Warnungen, kein Ende.
    script: list[ScriptItem] = []
    after: list[str] = []
    for i in range(10):
        script += [decision(click(1 + i, 40)), decision(CLOSE)]
        after += [f"dialog-{i}", "M"]
    cr = run_cycle(script, "M", after)
    check(cr)
    assert cr.result.state == S.ERFOLG
    assert no_progress_steps(cr) == list(range(2, 21, 2))
    assert all(cr.result.history[n - 1].cycle_steps == 2 for n in range(2, 21, 2))
    assert OUT.LOOP_DETECTED not in cr.outcomes


def test_repeated_returns_spread_over_more_than_span_do_not_end_run() -> None:
    # Erste Rückkehr bei 2, wiederholt bei 4, 13 und 22: Kein Fenster aus 10 Aktionen enthält drei.
    cr = pair_run(22, [2, 4, 13, 22])
    check(cr)
    assert cr.result.state == S.ERFOLG
    assert no_progress_steps(cr) == [2, 4, 13, 22]
    assert OUT.LOOP_DETECTED not in cr.outcomes


def test_cycle_span_includes_the_current_action() -> None:
    # Erste Rückkehr bei 2, wiederholt bei 4, 8, 13: Aktionen 4..13 sind genau 10.
    cr = pair_run(13, [2, 4, 8, 13])
    assert_cycle_end(cr, steps=13)
    assert no_progress_steps(cr) == [2, 4, 8]


def test_repeated_returns_just_outside_cycle_span_do_not_end_run() -> None:
    # Wiederholt bei 4, 8, 14: Bei 14 umfasst das Fenster 5..14, also nur zwei.
    cr = pair_run(14, [2, 4, 8, 14])
    check(cr)
    assert cr.result.state == S.ERFOLG
    assert no_progress_steps(cr) == [2, 4, 8, 14]


def test_first_return_does_not_count_towards_cycle_end() -> None:
    # Rückkehren bei 2, 4, 8 (Fenster 1..10 enthält drei), aber nur 4 und 8 sind wiederholt.
    cr = pair_run(10, [2, 4, 8])
    check(cr)
    assert cr.result.state == S.ERFOLG
    assert no_progress_steps(cr) == [2, 4, 8]


def test_cycle_limit_is_configurable() -> None:
    # cycle_limit = 1: Auf- und Zuklappen; Rückkehr bei 2 neu, bei 3 wiederholt → Ende.
    toggle = decision(TOGGLE)
    cr = run_cycle([], "A", ["B", "A", "B", "A"], config=RunConfig(cycle_limit=1), default=toggle)
    assert_cycle_end(cr, steps=3)
    assert cr.outcomes == [OUT.EXECUTED, OUT.NO_PROGRESS, OUT.LOOP_DETECTED]


def test_action_sequences_differing_only_in_expectation_are_the_same() -> None:
    # Abschnitt 3: Aktionen werden wie bei der bisherigen Schleifenregel verglichen, also ohne
    # `expectation`. cycle_limit = 1: Rückkehr bei 2 mit (X, Y) ist neu → Warnung; Rückkehr bei 4
    # mit denselben Klicks, nur mit anderer Erwartung, ist wiederholt → Ende.
    first = [click(95, 70, expectation="Dialog öffnet"), click(96, 70, expectation="Dialog zu")]
    second = [click(95, 70, expectation="jetzt aber"), click(96, 70)]
    script = [decision(a) for a in (*first, *second)]
    start, after = screens_with_returns(4, {2: 2, 4: 2})
    cr = run_cycle(script, start, after, config=RunConfig(cycle_limit=1))
    assert_cycle_end(cr, steps=4)
    assert cr.outcomes == [OUT.EXECUTED, OUT.NO_PROGRESS, OUT.EXECUTED, OUT.LOOP_DETECTED]


def test_cycle_span_is_configurable() -> None:
    # cycle_limit = 2, cycle_span = 2, immer derselbe Klick T, Rückkehren bei 2, 4, 6, 7 (k = 2,
    # Folge (T, T)). Wiederholt: 4, 6, 7. 4 und 6 liegen nicht in 2 Aktionen, 6 und 7 schon.
    config = RunConfig(cycle_limit=2, cycle_span=2)
    start, after = screens_with_returns(7, {2: 2, 4: 2, 6: 2, 7: 2})
    cr = run_cycle([], start, after, config=config, default=decision(TOGGLE))
    assert_cycle_end(cr, steps=7)
    assert no_progress_steps(cr) == [2, 4, 6]


@st.composite
def _dialog_scripts(draw: st.DrawFn) -> tuple[list[ScriptItem], list[str], int]:
    """Folge aus Fortschritt (neuer Bildschirm) und Dialogen (eigenes Öffnen, gemeinsames
    Schließen, zurück zum vorigen Bildschirm). Keine Aktionsfolge einer Rückkehr kommt doppelt
    vor. Liefert Skript, Bildschirme nach jeder Aktion und die Zahl der Dialoge."""
    kinds = draw(st.lists(st.sampled_from(["progress", "dialog"]), max_size=13))
    script: list[ScriptItem] = []
    after: list[str] = []
    current = "s0"
    for i, kind in enumerate(kinds):
        if kind == "progress":
            script.append(decision(click(1 + i, 10)))
            current = f"p{i}"
            after.append(current)
        else:
            script += [decision(click(1 + i, 40)), decision(CLOSE)]
            after += [f"d{i}", current]
    return script, after, kinds.count("dialog")


@settings(max_examples=150, deadline=None)
@given(_dialog_scripts())
def test_returns_without_repeated_action_sequence_never_end_run(
    case: tuple[list[ScriptItem], list[str], int],
) -> None:
    script, after, dialogs = case
    cr = run_cycle(script, "s0", after)
    check(cr)
    assert cr.result.state == S.ERFOLG
    assert OUT.LOOP_DETECTED not in cr.outcomes
    assert len(cr.no_progress_events()) == dialogs


# --- Nicht ausgeführte Schritte (Abschnitt 2) ----------------------------------------------------


@dataclass(frozen=True)
class Interruption:
    item: ScriptItem
    outcome: StepOutcome
    execute_errors: tuple[Exception | None, ...] = ()
    goal_answers: tuple[bool, ...] = ()


def _interruptions() -> dict[str, Interruption]:
    return {
        "deny": Interruption(decision(OUTSIDE), OUT.DENIED),
        "decision-error": Interruption(decision_error(), OUT.DECISION_ERROR),
        "execution-error": Interruption(
            decision(click(3, 3)), OUT.EXECUTION_ERROR, execute_errors=(None, ExecutionError("x"))
        ),
        "goal-not-met": Interruption(
            decision(finish_success()), OUT.GOAL_NOT_MET, goal_answers=(False,)
        ),
    }


@pytest.mark.parametrize("name", sorted(_interruptions()))
def test_not_executed_step_adds_no_state(name: str) -> None:
    # A → B, dann ein nicht ausgeführter Schritt, dann → A. Die Zustandsfolge ist A, B, A (k = 2).
    # Zählte der nicht ausgeführte Schritt mit, wäre es k = 3 > cycle_window = 2.
    interruption = _interruptions()[name]
    cr = run_cycle(
        [decision(click(1, 1)), interruption.item, decision(click(2, 2))],
        "A",
        ["B", "A"],
        config=RunConfig(cycle_window=2),
        execute_errors=interruption.execute_errors,
        goal_answers=interruption.goal_answers,
    )
    check(cr)
    assert cr.result.state == S.ERFOLG
    assert cr.outcomes == [OUT.EXECUTED, interruption.outcome, OUT.NO_PROGRESS, OUT.GOAL_MET]
    assert_record_k(cr.result.history[2], 2)


def test_first_executed_action_after_faults_compares_with_s0() -> None:
    # Fehler vor der ersten ausgeführten Aktion: S0 ist die Beobachtung vor dieser Aktion.
    cr = run_cycle([decision(OUTSIDE), *clicks(2)], "A", ["B", "A"])
    check(cr)
    assert cr.outcomes == [OUT.DENIED, OUT.EXECUTED, OUT.NO_PROGRESS, OUT.GOAL_MET]
    assert_record_k(cr.result.history[2], 2)


# --- Zusammenspiel mit dem Laufkern (Abschnitt 4) ------------------------------------------------


def test_old_loop_rule_takes_precedence() -> None:
    # Dreimal dieselbe Aktion ohne Bildschirmänderung: bisherige Regel → sofort loop_detected,
    # für diesen Schritt wird keine Rückkehr gezählt oder aufgezeichnet.
    same = decision(click(1, 1))
    cr = run_cycle([], "A", ["A", "A", "A"], default=same)
    check(cr)
    assert cr.result.cause == EndCause.LOOP
    assert cr.result.steps == 3
    assert cr.outcomes[-1] == OUT.LOOP_DETECTED
    assert [e for e in cr.no_progress_events() if e.step == 3] == []


def test_no_progress_step_resets_fault_counter() -> None:
    # Zwei Denies, Rückkehr, zwei Denies: Ohne Zurücksetzen wären es vier Fehler in Folge
    # (max_consecutive_faults = 3).
    deny = decision(OUTSIDE)
    script = [decision(click(1, 1)), deny, deny, decision(click(2, 2)), deny, deny]
    cr = run_cycle(script, "A", ["B", "A"])
    check(cr)
    assert cr.result.state == S.ERFOLG
    assert cr.outcomes[3] == OUT.NO_PROGRESS
    assert cr.result.cause == EndCause.GOAL_MET


@pytest.mark.parametrize(
    ("config", "cost", "cause"),
    [
        (RunConfig(budget=BudgetLimits(max_steps=2)), "0", EndCause.BUDGET_STEPS),
        # 2 x 0.05 = 0.10: nach der Entscheidung nicht > 0.10, in VERIFY aber >= 0.10.
        (
            RunConfig(budget=BudgetLimits(max_cost_usd=Decimal("0.10"))),
            "0.05",
            EndCause.BUDGET_COST,
        ),
    ],
    ids=["steps", "cost"],
)
def test_return_at_budget_end_keeps_no_progress_outcome_but_ends_via_budget(
    config: RunConfig, cost: str, cause: EndCause
) -> None:
    # Entscheidung 2026-12-11 (ändert Abschnitt 4): Der Schritt bekommt `no_progress`, der Lauf
    # endet über das Budget-Ereignis, ein NO_PROGRESS-Ereignis wird nicht aufgezeichnet.
    cr = run_cycle(clicks(2, cost=cost), "A", ["B", "A"], config=config)
    check(cr)
    assert cr.result.state == S.ABGEBROCHEN
    assert cr.result.cause == cause
    assert cr.result.steps == 2
    assert len(cr.environment.executed) == 2
    assert cr.outcomes == [OUT.EXECUTED, OUT.NO_PROGRESS]
    assert_record_k(cr.result.history[1], 2)
    assert cr.no_progress_events() == []
    assert cr.transitions()[-1] == (S.VERIFY, E.BUDGET_EXHAUSTED, S.ABGEBROCHEN)


@pytest.mark.parametrize(
    ("config", "cost"),
    [
        (RunConfig(budget=BudgetLimits(max_steps=5)), "0"),
        # 5 x 0.05 = 0.25: nach der Entscheidung nicht > 0.25, in VERIFY aber >= 0.25.
        (RunConfig(budget=BudgetLimits(max_cost_usd=Decimal("0.25"))), "0.05"),
    ],
    ids=["steps", "cost"],
)
def test_cycle_end_takes_precedence_over_exhausted_budget(config: RunConfig, cost: str) -> None:
    # Entscheidung 2026-12-11: Die dritte wiederholte Rückkehr (Aktion 5) fällt mit dem Budget-Ende
    # zusammen; wie bei der bisherigen Schleifenregel endet der Lauf mit loop_detected.
    toggle = decision(TOGGLE, cost=cost)
    cr = run_cycle([], "A", ["B", "A", "B", "A", "B", "A"], config=config, default=toggle)
    assert_cycle_end(cr, steps=5)
    assert cr.outcomes == [OUT.EXECUTED] + [OUT.NO_PROGRESS] * 3 + [OUT.LOOP_DETECTED]


def test_observe_crash_in_verify_skips_cycle_detection() -> None:
    # Beobachtungen: 0 = Start (A), 1 = nach Aktion 1 (B), 2 = nach Aktion 2 stürzt ab
    # (wäre A, also eine Rückkehr).
    cr = run_cycle(clicks(2), "A", ["B", "A"], observe_error_at=2)
    check(cr)
    assert cr.result.state == S.FEHLGESCHLAGEN
    assert cr.result.cause == EndCause.CRASH
    assert cr.outcomes == [OUT.EXECUTED, OUT.EXECUTED]
    assert cr.no_progress_events() == []


def test_screen_mismatch_takes_precedence_over_return() -> None:
    cr = run_cycle(clicks(2), "A", ["B", "A"], mismatch_after=2)
    check(cr)
    assert cr.result.cause == EndCause.SCREEN_MISMATCH
    assert OUT.NO_PROGRESS not in cr.outcomes
    assert cr.no_progress_events() == []


# --- Aufzeichnung und Übergang (Abschnitte 3, 5 und 7) -------------------------------------------


def test_no_progress_event_is_recorded_with_k_fingerprint_and_action() -> None:
    # P → A → B → C → A: Rückkehr bei Schritt 4 mit k = 3.
    script = clicks(4)
    cr = run_cycle(script, "P", ["A", "B", "C", "A"])
    check(cr)  # seq lückenlos, gültiger Pfad durch die Tabelle
    [event] = cr.no_progress_events()
    assert (event.from_state, event.to_state) == (S.VERIFY, S.OBSERVE)
    assert event.step == 4
    assert event.fingerprint == "A"  # Beobachtung nach der Aktion
    assert event.action == cr.environment.executed[3]  # SPEC-LAUFKERN Punkt 19
    assert event.usage is None  # SPEC-LAUFKERN Punkt 17
    assert_event_reports_k(event.detail, 3)


def test_no_progress_continues_via_observe_without_new_screenshot() -> None:
    cr = run_cycle(clicks(2), "A", ["B", "A"])
    check(cr)
    transitions = cr.transitions()
    index = transitions.index((S.VERIFY, E.NO_PROGRESS, S.OBSERVE))
    assert transitions[index + 1] == (S.OBSERVE, E.OBSERVED, S.DECIDE)
    observed = cr.events[index + 1]
    assert observed.fingerprint == "A"
    # SPEC-LAUFKERN 8.1: Nach VERIFY gilt die Beobachtung aus VERIFY, kein weiteres observe().
    assert cr.environment.observe_calls == 1 + len(cr.environment.executed)


def test_no_progress_appears_as_problem_in_demo_ui() -> None:
    # Entscheidung 2026-12-11: Hinweis in der Demo-UI über die vorhandene Art `problem`
    # (wie loop_detected); Text mit „Kein Fortschritt“ und k.
    cr = run_cycle(clicks(2), "A", ["B", "A"])
    check(cr)
    [event] = cr.no_progress_events()
    out = to_ui_event(event, Usage())
    assert out is not None
    assert out["type"] == "problem"
    assert out["event"] == "no_progress"
    assert out["step"] == 2
    detail = out["detail"]
    assert isinstance(detail, str)
    assert_event_reports_k(detail, 2)


def test_decider_sees_no_progress_in_history() -> None:
    cr = run_cycle(clicks(2), "A", ["B", "A"])
    check(cr)
    ctx = cr.decider.contexts[2]
    assert ctx.observation.fingerprint == "A"
    last = ctx.history[-1]
    assert last.outcome == OUT.NO_PROGRESS
    assert last.step == 2
    assert last.action == click(2, 1)  # zweiter Klick aus clicks(2)
    assert_record_k(last, 2)


# --- Normaler Fortschritt ------------------------------------------------------------------------


def test_progress_run_with_distinct_screens_never_triggers() -> None:
    cr = run_cycle(clicks(29), "start")
    check(cr)
    assert cr.result.state == S.ERFOLG
    assert cr.result.steps == 30
    assert OUT.NO_PROGRESS not in cr.outcomes
    assert cr.no_progress_events() == []


@st.composite
def _progress_scripts(draw: st.DrawFn) -> list[ScriptItem]:
    """Beliebige Folge aus Klicks (auch wiederholt), Denies und Entscheidungsfehlern."""
    kinds = draw(st.lists(st.sampled_from(["click", "deny", "error"]), max_size=28))
    items: list[ScriptItem] = []
    for kind in kinds:
        if kind == "click":
            x = draw(st.integers(min_value=0, max_value=3))
            y = draw(st.integers(min_value=0, max_value=3))
            items.append(decision(click(x, y)))
        elif kind == "deny":
            items.append(decision(OUTSIDE))
        else:
            items.append(decision_error())
    return items


@settings(max_examples=150, deadline=None)
@given(_progress_scripts())
def test_sequence_without_repeated_fingerprint_never_gives_no_progress(
    script: list[ScriptItem],
) -> None:
    # Jede ausgeführte Aktion führt zu einem neuen, einmaligen Bildschirm.
    cr = run_cycle(script, "start", config=RunConfig(max_consecutive_faults=100))
    check(cr)
    assert OUT.NO_PROGRESS not in cr.outcomes
    assert cr.no_progress_events() == []
    assert cr.result.cause != EndCause.LOOP
