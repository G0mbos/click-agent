"""Budget-Tests für `click_agent.core.runner.run` (Spezifikation: docs/SPEC-LAUFKERN.md, 6).

Vor dem Schritt gilt `>=`, nach der Entscheidung `>` (Schrittgrenze dort nicht). Zeit vergeht nur
über die Fakes (Decider, Umgebung, Mensch); kein Test hängt von der Zahl der `now()`-Aufrufe ab.
"""

from __future__ import annotations

from collections.abc import Callable
from decimal import Decimal

import pytest
from fakes import (
    Harness,
    Raise,
    assert_valid_recording,
    click,
    decision,
    decision_error,
    finish_failure,
    finish_success,
    harness,
    make_task,
    request_input,
)
from pydantic import ValidationError
from spec_tables import CAUSE_TO_STATE, TRANSITIONS

from click_agent.core.budget import BudgetLimits
from click_agent.core.protocols import Decision, DecisionError, StepOutcome, Usage
from click_agent.core.runner import EndCause, RunConfig, RunResult
from click_agent.core.state_machine import RunEvent, RunState
from click_agent.domain.actions import Action
from click_agent.domain.task import ConfirmRegion, Region, Task

S = RunState
E = RunEvent
OUT = StepOutcome

OUTSIDE = click(500, 5)


def distinct_clicks(
    n: int, cost: str = "0", input_tokens: int = 0, output_tokens: int = 0
) -> list[Decision]:
    """n verschiedene Klicks (keine Schleife), außerhalb der Bestätigungsregion."""
    assert n <= 60
    return [decision(click(30 + i, 50), cost, input_tokens, output_tokens) for i in range(n)]


def budget(**limits: object) -> RunConfig:
    return RunConfig(budget=BudgetLimits.model_validate(limits))


def check_result(h: Harness, result: RunResult) -> None:
    assert CAUSE_TO_STATE[result.cause] == result.state
    assert result.steps == h.decider.calls
    assert len(result.history) == result.steps
    assert_valid_recording(h.recorder.events, result, TRANSITIONS)


# --- BudgetLimits -------------------------------------------------------------------------------


def test_budget_limits_defaults() -> None:
    limits = BudgetLimits()
    assert limits.max_steps == 30
    assert limits.max_cost_usd == Decimal("0.50")
    assert limits.max_seconds == 300.0
    assert limits.max_tokens is None


def test_budget_limits_reject_float_money() -> None:
    with pytest.raises(ValidationError):
        BudgetLimits.model_validate({"max_cost_usd": 0.5})


def test_run_config_defaults() -> None:
    config = RunConfig()
    assert config.budget == BudgetLimits()
    assert config.loop_threshold == 3
    assert config.max_consecutive_faults == 3


# --- Schritte ------------------------------------------------------------------------------------


def test_exactly_30_steps_are_possible_but_not_31() -> None:
    h = harness(distinct_clicks(31), fingerprints=None)
    result = h.run()
    check_result(h, result)
    assert result.state == S.ABGEBROCHEN
    assert result.cause == EndCause.BUDGET_STEPS
    assert result.steps == 30
    assert h.decider.calls == 30
    assert len(h.environment.attempted) == 30
    assert h.transitions()[-1] == (S.VERIFY, E.BUDGET_EXHAUSTED, S.ABGEBROCHEN)


def test_finish_success_in_step_30_is_still_checked() -> None:
    script = [*distinct_clicks(29), decision(finish_success())]
    h = harness(script, fingerprints=None)
    result = h.run()
    check_result(h, result)
    assert result.state == S.ERFOLG
    assert result.steps == 30


def test_step_limit_also_applies_after_faults() -> None:
    h = harness(default=decision(OUTSIDE))
    result = h.run(config=RunConfig(max_consecutive_faults=1000))
    check_result(h, result)
    assert result.cause == EndCause.BUDGET_STEPS
    assert result.steps == 30
    assert h.transitions()[-1] == (S.OBSERVE, E.BUDGET_EXHAUSTED, S.ABGEBROCHEN)


def test_step_limit_is_configurable() -> None:
    h = harness(distinct_clicks(10), fingerprints=None)
    result = h.run(config=budget(max_steps=3))
    check_result(h, result)
    assert result.cause == EndCause.BUDGET_STEPS
    assert result.steps == 3


# --- Kosten --------------------------------------------------------------------------------------


def test_cost_reaching_limit_stops_before_next_step() -> None:
    # 0.05 + 0.05 = 0.10: nach der Entscheidung nicht > 0.10, also ausgeführt; davor >= 0.10.
    h = harness(distinct_clicks(5, cost="0.05"), fingerprints=None)
    result = h.run(config=budget(max_cost_usd=Decimal("0.10")))
    check_result(h, result)
    assert result.state == S.ABGEBROCHEN
    assert result.cause == EndCause.BUDGET_COST
    assert result.steps == 2
    assert len(h.environment.attempted) == 2
    assert result.usage.cost_usd == Decimal("0.10")


def test_cost_exceeding_limit_discards_the_decided_action() -> None:
    h = harness(distinct_clicks(5, cost="0.06"), fingerprints=None)
    result = h.run(config=budget(max_cost_usd=Decimal("0.10")))
    check_result(h, result)
    assert result.cause == EndCause.BUDGET_COST
    assert result.steps == 2
    assert len(h.environment.attempted) == 1
    assert result.history[1].outcome == StepOutcome.BUDGET_EXHAUSTED
    assert result.usage.cost_usd == Decimal("0.12")
    assert h.transitions()[-1] == (S.DECIDE, E.BUDGET_EXHAUSTED, S.ABGEBROCHEN)


def test_cost_of_decision_errors_counts() -> None:
    h = harness(default=decision_error(cost="0.30"))
    result = h.run()
    check_result(h, result)
    # Zwei fehlerhafte Antworten: 0.60 > 0.50 → Budget hat Vorrang vor dem Fehlerzähler.
    assert result.cause == EndCause.BUDGET_COST
    assert result.steps == 2
    assert result.usage.cost_usd == Decimal("0.60")
    # Abschnitt 11.5: Budget-Vorrang auch im StepRecord.
    assert [r.outcome for r in result.history] == [OUT.DECISION_ERROR, OUT.BUDGET_EXHAUSTED]
    assert h.transitions()[-1] == (S.DECIDE, E.BUDGET_EXHAUSTED, S.ABGEBROCHEN)


def decision_error_without_usage() -> Raise:
    """`decide` wirft `DecisionError` ohne `usage` (Abschnitt 4: `usage: Usage | None = None`)."""
    return Raise(DecisionError("keine gültige Aktion"), Usage())


def test_decision_error_without_usage_books_nothing_and_run_continues() -> None:
    # Schritt 1 verbraucht 0.06 USD und 60 Tokens. Würde der DecisionError ohne usage etwas
    # verbuchen (z. B. die Nutzung des Vorschritts erneut), wäre 0.10 bzw. 100 überschritten.
    script: list[Decision | Raise] = [
        decision(click(30, 50), cost="0.06", input_tokens=40, output_tokens=20),
        decision_error_without_usage(),
        decision(finish_success()),
    ]
    h = harness(script, fingerprints=None)
    result = h.run(config=budget(max_cost_usd=Decimal("0.10"), max_tokens=100))
    check_result(h, result)
    assert result.state == S.ERFOLG
    assert result.cause == EndCause.GOAL_MET
    assert result.steps == 3
    assert [r.outcome for r in result.history] == [OUT.EXECUTED, OUT.DECISION_ERROR, OUT.GOAL_MET]
    assert result.usage == Usage(input_tokens=40, output_tokens=20, cost_usd=Decimal("0.06"))


def test_decision_errors_without_usage_end_by_fault_counter_not_budget() -> None:
    # Nur Fehler ohne usage: Verbrauch bleibt 0, auch bei winzigen Grenzen; der Fehlerzähler
    # (Abschnitt 7.3, Standard 3) beendet den Lauf, nicht das Budget.
    h = harness(default=decision_error_without_usage())
    result = h.run(config=budget(max_cost_usd=Decimal("0.01"), max_tokens=1))
    check_result(h, result)
    assert result.cause == EndCause.TOO_MANY_FAULTS
    assert result.steps == 3
    assert [r.outcome for r in result.history] == [OUT.DECISION_ERROR] * 3
    assert result.usage == Usage()


# --- Tokens --------------------------------------------------------------------------------------


def test_tokens_reaching_limit_stop_before_next_step() -> None:
    h = harness(distinct_clicks(5, input_tokens=50), fingerprints=None)
    result = h.run(config=budget(max_tokens=100))
    check_result(h, result)
    assert result.cause == EndCause.BUDGET_TOKENS
    assert result.steps == 2
    assert len(h.environment.attempted) == 2


def test_tokens_exceeding_limit_discard_the_decided_action() -> None:
    h = harness(distinct_clicks(5, input_tokens=60), fingerprints=None)
    result = h.run(config=budget(max_tokens=100))
    check_result(h, result)
    assert result.cause == EndCause.BUDGET_TOKENS
    assert result.steps == 2
    assert len(h.environment.attempted) == 1


# Abschnitt 11.2: gegen max_tokens zählt input_tokens + output_tokens.


def test_input_plus_output_tokens_reaching_limit_stop_before_next_step() -> None:
    # 2 x (30 + 20) = 100: nach der Entscheidung nicht > 100, also ausgeführt; davor >= 100.
    h = harness(distinct_clicks(5, input_tokens=30, output_tokens=20), fingerprints=None)
    result = h.run(config=budget(max_tokens=100))
    check_result(h, result)
    assert result.cause == EndCause.BUDGET_TOKENS
    assert result.steps == 2
    assert len(h.environment.attempted) == 2
    assert result.usage.input_tokens == 60
    assert result.usage.output_tokens == 40
    assert h.transitions()[-1] == (S.VERIFY, E.BUDGET_EXHAUSTED, S.ABGEBROCHEN)


def test_input_plus_output_tokens_just_below_limit_allow_next_step() -> None:
    # 2 x (30 + 19) = 98 < 100: ein dritter Schritt findet statt.
    h = harness(distinct_clicks(5, input_tokens=30, output_tokens=19), fingerprints=None)
    result = h.run(config=budget(max_tokens=100))
    check_result(h, result)
    assert result.cause == EndCause.BUDGET_TOKENS
    assert result.steps == 3
    assert len(h.environment.attempted) == 2


def test_input_plus_output_tokens_exceeding_limit_discard_the_decided_action() -> None:
    # 30 + 30 = 60, danach 120 > 100: die zweite Aktion wird verworfen.
    h = harness(distinct_clicks(5, input_tokens=30, output_tokens=30), fingerprints=None)
    result = h.run(config=budget(max_tokens=100))
    check_result(h, result)
    assert result.cause == EndCause.BUDGET_TOKENS
    assert result.steps == 2
    assert len(h.environment.attempted) == 1
    assert result.history[1].outcome == OUT.BUDGET_EXHAUSTED
    assert h.transitions()[-1] == (S.DECIDE, E.BUDGET_EXHAUSTED, S.ABGEBROCHEN)


def test_output_tokens_alone_count_against_limit() -> None:
    h = harness([decision(click(1, 1), output_tokens=101)])
    result = h.run(config=budget(max_tokens=100))
    check_result(h, result)
    assert result.cause == EndCause.BUDGET_TOKENS
    assert h.environment.attempted == []


def test_output_tokens_exactly_at_limit_after_decision_are_not_exceeded() -> None:
    h = harness([decision(click(1, 1), output_tokens=100)], fingerprints=None)
    result = h.run(config=budget(max_tokens=100))
    check_result(h, result)
    assert result.cause == EndCause.BUDGET_TOKENS
    assert len(h.environment.attempted) == 1
    assert result.steps == 1


def test_tokens_of_decision_errors_count_input_plus_output() -> None:
    h = harness(default=decision_error(input_tokens=40, output_tokens=20))
    result = h.run(config=RunConfig(budget=BudgetLimits(max_tokens=100), max_consecutive_faults=10))
    check_result(h, result)
    # 60, dann 120 > 100 nach der zweiten Entscheidung.
    assert result.cause == EndCause.BUDGET_TOKENS
    assert result.steps == 2
    assert [r.outcome for r in result.history] == [OUT.DECISION_ERROR, OUT.BUDGET_EXHAUSTED]


def test_without_token_limit_tokens_do_not_stop_the_run() -> None:
    script = [decision(click(1, 1), input_tokens=10**9), decision(finish_success())]
    h = harness(script)
    result = h.run()
    check_result(h, result)
    assert result.state == S.ERFOLG


# --- Zeit ----------------------------------------------------------------------------------------


def test_time_reaching_limit_stops_before_next_step() -> None:
    h = harness(distinct_clicks(5), fingerprints=None, seconds_per_decide=10.0)
    result = h.run(config=budget(max_seconds=20.0))
    check_result(h, result)
    assert result.cause == EndCause.BUDGET_TIME
    assert result.steps == 2
    assert len(h.environment.attempted) == 2


def test_time_exceeding_limit_discards_the_decided_action() -> None:
    h = harness(distinct_clicks(5), fingerprints=None, seconds_per_decide=10.0)
    result = h.run(config=budget(max_seconds=25.0))
    check_result(h, result)
    assert result.cause == EndCause.BUDGET_TIME
    assert result.steps == 3
    assert len(h.environment.attempted) == 2


def test_time_spent_executing_counts() -> None:
    h = harness(distinct_clicks(5), fingerprints=None, seconds_per_execute=100.0)
    result = h.run(config=budget(max_seconds=150.0))
    check_result(h, result)
    assert result.cause == EndCause.BUDGET_TIME
    assert len(h.environment.attempted) == 2


def confirm_task() -> Task:
    """Aufgabe mit Bestätigungsregion oben links (im Test gebaut, nicht beim Import)."""
    return make_task(confirm_rules=(ConfirmRegion(region=Region(x=0, y=0, width=20, height=20)),))


def test_time_waiting_for_human_does_not_count() -> None:
    h = harness(
        [decision(click(5, 5)), decision(finish_success())],
        seconds_per_decide=10.0,
        confirm_answers=[True],
        seconds_per_confirm=10_000.0,
    )
    result = h.run(confirm_task())
    check_result(h, result)
    assert result.state == S.ERFOLG
    assert len(h.human.calls) == 1


def test_waiting_for_human_is_excluded_but_later_time_still_counts() -> None:
    h = harness(
        [decision(click(5, 5)), *distinct_clicks(5)],
        fingerprints=None,
        seconds_per_decide=10.0,
        confirm_answers=[True],
        seconds_per_confirm=10_000.0,
    )
    result = h.run(confirm_task(), budget(max_seconds=25.0))
    check_result(h, result)
    assert result.cause == EndCause.BUDGET_TIME
    assert result.steps == 3


# --- Reihenfolge der Ursachen --------------------------------------------------------------------


def test_cost_wins_over_time_after_decision() -> None:
    h = harness([decision(click(1, 1), cost="0.20")], seconds_per_decide=10.0)
    result = h.run(config=budget(max_cost_usd=Decimal("0.10"), max_seconds=5.0))
    check_result(h, result)
    assert result.cause == EndCause.BUDGET_COST
    assert h.environment.attempted == []


def test_cost_wins_over_tokens_after_decision() -> None:
    h = harness([decision(click(1, 1), cost="0.20", input_tokens=500)])
    result = h.run(config=budget(max_cost_usd=Decimal("0.10"), max_tokens=10))
    check_result(h, result)
    assert result.cause == EndCause.BUDGET_COST


def test_tokens_win_over_time_after_decision() -> None:
    h = harness([decision(click(1, 1), input_tokens=500)], seconds_per_decide=10.0)
    result = h.run(config=budget(max_tokens=10, max_seconds=5.0))
    check_result(h, result)
    assert result.cause == EndCause.BUDGET_TOKENS


def test_steps_win_over_cost_before_step() -> None:
    h = harness(distinct_clicks(5, cost="0.05"), fingerprints=None)
    result = h.run(config=budget(max_steps=2, max_cost_usd=Decimal("0.10")))
    check_result(h, result)
    assert result.cause == EndCause.BUDGET_STEPS


def test_tokens_win_over_time_before_step() -> None:
    h = harness(
        distinct_clicks(5, input_tokens=50),
        fingerprints=None,
        seconds_per_decide=10.0,
    )
    result = h.run(config=budget(max_tokens=100, max_seconds=20.0))
    check_result(h, result)
    assert result.cause == EndCause.BUDGET_TOKENS


# --- Budget nach der Entscheidung gegen Finish und RequestInput ---------------------------------


def test_finish_success_over_budget_with_goal_met_is_erfolg() -> None:
    h = harness([decision(finish_success(), cost="0.60")], goal_answers=[True])
    result = h.run()
    check_result(h, result)
    assert result.state == S.ERFOLG
    assert result.cause == EndCause.GOAL_MET
    assert [r.outcome for r in result.history] == [OUT.GOAL_MET]  # Abschnitt 11.5


def test_finish_success_over_budget_with_goal_not_met_is_aborted() -> None:
    h = harness([decision(finish_success(), cost="0.60")], goal_answers=[False])
    result = h.run()
    check_result(h, result)
    assert result.state == S.ABGEBROCHEN
    assert result.cause == EndCause.BUDGET_COST
    assert h.goal_check.calls == 1
    assert h.transitions()[-1] == (S.GOAL_CHECK, E.BUDGET_EXHAUSTED, S.ABGEBROCHEN)
    assert [r.outcome for r in result.history] == [OUT.BUDGET_EXHAUSTED]  # Abschnitt 11.5


def test_finish_success_over_tokens_with_goal_not_met_is_budget_exhausted() -> None:
    script = [decision(click(1, 1)), decision(finish_success(), input_tokens=60, output_tokens=60)]
    h = harness(script, goal_answers=[False], fingerprints=None)
    result = h.run(config=budget(max_tokens=100))
    check_result(h, result)
    assert result.state == S.ABGEBROCHEN
    assert result.cause == EndCause.BUDGET_TOKENS
    assert [r.outcome for r in result.history] == [OUT.EXECUTED, OUT.BUDGET_EXHAUSTED]


def test_finish_success_over_time_with_goal_met_is_erfolg() -> None:
    h = harness([decision(finish_success())], seconds_per_decide=400.0, goal_answers=[True])
    result = h.run()
    check_result(h, result)
    assert result.state == S.ERFOLG
    assert [r.outcome for r in result.history] == [OUT.GOAL_MET]


def test_finish_failure_over_budget_is_aborted_not_failed() -> None:
    h = harness([decision(finish_failure(), cost="0.60")])
    result = h.run()
    check_result(h, result)
    assert result.state == S.ABGEBROCHEN
    assert result.cause == EndCause.BUDGET_COST
    assert [r.outcome for r in result.history] == [OUT.BUDGET_EXHAUSTED]


def test_request_input_over_budget_is_aborted() -> None:
    h = harness([decision(request_input(), cost="0.60")])
    result = h.run()
    check_result(h, result)
    assert result.state == S.ABGEBROCHEN
    assert result.cause == EndCause.BUDGET_COST
    assert result.question is None
    assert [r.outcome for r in result.history] == [OUT.BUDGET_EXHAUSTED]


# --- Abschnitt 11.13: Finish(failure) und RequestInput bei überschrittenem Budget ---------------


def test_finish_failure_over_tokens_is_budget_exhausted() -> None:
    h = harness([decision(finish_failure(), input_tokens=80, output_tokens=40)])
    result = h.run(config=budget(max_tokens=100))
    check_result(h, result)
    assert result.state == S.ABGEBROCHEN
    assert result.cause == EndCause.BUDGET_TOKENS
    assert h.transitions()[-1] == (S.DECIDE, E.BUDGET_EXHAUSTED, S.ABGEBROCHEN)
    assert [r.outcome for r in result.history] == [OUT.BUDGET_EXHAUSTED]
    assert result.history[0].action == finish_failure()


def test_finish_failure_over_time_is_budget_exhausted() -> None:
    h = harness([decision(finish_failure())], seconds_per_decide=400.0)
    result = h.run()
    check_result(h, result)
    assert result.state == S.ABGEBROCHEN
    assert result.cause == EndCause.BUDGET_TIME
    assert [r.outcome for r in result.history] == [OUT.BUDGET_EXHAUSTED]


def test_finish_failure_after_executed_step_over_cost_is_budget_exhausted() -> None:
    h = harness([decision(click(1, 1), cost="0.30"), decision(finish_failure(), cost="0.30")])
    result = h.run()
    check_result(h, result)
    assert result.cause == EndCause.BUDGET_COST
    assert [r.outcome for r in result.history] == [OUT.EXECUTED, OUT.BUDGET_EXHAUSTED]
    assert OUT.CLAIM_FAILURE not in [r.outcome for r in result.history]


def test_request_input_over_tokens_is_budget_exhausted() -> None:
    h = harness([decision(request_input(), input_tokens=101)])
    result = h.run(config=budget(max_tokens=100))
    check_result(h, result)
    assert result.state == S.ABGEBROCHEN
    assert result.cause == EndCause.BUDGET_TOKENS
    assert result.question is None
    assert h.transitions()[-1] == (S.DECIDE, E.BUDGET_EXHAUSTED, S.ABGEBROCHEN)
    assert [r.outcome for r in result.history] == [OUT.BUDGET_EXHAUSTED]
    assert result.history[0].action == request_input()


def test_request_input_over_time_is_budget_exhausted() -> None:
    h = harness([decision(request_input())], seconds_per_decide=400.0)
    result = h.run()
    check_result(h, result)
    assert result.cause == EndCause.BUDGET_TIME
    assert result.question is None
    assert [r.outcome for r in result.history] == [OUT.BUDGET_EXHAUSTED]


def test_request_input_after_executed_step_over_cost_is_budget_exhausted() -> None:
    h = harness([decision(click(1, 1), cost="0.30"), decision(request_input(), cost="0.30")])
    result = h.run()
    check_result(h, result)
    assert result.cause == EndCause.BUDGET_COST
    assert result.question is None
    assert [r.outcome for r in result.history] == [OUT.EXECUTED, OUT.BUDGET_EXHAUSTED]


@pytest.mark.parametrize(
    ("action_factory", "outcome"),
    [(finish_failure, OUT.CLAIM_FAILURE), (request_input, OUT.REQUEST_INPUT)],
    ids=["finish-failure", "request-input"],
)
def test_finish_failure_and_request_input_exactly_at_cost_limit_keep_their_outcome(
    action_factory: Callable[[], Action], outcome: StepOutcome
) -> None:
    # Gegenprobe: nach der Entscheidung gilt `>`; genau am Limit ist das Budget nicht überschritten.
    h = harness([decision(action_factory(), cost="0.50")])
    result = h.run()
    check_result(h, result)
    assert [r.outcome for r in result.history] == [outcome]


def test_waiting_for_human_adds_up_over_several_confirmations() -> None:
    # Zwei Bestätigungen zu je 10 000 s: beide Wartezeiten zählen nicht, nicht nur die letzte.
    h = harness(
        [decision(click(5, 5)), decision(click(6, 6)), decision(finish_success())],
        fingerprints=None,
        seconds_per_decide=10.0,
        confirm_answers=[True, True],
        seconds_per_confirm=10_000.0,
    )
    result = h.run(confirm_task(), budget(max_seconds=100.0))
    check_result(h, result)
    assert len(h.human.calls) == 2
    assert result.state == S.ERFOLG
    assert result.steps == 3
