"""Eigenschaftstests (Hypothesis) für `run` (Spezifikation: docs/SPEC-LAUFKERN.md, Abschnitt 10).

Für beliebige Folgen von Entscheidungen, `DecisionError`s, Ausführungsfehlern, Bestätigungs-
Antworten, Fingerprints, Bildschirmgrößen und Zielprüfungen gelten die Garantien des Laufkerns.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field, replace
from decimal import Decimal

from fakes import (
    OTHER_SCREEN,
    SCREEN,
    FailingRecorder,
    FakeClock,
    FakeEnvironment,
    FakeGoalCheck,
    FakeHumanGate,
    Harness,
    Raise,
    ScriptedDecider,
    ScriptItem,
    assert_valid_recording,
    click,
    decision_error,
    finish_failure,
    finish_success,
    make_task,
    request_input,
    usage,
)
from hypothesis import given, settings
from hypothesis import strategies as st
from spec_tables import CAUSE_TO_STATE, QUESTION_CAUSES, TRANSITIONS

from click_agent.core.budget import BudgetLimits
from click_agent.core.policy import Allow, Confirm, PolicyLimits, check
from click_agent.core.protocols import (
    Decision,
    DecisionError,
    ExecutionError,
    Recorder,
    StepOutcome,
    Usage,
)
from click_agent.core.runner import EndCause, RunConfig, RunnerDeps, RunResult, run
from click_agent.core.state_machine import TERMINAL_STATES, RunEvent, RunState
from click_agent.domain.actions import (
    Action,
    Drag,
    ExecutableAction,
    Key,
    Point,
    Scroll,
    TypeText,
    Wait,
)
from click_agent.domain.task import ConfirmKey, ConfirmRegion, Region, ScreenSize, Task
from click_agent.record.memory import InMemoryRecorder

REGION = Region(x=0, y=0, width=20, height=20)
# Fabriken statt fertiger Objekte: Was beim Import gebaut wird, läuft durch Validatoren des
# Produktionscodes; ein Mutant darin ließe schon den Import scheitern (mutmut: „suspicious“).
TASK_FACTORIES: list[Callable[[], Task]] = [
    make_task,
    lambda: make_task(confirm_rules=(ConfirmRegion(region=REGION), ConfirmKey(keys=("enter",)))),
]

ACTION_FACTORIES: list[Callable[[], Action]] = [
    lambda: click(5, 5),  # in der Bestätigungsregion
    lambda: click(50, 50),
    lambda: click(500, 5),  # außerhalb → Deny
    lambda: Key(keys=("enter",)),
    lambda: Key(keys=("ctrl", "enter")),
    lambda: Key(keys=("hyper",)),  # unbekannt → Deny
    lambda: TypeText(text="hallo"),
    lambda: TypeText(text="a\n"),
    lambda: TypeText(text="\x1b"),  # Steuerzeichen → Deny
    lambda: Wait(seconds=1.0),
    lambda: Wait(seconds=30.0),  # über der Grenze → Deny
    lambda: Scroll(point=Point(x=50, y=50), dx=0, dy=3),
    lambda: Drag(start=Point(x=5, y=5), end=Point(x=60, y=60)),
    lambda: request_input(),
    lambda: finish_success(),
    lambda: finish_failure(),
]
COSTS = ["0", "0.01", "0.05", "0.2"]
TOKENS = [0, 10, 1000]

script_items: st.SearchStrategy[ScriptItem] = st.one_of(
    st.builds(
        lambda a, c, t, o: Decision(action=a, usage=usage(c, input_tokens=t, output_tokens=o)),
        st.sampled_from(ACTION_FACTORIES).map(lambda make: make()),
        st.sampled_from(COSTS),
        st.sampled_from(TOKENS),
        st.sampled_from(TOKENS),
    ),
    st.builds(
        decision_error, st.sampled_from(COSTS), st.sampled_from(TOKENS), st.sampled_from(TOKENS)
    ),
)
# Abschnitt 11.1: unerwartete Ausnahmen (Absturz) in decide und execute.
crash_items: st.SearchStrategy[ScriptItem] = st.just(Raise(RuntimeError("Bug im Adapter")))


@dataclass
class Scenario:
    task: Task
    script: list[ScriptItem]
    fingerprints: list[str]
    sizes: list[ScreenSize]
    execute_failures: list[Exception | None]
    confirm_answers: list[bool | Exception]
    goal_answers: list[bool | Exception]
    config: RunConfig = field(default_factory=RunConfig)
    # Abschnitt 11.10: Absturz in observe (am Anfang, nach Fehlern und während VERIFY).
    observe_failures: list[Exception | None] = field(default_factory=list)


scenarios = st.builds(
    Scenario,
    task=st.sampled_from(TASK_FACTORIES).map(lambda make: make()),
    script=st.lists(st.one_of(script_items, script_items, script_items, crash_items), max_size=40),
    fingerprints=st.lists(st.sampled_from(["A", "B"]), min_size=1, max_size=40),
    sizes=st.lists(st.sampled_from([SCREEN] * 9 + [OTHER_SCREEN]), min_size=1, max_size=40),
    execute_failures=st.lists(
        st.sampled_from([None, None, ExecutionError("x"), RuntimeError("Treiber weg")]),
        max_size=40,
    ),
    confirm_answers=st.lists(
        st.one_of(st.booleans(), st.just(RuntimeError("Dialog kaputt"))), max_size=10
    ),
    goal_answers=st.lists(st.one_of(st.booleans(), st.just(RuntimeError("kaputt"))), max_size=10),
    config=st.builds(
        RunConfig,
        budget=st.builds(
            BudgetLimits,
            max_steps=st.integers(min_value=1, max_value=12),
            max_cost_usd=st.sampled_from([Decimal("0.05"), Decimal("0.2"), Decimal("1")]),
            max_seconds=st.sampled_from([5.0, 1000.0]),
            max_tokens=st.sampled_from([None, 50, 5000]),
        ),
        policy=st.just(PolicyLimits()),
        loop_threshold=st.integers(min_value=2, max_value=4),
        max_consecutive_faults=st.integers(min_value=1, max_value=4),
    ),
    observe_failures=st.lists(
        st.sampled_from([None] * 19 + [RuntimeError("Kamera weg")]), max_size=40
    ),
)


@dataclass
class Observed:
    """Was bei jedem execute-Aufruf galt (für die Budget-Garantie)."""

    steps: int
    cost: Decimal
    tokens: int
    elapsed: float


def run_scenario(
    sc: Scenario, recorder: Recorder | None = None
) -> tuple[Harness, RunResult, list[Observed]]:
    """Führt das Szenario aus; mit `recorder` statt des `InMemoryRecorder` im Harness."""
    clock = FakeClock()
    start = clock.now()
    decider = ScriptedDecider(sc.script, clock=clock, seconds_per_call=1.0)
    observed: list[Observed] = []

    def on_execute(_action: ExecutableAction) -> None:
        observed.append(
            Observed(decider.calls, decider.cost_total, decider.tokens_total, clock.now() - start)
        )

    h = Harness(
        clock=clock,
        decider=decider,
        environment=FakeEnvironment(
            fingerprints=sc.fingerprints,
            sizes=sc.sizes,
            execute_results=sc.execute_failures,
            observe_errors=sc.observe_failures,
            on_execute=on_execute,
        ),
        human=FakeHumanGate(sc.confirm_answers, default=False),
        goal_check=FakeGoalCheck(sc.goal_answers, default=False),
        recorder=InMemoryRecorder(),
    )
    if recorder is None:
        return h, h.run(sc.task, sc.config), observed
    deps = RunnerDeps(
        decider=h.decider,
        environment=h.environment,
        human=h.human,
        goal_check=h.goal_check,
        recorder=recorder,
        clock=h.clock,
    )
    return h, run(sc.task, deps, sc.config), observed


def last_script_item(decider: ScriptedDecider) -> ScriptItem:
    """Der Skript-Eintrag, den der letzte `decide`-Aufruf geliefert hat."""
    index = decider.calls - 1
    return decider.script[index] if index < len(decider.script) else decider.default


PROPERTY_SETTINGS = settings(max_examples=300, deadline=None)


@PROPERTY_SETTINGS
@given(scenarios)
def test_run_ends_in_exactly_one_terminal_state(sc: Scenario) -> None:
    _, result, _ = run_scenario(sc)
    assert result.state in TERMINAL_STATES
    assert CAUSE_TO_STATE[result.cause] == result.state


@PROPERTY_SETTINGS
@given(scenarios)
def test_steps_are_bounded_and_each_step_has_one_record(sc: Scenario) -> None:
    h, result, _ = run_scenario(sc)
    assert result.steps <= sc.config.budget.max_steps
    assert result.steps == h.decider.calls
    assert len(result.history) == result.steps
    assert [r.step for r in result.history] == list(range(1, result.steps + 1))


@PROPERTY_SETTINGS
@given(scenarios)
def test_recorded_events_form_a_valid_path(sc: Scenario) -> None:
    h, result, _ = run_scenario(sc)
    assert_valid_recording(h.recorder.events, result, TRANSITIONS)


@PROPERTY_SETTINGS
@given(scenarios)
def test_nothing_is_executed_once_budget_is_exhausted(sc: Scenario) -> None:
    _, _, observed = run_scenario(sc)
    limits = sc.config.budget
    for o in observed:
        assert o.steps <= limits.max_steps
        assert o.cost <= limits.max_cost_usd
        assert limits.max_tokens is None or o.tokens <= limits.max_tokens
        assert o.elapsed <= limits.max_seconds


@PROPERTY_SETTINGS
@given(scenarios)
def test_only_allowed_or_approved_actions_reach_execute(sc: Scenario) -> None:
    h, _, _ = run_scenario(sc)
    approved = list(h.human.approved)
    for action in h.environment.attempted:
        verdict = check(sc.task, action, sc.config.policy)
        assert isinstance(verdict, Allow | Confirm), (action, verdict)
        if isinstance(verdict, Confirm):
            assert action in approved, action
            approved.remove(action)


@PROPERTY_SETTINGS
@given(scenarios)
def test_erfolg_only_after_positive_goal_check(sc: Scenario) -> None:
    h, result, _ = run_scenario(sc)
    if result.state == RunState.ERFOLG:
        assert result.cause == EndCause.GOAL_MET
        assert h.goal_check.results
        assert h.goal_check.results[-1] is True


@PROPERTY_SETTINGS
@given(scenarios)
def test_usage_counts_every_decision_and_overrun_is_bounded(sc: Scenario) -> None:
    h, result, _ = run_scenario(sc)
    assert result.usage.cost_usd == h.decider.cost_total
    assert result.usage.input_tokens + result.usage.output_tokens == h.decider.tokens_total
    largest_single_cost = max((Decimal(c) for c in COSTS), default=Decimal(0))
    assert result.usage.cost_usd <= sc.config.budget.max_cost_usd + largest_single_cost


@PROPERTY_SETTINGS
@given(scenarios)
def test_question_is_set_exactly_for_input_causes(sc: Scenario) -> None:
    _, result, _ = run_scenario(sc)
    # Version 3.4, Punkt 21: auch bei `goal_rejected` (in QUESTION_CAUSES, sobald es sie gibt).
    if result.cause in QUESTION_CAUSES:
        assert result.question is not None
        assert result.question.strip()
    else:
        assert result.question is None


@PROPERTY_SETTINGS
@given(scenarios)
def test_only_executable_actions_reach_execute(sc: Scenario) -> None:
    h, _, _ = run_scenario(sc)
    for action in h.environment.attempted:
        assert action.kind not in {"request_input", "finish"}


@settings(max_examples=100, deadline=None)
@given(scenarios)
def test_run_is_deterministic(sc: Scenario) -> None:
    _, first, _ = run_scenario(sc)
    _, second, _ = run_scenario(sc)
    assert first == second


# --- Abschnitt 11.10, 11.11, 11.13 ------------------------------------------------------------


@PROPERTY_SETTINGS
@given(scenarios)
def test_crash_record_is_last_and_only_on_crash(sc: Scenario) -> None:
    _, result, _ = run_scenario(sc)
    outcomes = [r.outcome for r in result.history]
    if StepOutcome.CRASH in outcomes:
        assert result.cause == EndCause.CRASH
        assert outcomes.index(StepOutcome.CRASH) == len(outcomes) - 1
    if result.cause != EndCause.CRASH:
        assert StepOutcome.CRASH not in outcomes


@PROPERTY_SETTINGS
@given(scenarios)
def test_crash_record_carries_decided_action_or_none(sc: Scenario) -> None:
    # 11.11: entschiedene Aktion, wenn decide eine geliefert hat; None, wenn decide abstürzte.
    h, result, _ = run_scenario(sc)
    if not result.history or result.history[-1].outcome != StepOutcome.CRASH:
        return
    item = last_script_item(h.decider)
    if isinstance(item, Raise):
        assert not isinstance(item.error, DecisionError)
        assert result.history[-1].action is None
    else:
        assert result.history[-1].action == item.action


@PROPERTY_SETTINGS
@given(scenarios)
def test_budget_exhausted_after_decision_marks_the_step(sc: Scenario) -> None:
    # 11.5 und 11.13: Endet der Lauf mit DECIDE --BUDGET_EXHAUSTED-->, ist der letzte Schritt
    # `budget_exhausted`, gleich welche Aktion (auch Finish(failure), RequestInput) entschieden war.
    h, result, _ = run_scenario(sc)
    last = h.recorder.events[-1]
    if last.from_state == RunState.DECIDE and last.event == RunEvent.BUDGET_EXHAUSTED:
        assert result.history[-1].outcome == StepOutcome.BUDGET_EXHAUSTED


@PROPERTY_SETTINGS
@given(scenarios)
def test_request_input_and_claim_failure_records_only_within_budget(sc: Scenario) -> None:
    # 11.13: `request_input` und `claim_failure` gibt es nur, wenn das Budget nach der
    # Entscheidung nicht überschritten war.
    h, result, _ = run_scenario(sc)
    limits = sc.config.budget
    if result.cause in {EndCause.REQUEST_INPUT, EndCause.CLAIM_FAILURE}:
        assert result.usage.cost_usd <= limits.max_cost_usd
        tokens = result.usage.input_tokens + result.usage.output_tokens
        assert limits.max_tokens is None or tokens <= limits.max_tokens
        start = FakeClock().now()  # Startwert jeder neuen FakeClock; nur der Decider stellt sie
        assert h.clock.now() - start <= limits.max_seconds


# 11.14/11.15: Übergänge, bei deren Aufzeichnung der Ausgang des laufenden Schritts noch offen ist
# (der nächste zuständige Baustein hat noch nicht geantwortet). Ein Recorder-Ausfall dort → `crash`.
OUTCOME_OPEN: frozenset[tuple[RunState, RunEvent]] = frozenset(
    {
        (RunState.DECIDE, RunEvent.DECIDED),
        (RunState.DECIDE, RunEvent.CLAIM_SUCCESS),
        (RunState.POLICY, RunEvent.ALLOW),
        (RunState.POLICY, RunEvent.NEEDS_CONFIRM),
        (RunState.CONFIRM, RunEvent.APPROVED),
    }
)


@settings(max_examples=200, deadline=None)
@given(scenarios, st.integers(min_value=1, max_value=60))
def test_recorder_failure_keeps_one_record_per_decide(sc: Scenario, fail_at: int) -> None:
    # 11.10, 11.14, 11.15: Vergleich mit demselben Lauf ohne Ausfall (run ist deterministisch).
    reference_h, reference, _ = run_scenario(sc)
    recorder = FailingRecorder(fail_at)
    h, result, _ = run_scenario(sc, recorder)
    assert result.steps == h.decider.calls
    assert len(result.history) == result.steps
    assert [r.step for r in result.history] == list(range(1, result.steps + 1))
    events = reference_h.recorder.events
    if fail_at > len(events):
        assert result == reference
        return
    assert result.state == RunState.FEHLGESCHLAGEN
    assert result.cause == EndCause.CRASH
    assert recorder.calls == fail_at
    failed = events[fail_at - 1]
    before = events[: fail_at - 1]

    # 11.15: aufgezeichnet wird, bevor der nächste Baustein aufgerufen wird.
    assert h.decider.calls == failed.step
    executes = sum(1 for e in before if e.to_state == RunState.EXECUTE)
    assert h.environment.attempted == reference_h.environment.attempted[:executes]
    confirms = sum(1 for e in before if e.to_state == RunState.CONFIRM)
    assert len(h.human.calls) == confirms
    goal_checks = sum(1 for e in before if e.to_state == RunState.GOAL_CHECK)
    assert h.goal_check.calls == goal_checks

    # 11.14: frühere Schritte unverändert; der laufende Schritt behält seinen feststehenden
    # Ausgang, nur bei offenem Ausgang wird er `crash`, nach dem Ausführen `executed`.
    simple = [(r.step, r.action, r.outcome) for r in result.history]
    expected = [(r.step, r.action, r.outcome) for r in reference.history[: result.steps]]
    key = (failed.from_state, failed.event)
    if expected and key in OUTCOME_OPEN:
        expected[-1] = (expected[-1][0], expected[-1][1], StepOutcome.CRASH)
    elif expected and key == (RunState.EXECUTE, RunEvent.EXECUTED):
        expected[-1] = (expected[-1][0], expected[-1][1], StepOutcome.EXECUTED)
    assert simple == expected


# --- Version 3.3, Punkte 17 und 18 ---------------------------------------------------------------

# Punkt 17: Ereignisse aus DECIDE, die auf einen decide-Aufruf folgen. Nur sie tragen `usage`.
USAGE_EVENTS: frozenset[RunEvent] = frozenset(
    {
        RunEvent.DECIDED,
        RunEvent.CLAIM_SUCCESS,
        RunEvent.CLAIM_FAILURE,
        RunEvent.REQUEST_INPUT,
        RunEvent.FAULT,
        RunEvent.TOO_MANY_FAULTS,
        RunEvent.BUDGET_EXHAUSTED,
    }
)


def with_bare_decision_errors(sc: Scenario, positions: set[int]) -> Scenario:
    """Ersetzt Skript-Einträge an `positions` durch `DecisionError` ohne `usage`."""
    script: list[ScriptItem] = [
        Raise(DecisionError("ohne Nutzung")) if i in positions else item
        for i, item in enumerate(sc.script)
    ]
    return replace(sc, script=script)


@PROPERTY_SETTINGS
@given(scenarios, st.sets(st.integers(min_value=0, max_value=39), max_size=10))
def test_recorded_usages_add_up_to_the_result_and_none_is_recorded_twice(
    base: Scenario, bare_positions: set[int]
) -> None:
    sc = with_bare_decision_errors(base, bare_positions)
    h, result, _ = run_scenario(sc)
    events = h.recorder.events

    # Erwartung pro decide-Aufruf: Decision → ihre Usage; DecisionError → seine Usage oder None;
    # Absturz in decide → kein Ereignis aus DECIDE mit Usage (CRASH trägt keine).
    expected: list[Usage | None] = []
    for index in range(h.decider.calls):
        item = sc.script[index] if index < len(sc.script) else h.decider.default
        if isinstance(item, Raise):
            if isinstance(item.error, DecisionError):
                expected.append(item.error.usage)
        else:
            expected.append(item.usage)

    after_decide = [
        e for e in events if e.from_state == RunState.DECIDE and e.event in USAGE_EVENTS
    ]
    assert [e.usage for e in after_decide] == expected
    for e in events:
        if not (e.from_state == RunState.DECIDE and e.event in USAGE_EVENTS):
            assert e.usage is None, (e.from_state, e.event, e.usage)

    recorded = [e.usage for e in events if e.usage is not None]
    assert sum(u.input_tokens for u in recorded) == result.usage.input_tokens
    assert sum(u.output_tokens for u in recorded) == result.usage.output_tokens
    assert sum((u.cost_usd for u in recorded), Decimal(0)) == result.usage.cost_usd


@PROPERTY_SETTINGS
@given(scenarios)
def test_human_always_receives_the_reason_of_the_policy(sc: Scenario) -> None:
    h, _, _ = run_scenario(sc)
    for call in h.human.calls:
        verdict = check(sc.task, call.action, sc.config.policy)
        assert isinstance(verdict, Confirm), (call.action, verdict)
        assert call.reason == verdict.reason


@PROPERTY_SETTINGS
@given(scenarios)
def test_events_from_observe_carry_no_action_and_from_verify_the_executed_one(
    sc: Scenario,
) -> None:
    # Punkt 19: OBSERVE → `action=None`; VERIFIED, LOOP_DETECTED, SCREEN_MISMATCH und
    # BUDGET_EXHAUSTED aus VERIFY → die gerade ausgeführte Aktion.
    h, _, _ = run_scenario(sc)
    executed: Action | None = None
    for e in h.recorder.events:
        if e.event == RunEvent.EXECUTED:
            executed = e.action
        if e.from_state == RunState.OBSERVE:
            assert e.action is None, (e.event, e.action)
        if e.from_state == RunState.VERIFY and e.event != RunEvent.CRASH:
            assert executed is not None
            assert e.action == executed, (e.event, e.action, executed)
