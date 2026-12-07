"""Stopp durch den Menschen (Spezifikation: docs/SPEC-DEMO-UI.md, Abschnitte 2 und 11.1).

- `RunEvent.STOPPED`, `EndCause.STOPPED_BY_HUMAN`, `RunnerDeps.stop_requested` (Standard: `False`).
- Übergänge `(OBSERVE, STOPPED)` und `(DECIDE, STOPPED)` → ABGEBROCHEN (1.1, Abschnitt 13.1);
  alle anderen Paare werfen.
- Reihenfolge in OBSERVE: Beobachtung samt Bildschirmprüfung, dann Stopp, dann Budget.
- In DECIDE wird der Stopp als Erstes geprüft, vor `count_step` und vor `decide`.
- Ausnahme in `stop_requested` → CRASH (fail closed). Kein StepRecord für den Stopp.
"""

from __future__ import annotations

from collections.abc import Callable

import pytest
from fakes import (
    OTHER_SCREEN,
    SCREEN,
    Harness,
    assert_valid_recording,
    click,
    decision,
    decision_error,
    harness,
    make_task,
)
from hypothesis import given, settings
from hypothesis import strategies as st
from spec_tables import CAUSE_TO_STATE, TRANSITIONS

from click_agent.core.budget import BudgetLimits
from click_agent.core.runner import EndCause, RunConfig, RunnerDeps, RunResult, run
from click_agent.core.state_machine import InvalidTransition, RunEvent, RunState, transition
from click_agent.record.memory import InMemoryRecorder

S = RunState
E = RunEvent

# Viele Fehler in Folge erlauben, damit jeder Schritt über FAULT nach OBSERVE zurückkehrt.
MANY_FAULTS = RunConfig(max_consecutive_faults=1000, budget=BudgetLimits(max_steps=1000))


def stop_after_calls(h: Harness, n: int) -> Callable[[], bool]:
    """Stopp, sobald der Decider `n`-mal aufgerufen wurde."""
    return lambda: h.decider.calls >= n


def run_with_stop(
    h: Harness, stop: Callable[[], bool], config: RunConfig | None = None
) -> RunResult:
    deps = RunnerDeps(
        decider=h.decider,
        environment=h.environment,
        human=h.human,
        goal_check=h.goal_check,
        recorder=h.recorder,
        clock=h.clock,
        stop_requested=stop,
    )
    return run(make_task(), deps, config)


def check_result(h: Harness, result: RunResult) -> None:
    assert CAUSE_TO_STATE[result.cause] == result.state
    assert result.steps == h.decider.calls
    assert len(result.history) == result.steps
    assert_valid_recording(h.recorder.events, result, TRANSITIONS)


# --- Zustandsmaschine -----------------------------------------------------------------------------


def test_stopped_event_and_cause_have_specified_values() -> None:
    assert RunEvent.STOPPED.value == "stopped"
    assert EndCause.STOPPED_BY_HUMAN.value == "stopped_by_human"


def test_stopped_in_observe_leads_to_abgebrochen() -> None:
    assert transition(S.OBSERVE, E.STOPPED) == S.ABGEBROCHEN


def test_stopped_in_decide_leads_to_abgebrochen() -> None:
    assert transition(S.DECIDE, E.STOPPED) == S.ABGEBROCHEN


@given(state=st.sampled_from([s for s in RunState if s not in {S.OBSERVE, S.DECIDE}]))
def test_stopped_from_any_other_state_is_invalid(state: RunState) -> None:
    with pytest.raises(InvalidTransition):
        transition(state, E.STOPPED)


# --- RunnerDeps -----------------------------------------------------------------------------------


def test_runner_deps_default_stop_requested_is_false() -> None:
    h = harness()
    deps = RunnerDeps(
        decider=h.decider,
        environment=h.environment,
        human=h.human,
        goal_check=h.goal_check,
        recorder=InMemoryRecorder(),
        clock=h.clock,
    )
    assert deps.stop_requested() is False


def test_never_stopping_run_is_unchanged() -> None:
    h = harness([decision(click(1, 1))])
    result = run_with_stop(h, lambda: False)
    check_result(h, result)
    assert result.cause != EndCause.STOPPED_BY_HUMAN
    assert all(e.event != E.STOPPED for e in h.recorder.events)


# --- Ablauf ---------------------------------------------------------------------------------------


def test_stop_at_start_ends_abgebrochen_without_deciding() -> None:
    h = harness([decision(click(1, 1))])
    result = run_with_stop(h, lambda: True)
    check_result(h, result)
    assert result.state == S.ABGEBROCHEN
    assert result.cause == EndCause.STOPPED_BY_HUMAN
    assert result.steps == 0
    assert result.history == ()
    assert result.question is None
    assert h.decider.calls == 0
    assert h.environment.executed == []
    assert h.transitions()[-1] == (S.OBSERVE, E.STOPPED, S.ABGEBROCHEN)


def test_stop_reason_names_the_human() -> None:
    # Schlüsselwort statt Wortlaut (SPEC-LAUFKERN 11.20); Spezifikation: „Vom Menschen gestoppt.“
    result = run_with_stop(harness(), lambda: True)
    assert "gestoppt" in result.reason.lower()


def test_observation_happens_before_stop_check() -> None:
    h = harness()
    calls_at_stop: list[int] = []

    def stop() -> bool:
        calls_at_stop.append(h.environment.observe_calls)
        return True

    run_with_stop(h, stop)
    assert calls_at_stop
    assert calls_at_stop[0] == 1, "stop_requested muss nach observe() geprüft werden"


def test_screen_mismatch_wins_over_stop() -> None:
    h = harness(sizes=[OTHER_SCREEN])
    result = run_with_stop(h, lambda: True)
    check_result(h, result)
    assert result.cause == EndCause.SCREEN_MISMATCH
    assert h.transitions()[-1] == (S.OBSERVE, E.SCREEN_MISMATCH, S.FEHLGESCHLAGEN)


def test_stop_wins_over_exhausted_budget() -> None:
    # Nach einem DecisionError ist das Schrittbudget (1) in OBSERVE erschöpft; Stopp hat Vorrang.
    h = harness([decision_error()])
    result = run_with_stop(h, stop_after_calls(h, 1), RunConfig(budget=BudgetLimits(max_steps=1)))
    check_result(h, result)
    assert result.cause == EndCause.STOPPED_BY_HUMAN
    assert result.steps == 1
    assert h.transitions()[-1] == (S.OBSERVE, E.STOPPED, S.ABGEBROCHEN)


def test_exception_in_stop_requested_crashes() -> None:
    def broken() -> bool:
        raise RuntimeError("Stopp-Flag kaputt")

    h = harness([decision(click(1, 1))])
    result = run_with_stop(h, broken)
    check_result(h, result)
    assert result.state == S.FEHLGESCHLAGEN
    assert result.cause == EndCause.CRASH
    assert h.decider.calls == 0
    assert h.environment.executed == []
    assert h.transitions()[-1] == (S.OBSERVE, E.CRASH, S.FEHLGESCHLAGEN)


def test_stop_event_carries_no_action_and_no_usage() -> None:
    h = harness([decision_error(cost="0.01")])
    run_with_stop(h, stop_after_calls(h, 1), MANY_FAULTS)
    stopped = [e for e in h.recorder.events if e.event == E.STOPPED]
    assert len(stopped) == 1
    assert stopped[0].action is None
    assert stopped[0].usage is None
    assert stopped[0].step == 1


def test_stop_after_one_step_gives_exactly_one_step_record() -> None:
    h = harness(default=decision_error())
    result = run_with_stop(h, stop_after_calls(h, 1), MANY_FAULTS)
    check_result(h, result)
    assert result.cause == EndCause.STOPPED_BY_HUMAN
    assert len(result.history) == 1


@settings(max_examples=30, deadline=None)
@given(n=st.integers(min_value=0, max_value=12))
def test_stop_after_n_steps_gives_exactly_n_step_records(n: int) -> None:
    h = harness(default=decision_error())
    result = run_with_stop(h, stop_after_calls(h, n), MANY_FAULTS)
    check_result(h, result)
    assert result.state == S.ABGEBROCHEN
    assert result.cause == EndCause.STOPPED_BY_HUMAN
    assert result.steps == n
    assert len(result.history) == n
    assert [r.step for r in result.history] == list(range(1, n + 1))
    assert sum(1 for e in h.recorder.events if e.event == E.STOPPED) == 1


def test_screen_is_checked_before_stop_also_after_a_fault() -> None:
    h = harness([decision_error()], sizes=[SCREEN, OTHER_SCREEN])
    result = run_with_stop(h, stop_after_calls(h, 1), MANY_FAULTS)
    check_result(h, result)
    assert result.cause == EndCause.SCREEN_MISMATCH


# --- Stopp in DECIDE (Abschnitt 13.1) -------------------------------------------------------------


def stop_after_execute(h: Harness) -> Callable[[], bool]:
    """Stopp, sobald die erste Aktion ausgeführt ist (normaler Ablauf ohne Fehler)."""
    return lambda: len(h.environment.executed) >= 1


def test_stop_after_executed_action_takes_effect_before_next_decide() -> None:
    h = harness(default=decision(click(1, 1)))
    result = run_with_stop(h, stop_after_execute(h))
    check_result(h, result)
    assert result.state == S.ABGEBROCHEN
    assert result.cause == EndCause.STOPPED_BY_HUMAN
    assert h.decider.calls == 1
    assert len(h.environment.executed) == 1
    assert result.steps == 1
    assert len(result.history) == 1
    assert h.transitions()[-2:] == [
        (S.VERIFY, E.VERIFIED, S.DECIDE),
        (S.DECIDE, E.STOPPED, S.ABGEBROCHEN),
    ]


def test_stop_in_decide_has_same_reason_as_in_observe() -> None:
    h = harness(default=decision(click(1, 1)))
    result = run_with_stop(h, stop_after_execute(h))
    assert "gestoppt" in result.reason.lower()


def test_stop_in_decide_carries_no_action_and_no_usage() -> None:
    h = harness(default=decision(click(1, 1), cost="0.01"))
    run_with_stop(h, stop_after_execute(h))
    stopped = [e for e in h.recorder.events if e.event == E.STOPPED]
    assert len(stopped) == 1
    assert stopped[0].from_state == S.DECIDE
    assert stopped[0].action is None
    assert stopped[0].usage is None


def test_stop_in_decide_wins_over_exhausted_step_budget() -> None:
    # Nach einem Schritt ist max_steps=1 erschöpft; der Stopp wird vor count_step geprüft.
    h = harness(default=decision(click(1, 1)))
    config = RunConfig(budget=BudgetLimits(max_steps=1))
    result = run_with_stop(h, stop_after_execute(h), config)
    check_result(h, result)
    assert result.cause == EndCause.STOPPED_BY_HUMAN
    assert h.decider.calls == 1


def test_exception_in_stop_requested_during_decide_crashes() -> None:
    h = harness(default=decision(click(1, 1)))

    def broken_after_execute() -> bool:
        if h.environment.executed:
            raise RuntimeError("Stopp-Flag kaputt")
        return False

    result = run_with_stop(h, broken_after_execute)
    check_result(h, result)
    assert result.state == S.FEHLGESCHLAGEN
    assert result.cause == EndCause.CRASH
    assert h.decider.calls == 1
    assert h.transitions()[-1] == (S.DECIDE, E.CRASH, S.FEHLGESCHLAGEN)


@settings(max_examples=20, deadline=None)
@given(n=st.integers(min_value=1, max_value=8))
def test_stop_after_n_executed_actions_gives_n_step_records(n: int) -> None:
    h = harness(default=decision(click(1, 1)), fingerprints=None)
    stop = lambda: len(h.environment.executed) >= n  # noqa: E731
    result = run_with_stop(h, stop, MANY_FAULTS)
    check_result(h, result)
    assert result.cause == EndCause.STOPPED_BY_HUMAN
    assert h.decider.calls == n
    assert len(result.history) == n
