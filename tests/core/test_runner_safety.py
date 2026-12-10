"""Sicherheits- und Robustheitstests für `run` (Spezifikation: docs/SPEC-LAUFKERN.md, 6 und 8).

Schleifenerkennung, Ausnahmen aller Bausteine (fail closed, `run` wirft nie), Recorder-Ausfall.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from decimal import Decimal

import pytest
from fakes import (
    OTHER_SCREEN,
    SCREEN,
    FailingRecorder,
    Harness,
    Raise,
    RecordingPolicy,
    ScriptItem,
    assert_valid_recording,
    click,
    decision,
    decision_error,
    finish_failure,
    finish_success,
    harness,
    make_task,
    rejection_config,
    request_input,
)
from pydantic import ValidationError
from spec_tables import CAUSE_TO_STATE, TRANSITIONS

from click_agent.core.budget import BudgetLimits
from click_agent.core.protocols import ExecutionError, StepOutcome
from click_agent.core.runner import EndCause, RunConfig, RunnerDeps, RunResult, run
from click_agent.core.state_machine import RunEvent, RunState
from click_agent.domain.actions import Action, Key, Point, Scroll, Wait
from click_agent.domain.task import ConfirmRegion, Region, Task

S = RunState
E = RunEvent
OUT = StepOutcome
OUTSIDE = click(500, 5)


def check_result(h: Harness, result: RunResult) -> None:
    assert CAUSE_TO_STATE[result.cause] == result.state
    # Abschnitt 11.1: jeder Schritt hat genau einen StepRecord, auch bei einem Absturz.
    assert result.steps == h.decider.calls
    assert len(result.history) == result.steps
    assert [r.step for r in result.history] == list(range(1, result.steps + 1))
    assert_valid_recording(h.recorder.events, result, TRANSITIONS)


def assert_loop(h: Harness, result: RunResult, steps: int) -> None:
    check_result(h, result)
    assert result.state == S.BRAUCHT_INPUT
    assert result.cause == EndCause.LOOP
    assert result.steps == steps
    assert result.question is not None
    assert result.question.strip()
    assert result.history[-1].outcome == OUT.LOOP_DETECTED
    assert h.transitions()[-1] == (S.VERIFY, E.LOOP_DETECTED, S.BRAUCHT_INPUT)


# --- Schleifenerkennung --------------------------------------------------------------------------


def test_loop_is_detected_exactly_at_third_identical_action() -> None:
    h = harness(default=decision(click(1, 1)))
    result = h.run()
    assert_loop(h, result, steps=3)
    assert len(h.environment.attempted) == 3
    assert [r.outcome for r in result.history] == [OUT.EXECUTED, OUT.EXECUTED, OUT.LOOP_DETECTED]


def test_two_identical_actions_are_not_a_loop() -> None:
    h = harness([decision(click(1, 1)), decision(click(1, 1)), decision(finish_success())])
    result = h.run()
    check_result(h, result)
    assert result.state == S.ERFOLG


def test_three_waits_without_screen_change_are_a_loop() -> None:
    h = harness(default=decision(Wait(seconds=1.0)))
    assert_loop(h, h.run(), steps=3)


def test_identical_actions_with_different_expectation_are_a_loop() -> None:
    h = harness(
        [
            decision(click(1, 1, expectation="Menü öffnet sich")),
            decision(click(1, 1, expectation="jetzt aber")),
            decision(click(1, 1)),
        ]
    )
    assert_loop(h, h.run(), steps=3)


def test_key_chords_in_different_spelling_are_a_loop() -> None:
    h = harness(
        [
            decision(Key(keys=("ctrl", "s"))),
            decision(Key(keys=("S", "Control"))),
            decision(Key(keys=("s", "CTRL"))),
        ]
    )
    assert_loop(h, h.run(), steps=3)


def test_screen_change_prevents_loop() -> None:
    h = harness(
        [decision(click(1, 1))] * 3 + [decision(finish_success())],
        fingerprints=None,  # jede Beobachtung anders
    )
    result = h.run()
    check_result(h, result)
    assert result.state == S.ERFOLG


def test_screen_change_resets_loop_counting() -> None:
    # Beobachtungen: Start A, nach 1. Aktion A, nach 2. B (Änderung), danach B.
    # Erst die 3., 4. und 5. Aktion sind drei gleiche ohne Änderung.
    h = harness(default=decision(click(1, 1)), fingerprints=["A", "A", "B"])
    assert_loop(h, h.run(), steps=5)


def test_first_action_changing_screen_does_not_count_toward_loop() -> None:
    # Start A, danach immer B: die 1. Aktion ändert den Bildschirm, 2.-4. nicht.
    h = harness(default=decision(click(1, 1)), fingerprints=["A", "B"])
    assert_loop(h, h.run(), steps=4)


def test_different_action_in_between_resets_loop_counting() -> None:
    same = decision(click(1, 1))
    h = harness([same, same, decision(click(2, 2)), same, same, decision(finish_success())])
    result = h.run()
    check_result(h, result)
    assert result.state == S.ERFOLG


# Fabriken statt fertiger Objekte: Parameterlisten werden beim Import ausgewertet.
INTERRUPTIONS: list[Callable[[], ScriptItem]] = [lambda: decision(OUTSIDE), decision_error]


@pytest.mark.parametrize("interruption", INTERRUPTIONS, ids=["deny", "decision-error"])
def test_deny_or_decision_error_in_between_does_not_reset_loop(
    interruption: Callable[[], ScriptItem],
) -> None:
    same = decision(click(1, 1))
    h = harness([same, same, interruption(), same])
    assert_loop(h, h.run(), steps=4)


def test_execution_error_in_between_does_not_reset_loop() -> None:
    same = decision(click(1, 1))
    h = harness([same, same, same, same], execute_results=[None, None, ExecutionError("x")])
    result = h.run()
    assert_loop(h, result, steps=4)
    assert len(h.environment.executed) == 3


# --- Reihenfolge in VERIFY: Bildschirmgröße, dann Schleife, dann Budget (Abschnitt 11.8) -------


def test_screen_mismatch_wins_over_loop_in_verify() -> None:
    # Nach der 3. gleichen Aktion ohne Bildschirmänderung ist zugleich die Größe falsch.
    h = harness(default=decision(click(1, 1)), sizes=[SCREEN, SCREEN, SCREEN, OTHER_SCREEN])
    result = h.run()
    check_result(h, result)
    assert result.state == S.FEHLGESCHLAGEN
    assert result.cause == EndCause.SCREEN_MISMATCH
    assert result.steps == 3
    assert result.question is None
    assert OUT.LOOP_DETECTED not in [r.outcome for r in result.history]
    assert h.transitions()[-1] == (S.VERIFY, E.SCREEN_MISMATCH, S.FEHLGESCHLAGEN)


def test_loop_wins_over_exhausted_step_budget_in_verify() -> None:
    h = harness(default=decision(click(1, 1)))
    result = h.run(config=RunConfig(budget=BudgetLimits(max_steps=3)))
    assert_loop(h, result, steps=3)


def test_loop_wins_over_exhausted_cost_budget_in_verify() -> None:
    # 3 x 0.05 = 0.15: nach der 3. Entscheidung nicht > 0.15, in VERIFY aber >= 0.15.
    h = harness(default=decision(click(1, 1), cost="0.05"))
    result = h.run(config=RunConfig(budget=BudgetLimits(max_cost_usd=Decimal("0.15"))))
    assert_loop(h, result, steps=3)
    assert len(h.environment.executed) == 3


def test_loop_wins_over_exhausted_time_budget_in_verify() -> None:
    h = harness(default=decision(click(1, 1)), seconds_per_decide=10.0)
    result = h.run(config=RunConfig(budget=BudgetLimits(max_seconds=30.0)))
    assert_loop(h, result, steps=3)


def test_screen_mismatch_wins_over_loop_and_budget_in_verify() -> None:
    h = harness(default=decision(click(1, 1)), sizes=[SCREEN, SCREEN, SCREEN, OTHER_SCREEN])
    result = h.run(config=RunConfig(budget=BudgetLimits(max_steps=3)))
    check_result(h, result)
    assert result.cause == EndCause.SCREEN_MISMATCH
    assert h.transitions()[-1] == (S.VERIFY, E.SCREEN_MISMATCH, S.FEHLGESCHLAGEN)


def test_loop_threshold_is_configurable() -> None:
    h = harness(default=decision(Scroll(point=Point(x=5, y=5), dx=0, dy=3)))
    assert_loop(h, h.run(config=RunConfig(loop_threshold=2)), steps=2)


# --- Ausnahmen: fail closed, run wirft nie -------------------------------------------------------


def _validation_error() -> ValidationError:
    try:
        Point.model_validate({"x": -1, "y": 0})
    except ValidationError as error:
        return error
    raise AssertionError("Point(x=-1) hätte ValidationError werfen müssen")


def test_exception_in_first_observe_crashes_cleanly() -> None:
    h = harness([decision(finish_success())], observe_errors=[RuntimeError("Kamera weg")])
    result = h.run()
    check_result(h, result)
    assert result.state == S.FEHLGESCHLAGEN
    assert result.cause == EndCause.CRASH
    assert result.steps == 0
    assert result.history == ()  # Abschnitt 11.1: Absturz in observe erzeugt keinen StepRecord
    assert h.decider.calls == 0
    assert h.transitions()[-1] == (S.OBSERVE, E.CRASH, S.FEHLGESCHLAGEN)


def test_exception_in_observe_after_action_crashes_cleanly() -> None:
    h = harness(
        [decision(click(1, 1)), decision(finish_success())],
        observe_errors=[None, RuntimeError("Kamera weg")],
    )
    result = h.run()
    check_result(h, result)
    assert result.cause == EndCause.CRASH
    assert h.transitions()[-1] == (S.VERIFY, E.CRASH, S.FEHLGESCHLAGEN)
    # Abschnitte 11.10, 11.14: Die Aktion war schon ausgeführt, der Ausgang steht fest und bleibt
    # `executed`; kein zusätzlicher StepRecord für den Absturz in observe.
    assert result.steps == 1
    assert [r.outcome for r in result.history] == [OUT.EXECUTED]
    assert result.history[0].action == click(1, 1)


def test_exception_in_observe_after_third_identical_action_keeps_executed() -> None:
    # Abschnitt 11.16: Absturz in observe während VERIFY nach der 3. gleichen Aktion. Ohne neue
    # Beobachtung gibt es keine Schleifenerkennung; der feststehende Ausgang `executed` bleibt.
    h = harness(
        default=decision(click(1, 1)),
        observe_errors=[None, None, None, RuntimeError("Kamera weg")],
    )
    result = h.run()
    check_result(h, result)
    assert result.cause == EndCause.CRASH
    assert result.steps == 3
    assert len(h.environment.executed) == 3
    assert [r.outcome for r in result.history] == [OUT.EXECUTED] * 3
    assert h.transitions()[-1] == (S.VERIFY, E.CRASH, S.FEHLGESCHLAGEN)


def test_validation_error_in_observe_after_confirmed_action_keeps_executed() -> None:
    task = make_task(confirm_rules=(ConfirmRegion(region=Region(x=0, y=0, width=20, height=20)),))
    h = harness(
        [decision(click(5, 5)), decision(finish_success())],
        confirm_answers=[True],
        observe_errors=[None, _validation_error()],
    )
    result = h.run(task)
    check_result(h, result)
    assert result.cause == EndCause.CRASH
    assert h.environment.executed == [click(5, 5)]
    assert [(r.step, r.action, r.outcome) for r in result.history] == [
        (1, click(5, 5), OUT.EXECUTED)
    ]


def test_exception_in_observe_after_fault_crashes_cleanly() -> None:
    h = harness(
        [decision(OUTSIDE), decision(finish_success())],
        observe_errors=[None, RuntimeError("Kamera weg")],
    )
    result = h.run()
    check_result(h, result)
    assert result.cause == EndCause.CRASH
    assert h.transitions()[-1] == (S.OBSERVE, E.CRASH, S.FEHLGESCHLAGEN)
    assert [r.outcome for r in result.history] == [OUT.DENIED]  # kein StepRecord für observe


@pytest.mark.parametrize(
    "error",
    [RuntimeError("Bug im Adapter"), _validation_error(), KeyError("x")],
    ids=["runtime", "validation", "keyerror"],
)
def test_unexpected_exception_in_decide_crashes_cleanly(error: Exception) -> None:
    h = harness([Raise(error), decision(finish_success())])
    result = h.run()
    check_result(h, result)
    assert result.state == S.FEHLGESCHLAGEN
    assert result.cause == EndCause.CRASH
    assert h.decider.calls == 1
    assert h.transitions()[-1] == (S.DECIDE, E.CRASH, S.FEHLGESCHLAGEN)
    assert result.steps == 1
    assert [r.outcome for r in result.history] == [OUT.CRASH]  # Abschnitt 11.1
    assert result.history[0].action is None  # Abschnitt 11.11: decide selbst abgestürzt


def test_crash_in_decide_after_earlier_steps_adds_one_crash_record() -> None:
    h = harness([decision(click(1, 1)), decision(OUTSIDE), Raise(RuntimeError("Bug"))])
    result = h.run()
    check_result(h, result)
    assert result.cause == EndCause.CRASH
    assert result.steps == 3
    assert [r.outcome for r in result.history] == [OUT.EXECUTED, OUT.DENIED, OUT.CRASH]
    assert [r.action for r in result.history] == [click(1, 1), OUTSIDE, None]  # Abschnitt 11.11


@pytest.mark.parametrize(
    "error", [ValueError("x"), RuntimeError("x"), _validation_error()], ids=["value", "rt", "val"]
)
def test_unexpected_exception_in_execute_crashes_cleanly(error: Exception) -> None:
    h = harness([decision(click(1, 1)), decision(finish_success())], execute_results=[error])
    result = h.run()
    check_result(h, result)
    assert result.cause == EndCause.CRASH
    assert h.transitions()[-1] == (S.EXECUTE, E.CRASH, S.FEHLGESCHLAGEN)
    assert result.steps == 1
    assert [r.outcome for r in result.history] == [OUT.CRASH]  # Abschnitt 11.1
    assert result.history[0].action == click(1, 1)  # Abschnitt 11.11: entschiedene Aktion


def test_crash_in_execute_after_executed_action_adds_one_crash_record() -> None:
    h = harness(
        [decision(click(1, 1)), decision(click(2, 2)), decision(finish_success())],
        execute_results=[None, RuntimeError("Treiber weg")],
    )
    result = h.run()
    check_result(h, result)
    assert result.cause == EndCause.CRASH
    assert result.steps == 2
    assert [r.outcome for r in result.history] == [OUT.EXECUTED, OUT.CRASH]
    assert [r.action for r in result.history] == [click(1, 1), click(2, 2)]  # Abschnitt 11.11


def test_crash_in_execute_of_confirmed_action_adds_one_crash_record() -> None:
    task = make_task(confirm_rules=(ConfirmRegion(region=Region(x=0, y=0, width=20, height=20)),))
    h = harness(
        [decision(click(5, 5)), decision(finish_success())],
        confirm_answers=[True],
        execute_results=[RuntimeError("Treiber weg")],
    )
    result = h.run(task)
    check_result(h, result)
    assert result.cause == EndCause.CRASH
    assert [r.outcome for r in result.history] == [OUT.CRASH]
    assert result.history[0].action == click(5, 5)  # Abschnitt 11.11
    assert h.transitions()[-1] == (S.EXECUTE, E.CRASH, S.FEHLGESCHLAGEN)


def test_exception_in_goal_check_counts_as_not_met() -> None:
    h = harness(
        [decision(finish_success()), decision(finish_success())],
        goal_answers=[RuntimeError("Prüfung kaputt"), True],
    )
    result = h.run()
    check_result(h, result)
    assert result.state == S.ERFOLG
    assert [r.outcome for r in result.history] == [OUT.GOAL_NOT_MET, OUT.GOAL_MET]


def test_repeated_exception_in_goal_check_never_yields_erfolg() -> None:
    # SPEC-LAUFKERN 3.4, Punkt 21: eine Ausnahme in der Zielprüfung zählt fail closed als Ablehnung;
    # nach der 2. Ablehnung (Standard `max_goal_rejections=2`) fragt der Lauf den Menschen.
    h = harness(default=decision(finish_success()), goal_answers=[RuntimeError("kaputt")] * 10)
    result = h.run()
    check_result(h, result)
    assert result.state != S.ERFOLG
    assert result.state == S.BRAUCHT_INPUT
    assert result.cause == EndCause("goal_rejected")  # typneutral vor der Umsetzung (Punkt 21)
    assert result.question
    assert [r.outcome for r in result.history] == [OUT.GOAL_NOT_MET, OUT.GOAL_NOT_MET]


def test_repeated_goal_check_exception_hits_fault_counter_under_higher_rejection_limit() -> None:
    # Grenze für Ablehnungen über dem Fehlerzähler (Standard 3): TOO_MANY_FAULTS, nie ERFOLG.
    h = harness(default=decision(finish_success()), goal_answers=[RuntimeError("kaputt")] * 10)
    result = h.run(config=rejection_config(5))
    check_result(h, result)
    assert result.state != S.ERFOLG
    assert result.state == S.FEHLGESCHLAGEN
    assert result.cause == EndCause.TOO_MANY_FAULTS
    assert result.steps == 3


# --- Recorder-Ausfall ----------------------------------------------------------------------------


@pytest.mark.parametrize("fail_at", range(1, 9))
def test_exception_in_recorder_fails_without_further_recording(fail_at: int) -> None:
    h = harness([decision(click(1, 1)), decision(finish_success())])
    recorder = FailingRecorder(fail_at)
    deps = RunnerDeps(
        decider=h.decider,
        environment=h.environment,
        human=h.human,
        goal_check=h.goal_check,
        recorder=recorder,
        clock=h.clock,
    )
    result = run(make_task(), deps)
    assert result.state == S.FEHLGESCHLAGEN
    assert result.cause == EndCause.CRASH
    assert recorder.calls == fail_at
    # Abschnitt 11.10: auch bei Recorder-Ausfall hat jeder decide-Aufruf genau einen StepRecord.
    assert result.steps == h.decider.calls
    assert len(result.history) == result.steps
    assert [r.step for r in result.history] == list(range(1, result.steps + 1))


# Abschnitte 11.10, 11.14, 11.15: Recorder-Ausfall mitten im Schritt. Ein Recorder-Aufruf pro
# Übergang (Abschnitt 8.8), aufgezeichnet bevor der nächste Baustein aufgerufen wird (11.15). Der
# Ausgang steht fest, sobald der zuständige Baustein geantwortet hat (11.14); ein späterer
# Recorder-Ausfall ändert ihn nicht mehr, der Lauf endet trotzdem in CRASH.


def confirm_region_task() -> Task:
    """Aufgabe mit Bestätigungsregion oben links (im Test gebaut, nicht beim Import)."""
    return make_task(confirm_rules=(ConfirmRegion(region=Region(x=0, y=0, width=20, height=20)),))


@dataclass
class RecorderFailureRun:
    h: Harness
    policy: RecordingPolicy
    recorder: FailingRecorder
    result: RunResult

    def records(self) -> list[tuple[int, Action | None, StepOutcome]]:
        return [(r.step, r.action, r.outcome) for r in self.result.history]


def run_with_failing_recorder(
    fail_at: int,
    script: Sequence[ScriptItem],
    *,
    task: Task | None = None,
    confirm_answers: Sequence[bool | Exception] = (),
    goal_answers: Sequence[bool | Exception] = (),
) -> RecorderFailureRun:
    h = harness(script, confirm_answers=confirm_answers, goal_answers=goal_answers)
    policy = RecordingPolicy()
    recorder = FailingRecorder(fail_at)
    deps = RunnerDeps(
        decider=h.decider,
        environment=h.environment,
        human=h.human,
        goal_check=h.goal_check,
        recorder=recorder,
        clock=h.clock,
        policy=policy,
    )
    result = run(task if task is not None else make_task(), deps)
    assert result.state == S.FEHLGESCHLAGEN
    assert result.cause == EndCause.CRASH
    assert recorder.calls == fail_at
    assert result.steps == h.decider.calls
    assert len(result.history) == result.steps
    assert [r.step for r in result.history] == list(range(1, result.steps + 1))
    return RecorderFailureRun(h, policy, recorder, result)


# Ablauf von [Klick, Finish(success)] mit erreichtem Ziel:
#   1 START, 2 OBSERVED, 3 DECIDED (Schritt 1), 4 ALLOW, 5 EXECUTED, 6 VERIFIED,
#   7 CLAIM_SUCCESS (Schritt 2), 8 GOAL_MET.
CLICK_THEN_FINISH: list[ScriptItem] = [decision(click(1, 1)), decision(finish_success())]


@pytest.mark.parametrize("fail_at", [1, 2], ids=["start", "observed"])
def test_recorder_failure_before_first_decide_creates_no_step_record(fail_at: int) -> None:
    # 11.15: OBSERVED wird aufgezeichnet, bevor decide aufgerufen wird.
    r = run_with_failing_recorder(fail_at, CLICK_THEN_FINISH)
    assert r.h.decider.calls == 0
    assert r.result.history == ()


def test_recorder_failure_on_decided_calls_neither_policy_nor_execute() -> None:
    # 11.15: Ausfall bei DECIDED → keine Policy, keine Ausführung; `crash` mit entschiedener Aktion.
    r = run_with_failing_recorder(3, CLICK_THEN_FINISH)
    assert r.h.decider.calls == 1
    assert r.policy.calls == []
    assert r.h.environment.attempted == []
    assert r.records() == [(1, click(1, 1), OUT.CRASH)]


def test_recorder_failure_on_allow_does_not_execute() -> None:
    # 11.15: Ausfall bei ALLOW → Aktion wird nicht ausgeführt; `crash` mit entschiedener Aktion.
    r = run_with_failing_recorder(4, CLICK_THEN_FINISH)
    assert len(r.policy.calls) == 1
    assert r.h.environment.attempted == []
    assert r.records() == [(1, click(1, 1), OUT.CRASH)]


@pytest.mark.parametrize("fail_at", [5, 6], ids=["executed", "verified"])
def test_recorder_failure_after_execution_keeps_executed(fail_at: int) -> None:
    # 11.14: Aktion ausgeführt → `executed` steht fest.
    r = run_with_failing_recorder(fail_at, CLICK_THEN_FINISH)
    assert r.h.environment.executed == [click(1, 1)]
    assert r.records() == [(1, click(1, 1), OUT.EXECUTED)]


def test_recorder_failure_on_executed_does_not_observe_again() -> None:
    # 11.15: Ausfall bei EXECUTED → observe in VERIFY wird nicht mehr aufgerufen.
    r = run_with_failing_recorder(5, CLICK_THEN_FINISH)
    assert r.h.environment.observe_calls == 1


def test_recorder_failure_on_claim_success_skips_goal_check_and_records_crash() -> None:
    # 11.15: Ausfall bei CLAIM_SUCCESS → GoalCheck wird nicht aufgerufen, Ausgang noch offen.
    r = run_with_failing_recorder(7, CLICK_THEN_FINISH)
    assert r.h.goal_check.calls == 0
    assert r.records() == [
        (1, click(1, 1), OUT.EXECUTED),
        (2, finish_success(), OUT.CRASH),
    ]


def test_recorder_failure_on_goal_met_keeps_goal_met() -> None:
    # 11.14: GoalCheck hat geantwortet → `goal_met` steht fest; der Lauf endet trotzdem in CRASH.
    r = run_with_failing_recorder(8, CLICK_THEN_FINISH)
    assert r.h.goal_check.calls == 1
    assert r.records() == [
        (1, click(1, 1), OUT.EXECUTED),
        (2, finish_success(), OUT.GOAL_MET),
    ]


def test_recorder_failure_on_goal_not_met_keeps_goal_not_met() -> None:
    # 1 START, 2 OBSERVED, 3 CLAIM_SUCCESS, 4 GOAL_NOT_MET.
    r = run_with_failing_recorder(
        4, [decision(finish_success()), decision(finish_success())], goal_answers=[False]
    )
    assert r.h.decider.calls == 1
    assert r.records() == [(1, finish_success(), OUT.GOAL_NOT_MET)]


def test_recorder_failure_on_goal_check_budget_exhausted_keeps_budget_exhausted() -> None:
    # 11.5 und 11.14: Finish(success) über Budget, Ziel nicht erreicht → `budget_exhausted`.
    # 1 START, 2 OBSERVED, 3 CLAIM_SUCCESS, 4 BUDGET_EXHAUSTED (aus GOAL_CHECK).
    r = run_with_failing_recorder(
        4, [decision(finish_success(), cost="0.60")], goal_answers=[False]
    )
    assert r.records() == [(1, finish_success(), OUT.BUDGET_EXHAUSTED)]


def test_recorder_failure_on_fault_keeps_decision_error() -> None:
    # 11.14: DecisionError → `decision_error` steht fest; 1 START, 2 OBSERVED, 3 FAULT.
    r = run_with_failing_recorder(3, [decision_error(), decision(finish_success())])
    assert r.h.decider.calls == 1
    assert r.records() == [(1, None, OUT.DECISION_ERROR)]


def test_recorder_failure_on_too_many_faults_keeps_decision_error() -> None:
    # 1 START, 2 OBSERVED, 3 FAULT, 4 OBSERVED, 5 FAULT, 6 OBSERVED, 7 TOO_MANY_FAULTS.
    r = run_with_failing_recorder(7, [decision_error()] * 3)
    assert r.records() == [(i, None, OUT.DECISION_ERROR) for i in (1, 2, 3)]


def test_recorder_failure_on_deny_keeps_denied() -> None:
    # 11.14: Policy sagt Deny → `denied` steht fest; 1 START, 2 OBSERVED, 3 DECIDED, 4 DENY.
    r = run_with_failing_recorder(4, [decision(OUTSIDE), decision(finish_success())])
    assert r.h.environment.attempted == []
    assert r.records() == [(1, OUTSIDE, OUT.DENIED)]


def test_recorder_failure_on_needs_confirm_does_not_ask_human() -> None:
    # 11.15: Ausfall bei NEEDS_CONFIRM → der Mensch wird nicht gefragt; Ausgang noch offen.
    # 1 START, 2 OBSERVED, 3 DECIDED, 4 NEEDS_CONFIRM.
    r = run_with_failing_recorder(4, [decision(click(5, 5))], task=confirm_region_task())
    assert r.h.human.calls == []
    assert r.h.environment.attempted == []
    assert r.records() == [(1, click(5, 5), OUT.CRASH)]


def test_recorder_failure_on_approved_does_not_execute() -> None:
    # 11.15: Ausfall bei APPROVED → nicht ausführen; 5 APPROVED.
    r = run_with_failing_recorder(
        5, [decision(click(5, 5))], task=confirm_region_task(), confirm_answers=[True]
    )
    assert len(r.h.human.calls) == 1
    assert r.h.environment.attempted == []
    assert r.records() == [(1, click(5, 5), OUT.CRASH)]


def test_recorder_failure_on_rejected_keeps_rejected() -> None:
    # 11.14: Mensch lehnt ab → `rejected` steht fest; 5 REJECTED.
    r = run_with_failing_recorder(
        5, [decision(click(5, 5))], task=confirm_region_task(), confirm_answers=[False]
    )
    assert r.h.environment.attempted == []
    assert r.records() == [(1, click(5, 5), OUT.REJECTED)]


def test_recorder_failure_on_claim_failure_keeps_claim_failure() -> None:
    # 11.14: Finish(failure) → `claim_failure` steht fest; 1 START, 2 OBSERVED, 3 CLAIM_FAILURE.
    r = run_with_failing_recorder(3, [decision(finish_failure())])
    assert r.records() == [(1, finish_failure(), OUT.CLAIM_FAILURE)]


def test_recorder_failure_on_request_input_keeps_request_input() -> None:
    # 11.14: RequestInput → `request_input` steht fest; 3 REQUEST_INPUT.
    r = run_with_failing_recorder(3, [decision(request_input())])
    assert r.result.question is None  # Ursache ist crash, nicht request_input (Abschnitt 8)
    assert r.records() == [(1, request_input(), OUT.REQUEST_INPUT)]


@pytest.mark.parametrize(
    "item", [decision(finish_failure(), cost="0.60"), decision(request_input(), cost="0.60")]
)
def test_recorder_failure_on_budget_exhausted_after_decision_keeps_budget_exhausted(
    item: ScriptItem,
) -> None:
    # 11.13 und 11.14: Budget-Vorrang gilt weiter; 3 BUDGET_EXHAUSTED (aus DECIDE).
    r = run_with_failing_recorder(3, [item])
    assert [outcome for _, _, outcome in r.records()] == [OUT.BUDGET_EXHAUSTED]


def test_recorder_failure_on_execution_error_fault_keeps_execution_error() -> None:
    # 11.14: execute warf ExecutionError → `execution_error` steht fest.
    # 1 START, 2 OBSERVED, 3 DECIDED, 4 ALLOW, 5 FAULT (aus EXECUTE).
    h = harness(
        [decision(click(1, 1)), decision(finish_success())],
        execute_results=[ExecutionError("Fenster weg")],
    )
    recorder = FailingRecorder(5)
    deps = RunnerDeps(
        decider=h.decider,
        environment=h.environment,
        human=h.human,
        goal_check=h.goal_check,
        recorder=recorder,
        clock=h.clock,
    )
    result = run(make_task(), deps)
    assert result.cause == EndCause.CRASH
    assert [(x.step, x.action, x.outcome) for x in result.history] == [
        (1, click(1, 1), OUT.EXECUTION_ERROR)
    ]


def test_recorder_failure_on_loop_detected_keeps_loop_detected() -> None:
    # 11.14: Schleifenerkennung hat nach der Beobachtung entschieden; der spätere Ausfall beim
    # Aufzeichnen von LOOP_DETECTED ändert den Ausgang nicht mehr.
    # Je Schritt 4 Aufrufe (DECIDED, ALLOW, EXECUTED, VERIFIED/LOOP_DETECTED) nach START, OBSERVED:
    # LOOP_DETECTED ist Aufruf 2 + 3 * 4 = 14.
    r = run_with_failing_recorder(14, [decision(click(1, 1))] * 3)
    assert r.records() == [
        (1, click(1, 1), OUT.EXECUTED),
        (2, click(1, 1), OUT.EXECUTED),
        (3, click(1, 1), OUT.LOOP_DETECTED),
    ]
