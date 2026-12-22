"""Tests für den Ablauf von `run` (Spezifikation: docs/SPEC-LAUFKERN.md, Abschnitte 7 und 8).

Integrationstests mit Fakes: Endzustände, Endursachen, StepRecords, Aufzeichnung, Fehlerzähler,
Bestätigung, Bildschirmgröße. Freitext (`reason`, `detail`) wird nicht wörtlich geprüft.
"""

from __future__ import annotations

from collections.abc import Callable
from decimal import Decimal

import pytest
from fakes import (
    OTHER_SCREEN,
    SCREEN,
    Harness,
    RecordingPolicy,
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
from spec_tables import (
    CAUSE_TO_STATE,
    FORBIDDEN_WINDOW_EVENT,
    GOAL_REJECTED_CAUSE,
    GOAL_REJECTED_EVENT,
    STOPPED_EVENT,
    TRANSITIONS,
    TRANSITIONS_WITHOUT_CRASH,
)

from click_agent.core.budget import BudgetLimits
from click_agent.core.policy import Confirm, Deny, PolicyLimits, PolicyVerdict
from click_agent.core.protocols import ExecutionError, StepOutcome
from click_agent.core.runner import EndCause, RunConfig, RunResult
from click_agent.core.state_machine import RunEvent, RunState
from click_agent.domain.actions import ExecutableAction, Key, TypeText
from click_agent.domain.task import ConfirmRegion, Region, Task

S = RunState
E = RunEvent
OUT = StepOutcome

OUTSIDE = click(500, 5)  # außerhalb des 100x80-Bildschirms → Deny


def confirm_task() -> Task:
    """Aufgabe mit Bestätigungsregion oben links (im Test gebaut, nicht beim Import)."""
    return make_task(confirm_rules=(ConfirmRegion(region=Region(x=0, y=0, width=20, height=20)),))


def outcomes(result: RunResult) -> list[StepOutcome]:
    return [record.outcome for record in result.history]


def check_result(h: Harness, result: RunResult) -> None:
    """Gemeinsame Garantien für jeden Lauf (Abschnitte 1, 7, 8)."""
    assert result.state in CAUSE_TO_STATE.values()
    assert CAUSE_TO_STATE[result.cause] == result.state
    assert result.steps == h.decider.calls
    assert len(result.history) == result.steps
    assert [record.step for record in result.history] == list(range(1, result.steps + 1))
    assert_valid_recording(h.recorder.events, result, TRANSITIONS)


# --- Normalfälle --------------------------------------------------------------------------------


def test_finish_success_with_goal_met_ends_in_erfolg() -> None:
    h = harness([decision(finish_success())], goal_answers=[True])
    result = h.run()
    check_result(h, result)
    assert result.state == S.ERFOLG
    assert result.cause == EndCause.GOAL_MET
    assert result.steps == 1
    assert result.question is None
    assert outcomes(result) == [OUT.GOAL_MET]
    assert h.goal_check.calls == 1
    assert h.transitions() == [
        (S.INIT, E.START, S.OBSERVE),
        (S.OBSERVE, E.OBSERVED, S.DECIDE),
        (S.DECIDE, E.CLAIM_SUCCESS, S.GOAL_CHECK),
        (S.GOAL_CHECK, E.GOAL_MET, S.ERFOLG),
    ]


def test_click_then_finish_runs_full_loop() -> None:
    action = click(10, 10)
    h = harness([decision(action), decision(finish_success())])
    result = h.run()
    check_result(h, result)
    assert result.state == S.ERFOLG
    assert h.environment.executed == [action]
    assert outcomes(result) == [OUT.EXECUTED, OUT.GOAL_MET]
    assert result.history[0].action == action
    assert h.transitions() == [
        (S.INIT, E.START, S.OBSERVE),
        (S.OBSERVE, E.OBSERVED, S.DECIDE),
        (S.DECIDE, E.DECIDED, S.POLICY),
        (S.POLICY, E.ALLOW, S.EXECUTE),
        (S.EXECUTE, E.EXECUTED, S.VERIFY),
        (S.VERIFY, E.VERIFIED, S.DECIDE),
        (S.DECIDE, E.CLAIM_SUCCESS, S.GOAL_CHECK),
        (S.GOAL_CHECK, E.GOAL_MET, S.ERFOLG),
    ]
    # step = Anzahl der decide-Aufrufe bis zu diesem Ereignis
    assert [e.step for e in h.recorder.events] == [0, 0, 1, 1, 1, 1, 2, 2]


def test_observe_is_called_once_per_executed_action_plus_start() -> None:
    h = harness([decision(click(1, 1)), decision(click(2, 2)), decision(finish_success())])
    check_result(h, h.run())
    assert h.environment.observe_calls == 3


def test_observe_is_called_again_after_each_fault() -> None:
    h = harness(
        [decision(OUTSIDE), decision_error(), decision(click(1, 1)), decision(finish_success())],
        execute_results=[ExecutionError("Fenster weg")],
    )
    result = h.run(config=RunConfig(max_consecutive_faults=5))
    check_result(h, result)
    assert outcomes(result) == [OUT.DENIED, OUT.DECISION_ERROR, OUT.EXECUTION_ERROR, OUT.GOAL_MET]
    # Start + nach Deny + nach DecisionError + nach ExecutionError
    assert h.environment.observe_calls == 4


def test_decision_context_carries_task_current_observation_and_history() -> None:
    task = make_task()
    h = harness(
        [decision(click(1, 1)), decision(OUTSIDE), decision(finish_success())],
        fingerprints=["A", "B", "C"],
    )
    result = h.run(task)
    check_result(h, result)
    contexts = h.decider.contexts
    assert [ctx.task for ctx in contexts] == [task, task, task]
    # Nach VERIFY gilt dessen Beobachtung, nach dem Deny wird neu beobachtet.
    assert [ctx.observation.fingerprint for ctx in contexts] == ["A", "B", "C"]
    assert [len(ctx.history) for ctx in contexts] == [0, 1, 2]
    assert contexts[2].history == result.history[:2]
    assert [r.outcome for r in contexts[2].history] == [OUT.EXECUTED, OUT.DENIED]


def test_request_input_ends_with_exact_question() -> None:
    h = harness([decision(click(1, 1)), decision(request_input("Welches Konto?"))])
    result = h.run()
    check_result(h, result)
    assert result.state == S.BRAUCHT_INPUT
    assert result.cause == EndCause.REQUEST_INPUT
    assert result.question == "Welches Konto?"
    assert outcomes(result) == [OUT.EXECUTED, OUT.REQUEST_INPUT]
    assert h.transitions()[-1] == (S.DECIDE, E.REQUEST_INPUT, S.BRAUCHT_INPUT)


def test_finish_failure_ends_failed_without_goal_check() -> None:
    h = harness([decision(finish_failure())])
    result = h.run()
    check_result(h, result)
    assert result.state == S.FEHLGESCHLAGEN
    assert result.cause == EndCause.CLAIM_FAILURE
    assert result.question is None
    assert outcomes(result) == [OUT.CLAIM_FAILURE]
    assert h.goal_check.calls == 0


def test_unmet_goal_gives_feedback_and_continues() -> None:
    h = harness(
        [decision(finish_success()), decision(finish_success())], goal_answers=[False, True]
    )
    result = h.run()
    check_result(h, result)
    assert result.state == S.ERFOLG
    assert outcomes(result) == [OUT.GOAL_NOT_MET, OUT.GOAL_MET]
    assert (S.GOAL_CHECK, E.GOAL_NOT_MET, S.OBSERVE) in h.transitions()
    assert h.environment.observe_calls == 2


def test_model_claim_alone_never_yields_erfolg() -> None:
    h = harness(default=decision(finish_success()), goal_default=False)
    result = h.run()
    check_result(h, result)
    assert result.state != S.ERFOLG
    # Version 3.4, Punkt 21: die 2. Ablehnung endet in BRAUCHT_INPUT (vorher: 3 Fehler in Folge).
    assert result.state == S.BRAUCHT_INPUT
    assert GOAL_REJECTED_CAUSE is not None
    assert result.cause == GOAL_REJECTED_CAUSE
    assert h.goal_check.calls == 2


def test_usage_is_summed_over_decisions_and_decision_errors() -> None:
    h = harness(
        [
            decision(click(1, 1), cost="0.01", input_tokens=100),
            decision_error(cost="0.02", input_tokens=50),
            decision(finish_success(), cost="0.03", input_tokens=10),
        ]
    )
    result = h.run()
    check_result(h, result)
    assert result.state == S.ERFOLG
    assert result.usage.cost_usd == h.decider.cost_total
    assert result.usage.cost_usd == Decimal("0.06")
    assert result.usage.input_tokens == 160


# --- Policy im Runner ---------------------------------------------------------------------------


def test_denied_action_is_never_executed() -> None:
    h = harness([decision(OUTSIDE), decision(finish_success())])
    result = h.run()
    check_result(h, result)
    assert h.environment.attempted == []
    assert outcomes(result) == [OUT.DENIED, OUT.GOAL_MET]
    assert (S.POLICY, E.DENY, S.OBSERVE) in h.transitions()


def test_policy_is_called_only_for_executable_actions_with_configured_limits() -> None:
    policy = RecordingPolicy()
    limits = PolicyLimits()
    h = harness(
        [
            decision(click(1, 1)),
            decision(Key(keys=("ctrl", "s"))),
            decision(finish_success()),
        ],
        goal_answers=[False],
        default=decision(request_input()),
    )
    result = h.run(config=RunConfig(policy=limits), policy=policy)
    check_result(h, result)
    assert [call.action for call in policy.calls] == [click(1, 1), Key(keys=("ctrl", "s"))]
    assert all(call.limits == limits for call in policy.calls)


def test_custom_policy_limits_from_run_config_are_enforced() -> None:
    # Abschnitt 11.3: max_keys=1 → ein Akkord aus zwei Tasten wird abgelehnt, eine Taste nicht.
    h = harness([decision(Key(keys=("ctrl", "s"))), decision(Key(keys=("a",)))])
    result = h.run(config=RunConfig(policy=PolicyLimits(max_keys=1)))
    check_result(h, result)
    assert h.environment.attempted == [Key(keys=("a",))]
    assert outcomes(result)[:2] == [OUT.DENIED, OUT.EXECUTED]


def test_replaced_policy_is_used_for_every_action() -> None:
    def deny_all(task: Task, action: ExecutableAction, limits: PolicyLimits) -> PolicyVerdict:
        return Deny(reason="alles gesperrt")

    h = harness(default=decision(click(1, 1)))
    result = h.run(policy=deny_all)
    check_result(h, result)
    assert h.environment.attempted == []
    assert result.cause == EndCause.TOO_MANY_FAULTS


def test_exception_in_policy_counts_as_deny() -> None:
    policy = RecordingPolicy(error=RuntimeError("Policy kaputt"))
    h = harness([decision(click(1, 1)), decision(finish_success())])
    result = h.run(policy=policy)
    check_result(h, result)
    assert result.state == S.ERFOLG
    assert outcomes(result) == [OUT.DENIED, OUT.GOAL_MET]
    assert h.environment.attempted == []


def test_repeated_exception_in_policy_fails_closed() -> None:
    policy = RecordingPolicy(error=RuntimeError("Policy kaputt"))
    h = harness(default=decision(click(1, 1)))
    result = h.run(policy=policy)
    check_result(h, result)
    assert result.state == S.FEHLGESCHLAGEN
    assert result.cause == EndCause.TOO_MANY_FAULTS
    assert h.transitions()[-1] == (S.POLICY, E.TOO_MANY_FAULTS, S.FEHLGESCHLAGEN)
    assert h.environment.attempted == []


# --- Bestätigung -------------------------------------------------------------------------------


def test_confirmed_action_is_executed() -> None:
    action = click(5, 5)
    h = harness([decision(action), decision(finish_success())], confirm_answers=[True])
    result = h.run(confirm_task())
    check_result(h, result)
    assert result.state == S.ERFOLG
    assert h.environment.executed == [action]
    assert [call.action for call in h.human.calls] == [action]
    assert (S.POLICY, E.NEEDS_CONFIRM, S.CONFIRM) in h.transitions()
    assert (S.CONFIRM, E.APPROVED, S.EXECUTE) in h.transitions()


def test_human_is_not_asked_for_allowed_action() -> None:
    h = harness([decision(click(50, 50)), decision(finish_success())])
    check_result(h, h.run(confirm_task()))
    assert h.human.calls == []


def test_human_is_not_asked_for_denied_action() -> None:
    task = make_task(confirm_rules=(ConfirmRegion(region=Region(x=0, y=0, width=100, height=80)),))
    h = harness([decision(OUTSIDE), decision(finish_success())])
    check_result(h, h.run(task))
    assert h.human.calls == []


@pytest.mark.parametrize(
    "answer", [False, RuntimeError("Dialog abgestürzt")], ids=["nein", "fehler"]
)
def test_rejected_or_failed_confirmation_ends_in_braucht_input(answer: bool | Exception) -> None:
    h = harness([decision(click(5, 5))], confirm_answers=[answer])
    result = h.run(confirm_task())
    check_result(h, result)
    assert result.state == S.BRAUCHT_INPUT
    assert result.cause == EndCause.CONFIRM_REJECTED
    assert result.question is not None
    assert result.question.strip()
    assert h.environment.attempted == []
    assert outcomes(result) == [OUT.REJECTED]
    assert h.transitions()[-1] == (S.CONFIRM, E.REJECTED, S.BRAUCHT_INPUT)


def test_policy_confirm_verdict_asks_human_even_without_task_rule() -> None:
    def confirm_all(task: Task, action: ExecutableAction, limits: PolicyLimits) -> PolicyVerdict:
        return Confirm(reason="bitte bestätigen")

    h = harness([decision(TypeText(text="hallo"))], confirm_answers=[False])
    result = h.run(policy=confirm_all)
    check_result(h, result)
    assert result.cause == EndCause.CONFIRM_REJECTED
    assert len(h.human.calls) == 1


# --- Fehlerzähler ------------------------------------------------------------------------------


def test_three_decision_errors_in_a_row_fail() -> None:
    h = harness(default=decision_error())
    result = h.run()
    check_result(h, result)
    assert result.state == S.FEHLGESCHLAGEN
    assert result.cause == EndCause.TOO_MANY_FAULTS
    assert result.steps == 3
    assert outcomes(result)[:2] == [OUT.DECISION_ERROR, OUT.DECISION_ERROR]
    assert h.transitions()[-1] == (S.DECIDE, E.TOO_MANY_FAULTS, S.FEHLGESCHLAGEN)


def test_three_execution_errors_in_a_row_fail() -> None:
    h = harness(default=decision(click(1, 1)), execute_results=[ExecutionError("x")] * 3)
    result = h.run()
    check_result(h, result)
    assert result.cause == EndCause.TOO_MANY_FAULTS
    assert result.steps == 3
    assert h.environment.executed == []
    assert outcomes(result)[:2] == [OUT.EXECUTION_ERROR, OUT.EXECUTION_ERROR]
    assert h.transitions()[-1] == (S.EXECUTE, E.TOO_MANY_FAULTS, S.FEHLGESCHLAGEN)


def test_three_denies_in_a_row_fail() -> None:
    h = harness(default=decision(OUTSIDE))
    result = h.run()
    check_result(h, result)
    assert result.cause == EndCause.TOO_MANY_FAULTS
    assert outcomes(result) == [OUT.DENIED, OUT.DENIED, OUT.DENIED]


def test_three_unmet_goals_in_a_row_fail_from_goal_check() -> None:
    # Version 3.4: Grenze für Ablehnungen über dem Fehlerzähler, damit dieser zuerst greift.
    h = harness(default=decision(finish_success()), goal_default=False)
    result = h.run(config=rejection_config(5))
    check_result(h, result)
    assert result.cause == EndCause.TOO_MANY_FAULTS
    assert h.transitions()[-1] == (S.GOAL_CHECK, E.TOO_MANY_FAULTS, S.FEHLGESCHLAGEN)


def test_different_fault_kinds_add_up() -> None:
    h = harness(
        [decision_error(), decision(OUTSIDE), decision(click(1, 1))],
        execute_results=[ExecutionError("x")],
    )
    result = h.run()
    check_result(h, result)
    assert result.cause == EndCause.TOO_MANY_FAULTS
    assert result.steps == 3
    assert h.transitions()[-1] == (S.EXECUTE, E.TOO_MANY_FAULTS, S.FEHLGESCHLAGEN)


def test_unmet_goal_adds_to_other_faults() -> None:
    h = harness(
        [decision(finish_success()), decision_error(), decision(finish_success())],
        goal_answers=[False, False],
    )
    # Version 3.4: mit der Standardgrenze 2 hätte GOAL_REJECTED_REPEATEDLY Vorrang (eigener Test in
    # test_runner_goal_rejections.py); hier zählt nur der Fehlerzähler.
    result = h.run(config=rejection_config(3))
    check_result(h, result)
    assert result.cause == EndCause.TOO_MANY_FAULTS
    assert h.transitions()[-1] == (S.GOAL_CHECK, E.TOO_MANY_FAULTS, S.FEHLGESCHLAGEN)


def test_executed_action_resets_fault_counter() -> None:
    h = harness(
        [
            decision_error(),
            decision(OUTSIDE),
            decision(click(1, 1)),
            decision_error(),
            decision(OUTSIDE),
            decision(finish_success()),
        ]
    )
    result = h.run()
    check_result(h, result)
    assert result.state == S.ERFOLG
    assert result.steps == 6


def test_max_consecutive_faults_is_configurable() -> None:
    h1 = harness([decision(OUTSIDE), decision(finish_success())])
    r1 = h1.run(config=RunConfig(max_consecutive_faults=1))
    check_result(h1, r1)
    assert r1.cause == EndCause.TOO_MANY_FAULTS
    assert r1.steps == 1

    h5 = harness([decision_error()] * 4 + [decision(finish_success())])
    r5 = h5.run(config=RunConfig(max_consecutive_faults=5))
    check_result(h5, r5)
    assert r5.state == S.ERFOLG


# --- Bildschirmgröße ---------------------------------------------------------------------------


def test_screen_size_mismatch_at_start_fails_before_any_decision() -> None:
    h = harness([decision(finish_success())], sizes=[OTHER_SCREEN])
    result = h.run()
    check_result(h, result)
    assert result.state == S.FEHLGESCHLAGEN
    assert result.cause == EndCause.SCREEN_MISMATCH
    assert result.steps == 0
    assert result.history == ()
    assert h.decider.calls == 0
    assert h.transitions()[-1] == (S.OBSERVE, E.SCREEN_MISMATCH, S.FEHLGESCHLAGEN)


def test_screen_size_mismatch_after_action_fails() -> None:
    h = harness([decision(click(1, 1)), decision(finish_success())], sizes=[SCREEN, OTHER_SCREEN])
    result = h.run()
    check_result(h, result)
    assert result.cause == EndCause.SCREEN_MISMATCH
    assert result.steps == 1
    assert h.transitions()[-1] == (S.VERIFY, E.SCREEN_MISMATCH, S.FEHLGESCHLAGEN)


def test_screen_size_mismatch_after_fault_fails() -> None:
    h = harness([decision(OUTSIDE), decision(finish_success())], sizes=[SCREEN, OTHER_SCREEN])
    result = h.run()
    check_result(h, result)
    assert result.cause == EndCause.SCREEN_MISMATCH
    assert h.transitions()[-1] == (S.OBSERVE, E.SCREEN_MISMATCH, S.FEHLGESCHLAGEN)


def test_screen_mismatch_wins_over_exhausted_budget_in_verify() -> None:
    h = harness([decision(click(1, 1))], sizes=[SCREEN, OTHER_SCREEN])
    result = h.run(config=RunConfig(budget=BudgetLimits(max_steps=1)))
    check_result(h, result)
    assert result.cause == EndCause.SCREEN_MISMATCH


def test_screen_mismatch_wins_over_exhausted_budget_in_observe() -> None:
    h = harness([decision(OUTSIDE)], sizes=[SCREEN, OTHER_SCREEN])
    result = h.run(config=RunConfig(budget=BudgetLimits(max_steps=1)))
    check_result(h, result)
    assert result.cause == EndCause.SCREEN_MISMATCH


# --- Jede Tabellenzeile (außer CRASH) wird von run erreicht ------------------------------------

Scenario = Callable[[], tuple[Harness, Task, RunConfig | None]]


def _budget(max_steps: int) -> RunConfig:
    return RunConfig(budget=BudgetLimits(max_steps=max_steps))


def _simple(h: Harness) -> tuple[Harness, Task, RunConfig | None]:
    return h, make_task(), None


def _stopped(h: Harness) -> Harness:
    h.stop_requested = lambda: True
    return h


def _stopped_after_execute(h: Harness) -> Harness:
    """Stopp, sobald eine Aktion ausgeführt ist: greift in DECIDE (Spezifikation 13.1)."""
    h.stop_requested = lambda: len(h.environment.executed) >= 1
    return h


def _forbidden_task() -> Task:
    """Aufgabe mit verbotenem Fenster „Neues Konto“ (über `model_validate`, mypy ohne Feld)."""
    data = make_task().model_dump()
    data["forbidden_windows"] = ["Neues Konto"]
    return Task.model_validate(data)


SCENARIOS: dict[str, Scenario] = {
    # Verbotene Fenster: Treffer in der ersten Beobachtung bzw. nach der ersten Aktion
    "forbidden-window-start": lambda: (
        harness(windows=[("GnuCash", "Neues Konto")]),
        _forbidden_task(),
        None,
    ),
    "forbidden-window-verify": lambda: (
        harness([decision(click(1, 1))], windows=[("GnuCash",), ("Neues Konto",)]),
        _forbidden_task(),
        None,
    ),
    "click-finish": lambda: _simple(harness([decision(click(1, 1)), decision(finish_success())])),
    "request-input": lambda: _simple(harness([decision(request_input())])),
    # docs/SPEC-RUECKFRAGE.md, Abschnitt 1
    "human-answer": lambda: _simple(
        harness([decision(request_input()), decision(finish_success())], ask_answers=["Konto 42"])
    ),
    "claim-failure": lambda: _simple(harness([decision(finish_failure())])),
    "deny-then-budget": lambda: (
        harness([decision(OUTSIDE)]),
        make_task(),
        _budget(max_steps=1),
    ),
    "screen-mismatch-start": lambda: _simple(harness(sizes=[OTHER_SCREEN])),
    "screen-mismatch-verify": lambda: _simple(
        harness([decision(click(1, 1))], sizes=[SCREEN, OTHER_SCREEN])
    ),
    "cost-after-decision": lambda: (
        harness([decision(click(1, 1), cost="0.60")]),
        make_task(),
        None,
    ),
    "decision-errors": lambda: _simple(harness(default=decision_error())),
    "denies": lambda: _simple(harness(default=decision(OUTSIDE))),
    "confirm-yes": lambda: (
        harness([decision(click(5, 5)), decision(finish_success())], confirm_answers=[True]),
        confirm_task(),
        None,
    ),
    "confirm-no": lambda: (
        harness([decision(click(5, 5))], confirm_answers=[False]),
        confirm_task(),
        None,
    ),
    "execution-errors": lambda: _simple(
        harness(default=decision(click(1, 1)), execute_results=[ExecutionError("x")] * 3)
    ),
    "steps-in-verify": lambda: (
        harness([decision(click(1, 1))], fingerprints=None),
        make_task(),
        _budget(max_steps=1),
    ),
    "loop": lambda: _simple(harness(default=decision(click(1, 1)))),
    "no-progress": lambda: _simple(  # docs/SPEC-ZYKLUS.md: Bildschirm A → B → A (Rückkehr k=2)
        harness(
            [decision(click(1, 1)), decision(click(2, 2)), decision(finish_success())],
            fingerprints=["A", "B", "A"],
        )
    ),
    "goal-not-met-then-met": lambda: _simple(
        harness([decision(finish_success())] * 2, goal_answers=[False, True])
    ),
    "goal-not-met-over-budget": lambda: (
        harness([decision(finish_success(), cost="0.60")], goal_answers=[False]),
        make_task(),
        None,
    ),
    "goal-not-met-thrice": lambda: (
        harness(default=decision(finish_success()), goal_default=False),
        make_task(),
        rejection_config(5),  # Version 3.4: Fehlerzähler greift vor der Ablehnungsgrenze
    ),
    "goal-rejected-twice": lambda: _simple(  # Version 3.4, Punkt 21
        harness(default=decision(finish_success()), goal_default=False)
    ),
    "stop-at-start": lambda: _simple(_stopped(harness())),  # docs/SPEC-DEMO-UI.md, 2
    "stop-after-execute": lambda: _simple(  # docs/SPEC-DEMO-UI.md, 13.1
        _stopped_after_execute(harness(default=decision(click(1, 1))))
    ),
}

ROW_SCENARIO: dict[tuple[RunState, RunEvent], str] = {
    (S.INIT, E.START): "click-finish",
    (S.OBSERVE, E.OBSERVED): "click-finish",
    (S.OBSERVE, E.BUDGET_EXHAUSTED): "deny-then-budget",
    (S.OBSERVE, E.SCREEN_MISMATCH): "screen-mismatch-start",
    (S.DECIDE, E.DECIDED): "click-finish",
    (S.DECIDE, E.REQUEST_INPUT): "request-input",
    (S.DECIDE, E.HUMAN_ANSWERED): "human-answer",
    (S.DECIDE, E.CLAIM_SUCCESS): "click-finish",
    (S.DECIDE, E.CLAIM_FAILURE): "claim-failure",
    (S.DECIDE, E.BUDGET_EXHAUSTED): "cost-after-decision",
    (S.DECIDE, E.FAULT): "decision-errors",
    (S.DECIDE, E.TOO_MANY_FAULTS): "decision-errors",
    (S.POLICY, E.ALLOW): "click-finish",
    (S.POLICY, E.NEEDS_CONFIRM): "confirm-yes",
    (S.POLICY, E.DENY): "denies",
    (S.POLICY, E.TOO_MANY_FAULTS): "denies",
    (S.CONFIRM, E.APPROVED): "confirm-yes",
    (S.CONFIRM, E.REJECTED): "confirm-no",
    (S.EXECUTE, E.EXECUTED): "click-finish",
    (S.EXECUTE, E.FAULT): "execution-errors",
    (S.EXECUTE, E.TOO_MANY_FAULTS): "execution-errors",
    (S.VERIFY, E.VERIFIED): "click-finish",
    (S.VERIFY, E.BUDGET_EXHAUSTED): "steps-in-verify",
    (S.VERIFY, E.LOOP_DETECTED): "loop",
    (S.VERIFY, E.SCREEN_MISMATCH): "screen-mismatch-verify",
    (S.VERIFY, E.NO_PROGRESS): "no-progress",  # docs/SPEC-ZYKLUS.md, Abschnitt 5
    (S.GOAL_CHECK, E.GOAL_MET): "goal-not-met-then-met",
    (S.GOAL_CHECK, E.GOAL_NOT_MET): "goal-not-met-then-met",
    (S.GOAL_CHECK, E.BUDGET_EXHAUSTED): "goal-not-met-over-budget",
    (S.GOAL_CHECK, E.TOO_MANY_FAULTS): "goal-not-met-thrice",
    # Version 3.4, Punkt 21
    **(
        {}
        if GOAL_REJECTED_EVENT is None
        else {(S.GOAL_CHECK, GOAL_REJECTED_EVENT): "goal-rejected-twice"}
    ),
    # docs/SPEC-DEMO-UI.md, Abschnitte 2 und 13.1
    **(
        {}
        if STOPPED_EVENT is None
        else {
            (S.OBSERVE, STOPPED_EVENT): "stop-at-start",
            (S.DECIDE, STOPPED_EVENT): "stop-after-execute",
        }
    ),
    # Verbotene Fenster
    **(
        {}
        if FORBIDDEN_WINDOW_EVENT is None
        else {
            (S.OBSERVE, FORBIDDEN_WINDOW_EVENT): "forbidden-window-start",
            (S.VERIFY, FORBIDDEN_WINDOW_EVENT): "forbidden-window-verify",
        }
    ),
}


def test_every_non_crash_row_has_a_scenario() -> None:
    assert set(ROW_SCENARIO) == set(TRANSITIONS_WITHOUT_CRASH)


@pytest.mark.parametrize(
    "row", sorted(ROW_SCENARIO), ids=[f"{s.value}-{e.value}" for s, e in sorted(ROW_SCENARIO)]
)
def test_run_reaches_table_row(row: tuple[RunState, RunEvent]) -> None:
    h, task, config = SCENARIOS[ROW_SCENARIO[row]]()
    result = h.run(task, config)
    check_result(h, result)
    assert (row[0], row[1], TRANSITIONS[row]) in h.transitions()
