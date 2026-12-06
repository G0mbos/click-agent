"""Aufzeichnung und Meldetexte von `run` (Spezifikation: docs/SPEC-LAUFKERN.md, 7 und 8).

Ergänzt die Ablauf-Tests um den **Inhalt** der Ereignisse: welche Aktion, welcher Fingerprint und
welche `Usage` ein Ereignis trägt, und was die Bausteine (Mensch, Zielprüfung) übergeben bekommen.

Meldetexte (`reason`, `question`, `detail`) sind Freitext. Geprüft wird nur ein Schlüsselwort mit
Aussage (Entscheidung des Nutzers 2026-12-06), groß/klein-genau, damit Umformulierungen keinen Test
brechen, ein leerer, fehlender oder ersetzter Text aber auffällt.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal

import pytest
from fakes import (
    FailingRecorder,
    Raise,
    ScriptItem,
    click,
    decision,
    finish_failure,
    finish_success,
    harness,
    make_task,
    request_input,
    usage,
)

from click_agent.core.budget import BudgetLimits
from click_agent.core.policy import Confirm, Deny, PolicyLimits, PolicyVerdict
from click_agent.core.policy import check as policy_check
from click_agent.core.protocols import (
    DecisionError,
    ExecutionError,
    RecordedEvent,
    StepOutcome,
    Usage,
)
from click_agent.core.runner import EndCause, RunConfig, RunnerDeps, run
from click_agent.core.state_machine import RunEvent, RunState
from click_agent.domain.actions import ActionKind, ExecutableAction, Key, TypeText
from click_agent.domain.task import ConfirmKey, ConfirmKind, ConfirmRegion, Region, Task

S = RunState
E = RunEvent
OUT = StepOutcome


def assert_mentions(text: str | None, *keywords: str) -> None:
    """Der Text nennt jedes Schlüsselwort (groß/klein-genau), der Wortlaut ist frei."""
    assert isinstance(text, str), text
    for keyword in keywords:
        assert keyword in text, (keyword, text)


def events_of(events: tuple[RecordedEvent, ...], event: RunEvent) -> list[RecordedEvent]:
    return [e for e in events if e.event == event]


def only_event(events: tuple[RecordedEvent, ...], event: RunEvent) -> RecordedEvent:
    found = events_of(events, event)
    assert len(found) == 1, (event, found)
    return found[0]


def confirm_task() -> Task:
    """Aufgabe mit Bestätigungsregion oben links (x, y < 20)."""
    return make_task(confirm_rules=(ConfirmRegion(region=Region(x=0, y=0, width=20, height=20)),))


# --- Inhalt der Ereignisse (Abschnitt 7: action, fingerprint, usage) ------------------------------


def test_start_event_has_no_action_fingerprint_or_usage() -> None:
    h = harness([decision(finish_success())])
    h.run()
    start = h.recorder.events[0]
    assert start.event == E.START
    assert start.action is None
    assert start.fingerprint is None
    assert start.usage is None


def test_observed_event_carries_fingerprint_of_the_observation() -> None:
    h = harness([decision(click(30, 50)), decision(finish_success())], fingerprints=["A", "B"])
    h.run()
    observed = events_of(h.recorder.events, E.OBSERVED)
    assert [e.fingerprint for e in observed] == ["A"]
    assert observed[0].action is None


def test_verified_event_carries_fingerprint_of_the_new_observation() -> None:
    h = harness([decision(click(30, 50)), decision(finish_success())], fingerprints=["A", "B"])
    h.run()
    assert only_event(h.recorder.events, E.VERIFIED).fingerprint == "B"


def test_events_of_a_step_carry_fingerprint_seen_by_decide() -> None:
    h = harness([decision(click(30, 50)), decision(finish_success())], fingerprints=["A", "B"])
    h.run()
    events = h.recorder.events
    assert only_event(events, E.DECIDED).fingerprint == "A"
    assert only_event(events, E.ALLOW).fingerprint == "A"
    assert only_event(events, E.CLAIM_SUCCESS).fingerprint == "B"


def test_decided_event_carries_decided_action_and_its_usage() -> None:
    action = click(30, 50)
    h = harness(
        [decision(action, "0.01", input_tokens=7, output_tokens=3), decision(finish_success())]
    )
    h.run()
    decided = only_event(h.recorder.events, E.DECIDED)
    assert decided.action == action
    assert decided.usage == usage("0.01", input_tokens=7, output_tokens=3)
    assert decided.step == 1


def test_claim_success_event_carries_finish_action_and_its_usage() -> None:
    finish = finish_success()
    h = harness([decision(finish, "0.02", input_tokens=5, output_tokens=1)])
    h.run()
    claim = only_event(h.recorder.events, E.CLAIM_SUCCESS)
    assert claim.action == finish
    assert claim.usage == usage("0.02", input_tokens=5, output_tokens=1)


def test_events_after_the_decision_carry_the_decided_action() -> None:
    action = click(30, 50)
    h = harness([decision(action), decision(finish_success())], fingerprints=None)
    h.run()
    events = h.recorder.events
    assert only_event(events, E.ALLOW).action == action
    assert only_event(events, E.EXECUTED).action == action


def test_goal_met_event_carries_the_finish_action() -> None:
    finish = finish_success()
    h = harness([decision(finish)])
    h.run()
    assert only_event(h.recorder.events, E.GOAL_MET).action == finish


def test_each_decision_usage_is_recorded_once_in_its_decision_event() -> None:
    script = [
        decision(click(30, 50), "0.01", input_tokens=1, output_tokens=2),
        decision(click(31, 50), "0.03", input_tokens=4, output_tokens=8),
        decision(finish_success(), "0.05", input_tokens=16, output_tokens=32),
    ]
    h = harness(script, fingerprints=None)
    result = h.run()
    assert result.state == S.ERFOLG
    recorded = [e.usage for e in h.recorder.events if e.usage is not None]
    assert recorded == [item.usage for item in script]


# --- Was die Bausteine übergeben bekommen ---------------------------------------------------------


def test_goal_check_receives_the_task_of_the_run() -> None:
    task = make_task()
    h = harness([decision(finish_success())])
    h.run(task)
    assert h.goal_check.tasks == [task]


def test_human_receives_decided_action_and_a_reason_naming_the_confirmation() -> None:
    action = click(5, 5)
    h = harness([decision(action), decision(finish_success())], confirm_answers=[True])
    h.run(confirm_task())
    assert len(h.human.calls) == 1
    call = h.human.calls[0]
    assert call.action == action
    assert_mentions(call.reason, "Bestätigung")


def test_needs_confirm_event_records_the_reason_of_the_policy() -> None:
    def confirming_policy(
        task: Task, action: ExecutableAction, limits: PolicyLimits
    ) -> PolicyVerdict:
        return Confirm(reason="Regel Zahlung greift")

    h = harness([decision(click(30, 50)), decision(finish_success())], confirm_answers=[True])
    h.run(policy=confirming_policy)
    assert_mentions(only_event(h.recorder.events, E.NEEDS_CONFIRM).detail, "Regel Zahlung")


def test_deny_event_records_the_reason_of_the_policy() -> None:
    def denying_policy(task: Task, action: ExecutableAction, limits: PolicyLimits) -> PolicyVerdict:
        return Deny(reason="Regel Gefahr greift")

    h = harness([decision(click(30, 50)), decision(finish_success())])
    result = h.run(policy=denying_policy)
    assert_mentions(only_event(h.recorder.events, E.DENY).detail, "Regel Gefahr")
    assert_mentions(result.history[0].detail, "Regel Gefahr")


# --- Fehlermeldungen der Bausteine werden weitergegeben -------------------------------------------


def named_decision_error(message: str, cost: str = "0") -> Raise:
    u = usage(cost)
    return Raise(DecisionError(message, usage=u), u)


def test_decision_error_message_is_kept_in_step_record_and_fault_event() -> None:
    h = harness([named_decision_error("Antwort unlesbar"), decision(finish_success())])
    result = h.run()
    assert result.history[0].outcome == OUT.DECISION_ERROR
    assert_mentions(result.history[0].detail, "Antwort unlesbar")
    assert_mentions(only_event(h.recorder.events, E.FAULT).detail, "Antwort unlesbar")


def test_decision_error_over_budget_keeps_its_message_in_the_step_record() -> None:
    h = harness([named_decision_error("Antwort unlesbar", cost="0.60")])
    result = h.run()
    assert result.cause == EndCause.BUDGET_COST
    assert result.history[0].outcome == OUT.BUDGET_EXHAUSTED
    assert_mentions(result.history[0].detail, "Antwort unlesbar")


def test_execution_error_message_is_kept_in_step_record_and_fault_event() -> None:
    h = harness(
        [decision(click(30, 50)), decision(finish_success())],
        execute_results=[ExecutionError("Fenster verschwunden")],
    )
    result = h.run()
    assert result.history[0].outcome == OUT.EXECUTION_ERROR
    assert_mentions(result.history[0].detail, "Fenster verschwunden")
    assert_mentions(only_event(h.recorder.events, E.FAULT).detail, "Fenster verschwunden")


def test_too_many_faults_reason_names_the_last_error() -> None:
    h = harness(
        default=decision(click(30, 50)),
        execute_results=[
            ExecutionError("Fehler eins"),
            ExecutionError("Fehler zwei"),
            ExecutionError("Fenster verschwunden"),
        ],
    )
    result = h.run()
    assert result.cause == EndCause.TOO_MANY_FAULTS
    assert_mentions(result.reason, "Fenster verschwunden")
    assert_mentions(only_event(h.recorder.events, E.TOO_MANY_FAULTS).detail, "Fenster verschwunden")


def test_crash_event_and_reason_name_the_unexpected_error() -> None:
    h = harness(
        [decision(click(30, 50))],
        observe_errors=[None, RuntimeError("Kamera kaputt")],
    )
    result = h.run()
    assert result.cause == EndCause.CRASH
    assert_mentions(result.reason, "Kamera kaputt")
    assert_mentions(only_event(h.recorder.events, E.CRASH).detail, "Kamera kaputt")


# --- Meldetexte der Endzustände: Schlüsselwort mit Aussage ----------------------------------------


def test_recorder_failure_reason_names_the_recording() -> None:
    recorder = FailingRecorder(fail_at=1)
    h = harness([decision(finish_success())])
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
    assert_mentions(result.reason, "Aufzeichnung")


def test_screen_mismatch_reason_names_the_screen_size() -> None:
    other = make_task().screen.model_copy(update={"width": 200})
    h = harness([decision(finish_success())], sizes=[other])
    result = h.run()
    assert result.cause == EndCause.SCREEN_MISMATCH
    assert_mentions(result.reason, "Bildschirmgröße")
    assert_mentions(only_event(h.recorder.events, E.SCREEN_MISMATCH).detail, "Bildschirmgröße")


def test_request_input_reason_names_the_human() -> None:
    h = harness([decision(request_input("Welches Konto?"))])
    result = h.run()
    assert result.cause == EndCause.REQUEST_INPUT
    assert_mentions(result.reason, "Mensch")
    assert_mentions(only_event(h.recorder.events, E.REQUEST_INPUT).detail, "Mensch")


def test_budget_exhausted_after_decision_step_record_names_the_budget() -> None:
    h = harness([decision(click(30, 50), "0.60")])
    result = h.run()
    assert result.cause == EndCause.BUDGET_COST
    assert result.history[0].outcome == OUT.BUDGET_EXHAUSTED
    assert_mentions(result.history[0].detail, "Budget")
    assert_mentions(result.reason, "Budget")


def test_rejected_confirmation_texts_name_confirmation_human_and_action() -> None:
    h = harness([decision(click(5, 5))], confirm_answers=[False])
    result = h.run(confirm_task())
    assert result.cause == EndCause.CONFIRM_REJECTED
    assert result.history[0].outcome == OUT.REJECTED
    assert_mentions(result.history[0].detail, "Bestätigung")
    assert_mentions(result.reason, "Mensch")
    assert_mentions(result.question, "Aktion", "bestätigt")
    assert_mentions(only_event(h.recorder.events, E.REJECTED).detail, "Mensch")


def test_loop_texts_name_the_repeated_action() -> None:
    h = harness(default=decision(click(30, 50)))
    result = h.run()
    assert result.cause == EndCause.LOOP
    assert_mentions(result.reason, "Aktion", "wiederholt")
    assert_mentions(result.question, "Aktion", "wiederholt")
    assert_mentions(only_event(h.recorder.events, E.LOOP_DETECTED).detail, "Aktion")


def test_goal_met_texts_name_the_goal() -> None:
    h = harness([decision(finish_success())])
    result = h.run()
    assert result.cause == EndCause.GOAL_MET
    assert_mentions(result.history[0].detail, "Ziel")
    assert_mentions(result.reason, "Ziel")
    assert_mentions(only_event(h.recorder.events, E.GOAL_MET).detail, "Ziel")


def test_goal_not_met_texts_name_the_goal() -> None:
    h = harness([decision(finish_success())], goal_answers=[False])
    result = h.run()
    assert result.history[0].outcome == OUT.GOAL_NOT_MET
    assert_mentions(result.history[0].detail, "Ziel")
    assert_mentions(only_event(h.recorder.events, E.GOAL_NOT_MET).detail, "Ziel")


def test_finish_success_over_budget_with_goal_not_met_step_record_names_the_budget() -> None:
    h = harness([decision(finish_success(), "0.60")], goal_answers=[False])
    result = h.run()  # Standard-Kostengrenze 0.50 USD
    assert result.cause == EndCause.BUDGET_COST
    assert result.history[0].outcome == OUT.BUDGET_EXHAUSTED
    assert_mentions(result.history[0].detail, "Budget")


def test_recorder_failing_while_recording_a_crash_still_ends_the_run() -> None:
    # Absturz in observe, danach fällt auch das Aufzeichnen von CRASH aus: run wirft trotzdem nicht.
    recorder = FailingRecorder(fail_at=2)  # 1 = START, 2 = CRASH
    h = harness(observe_errors=[RuntimeError("Kamera kaputt")])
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
    assert recorder.calls == 2
    assert [e.event for e in recorder.events] == [E.START]


# --- Punkt 17: Usage genau einmal, beim Übergang aus DECIDE nach dem decide-Aufruf ---------------

# Ereignisse aus DECIDE, die auf einen decide-Aufruf folgen (Punkt 17). Nur sie tragen `usage`.
USAGE_EVENTS: frozenset[RunEvent] = frozenset(
    {
        E.DECIDED,
        E.CLAIM_SUCCESS,
        E.CLAIM_FAILURE,
        E.REQUEST_INPUT,
        E.FAULT,
        E.TOO_MANY_FAULTS,
        E.BUDGET_EXHAUSTED,
    }
)


def follows_decide(e: RecordedEvent) -> bool:
    return e.from_state == S.DECIDE and e.event in USAGE_EVENTS


def decide_events(events: tuple[RecordedEvent, ...]) -> list[RecordedEvent]:
    return [e for e in events if follows_decide(e)]


def assert_no_usage_outside_decide(events: tuple[RecordedEvent, ...]) -> None:
    for e in events:
        if not follows_decide(e):
            assert e.usage is None, (e.from_state, e.event, e.usage)


def total(usages: list[Usage | None]) -> Usage:
    present = [u for u in usages if u is not None]
    return Usage(
        input_tokens=sum(u.input_tokens for u in present),
        output_tokens=sum(u.output_tokens for u in present),
        cost_usd=sum((u.cost_usd for u in present), Decimal(0)),
    )


def usage_recorded_for(item: ScriptItem) -> Usage | None:
    """Die Usage, die Punkt 17 für diesen Skript-Eintrag in der Aufzeichnung verlangt."""
    if isinstance(item, Raise):
        return item.error.usage if isinstance(item.error, DecisionError) else None
    return item.usage


def bare_decision_error(message: str = "Antwort unlesbar") -> Raise:
    """`decide` wirft `DecisionError` **ohne** `usage` (der Fake verbucht dann nichts)."""
    return Raise(DecisionError(message))


@dataclass(frozen=True)
class EndingDecision:
    """Eine einzige Entscheidung, die den Lauf direkt aus DECIDE beendet."""

    name: str
    item: Callable[[], ScriptItem]
    event: RunEvent
    config: Callable[[], RunConfig | None] = lambda: None


ENDING_DECISIONS = [
    EndingDecision(
        "finish_failure",
        lambda: decision(finish_failure(), "0.02", input_tokens=5, output_tokens=1),
        E.CLAIM_FAILURE,
    ),
    EndingDecision(
        "request_input",
        lambda: decision(request_input(), "0.02", input_tokens=5, output_tokens=1),
        E.REQUEST_INPUT,
    ),
    EndingDecision(
        "decision_error_too_many_faults",
        lambda: named_decision_error("Antwort unlesbar", cost="0.02"),
        E.TOO_MANY_FAULTS,
        lambda: RunConfig(max_consecutive_faults=1),
    ),
    EndingDecision(
        "click_over_budget",
        lambda: decision(click(30, 50), "0.60", input_tokens=5, output_tokens=1),
        E.BUDGET_EXHAUSTED,
    ),
    EndingDecision(
        "finish_failure_over_budget",
        lambda: decision(finish_failure(), "0.60", input_tokens=5, output_tokens=1),
        E.BUDGET_EXHAUSTED,
    ),
    EndingDecision(
        "request_input_over_budget",
        lambda: decision(request_input(), "0.60", input_tokens=5, output_tokens=1),
        E.BUDGET_EXHAUSTED,
    ),
    EndingDecision(
        "decision_error_over_budget",
        lambda: named_decision_error("Antwort unlesbar", cost="0.60"),
        E.BUDGET_EXHAUSTED,
    ),
]


@pytest.mark.parametrize("case", ENDING_DECISIONS, ids=lambda c: c.name)
def test_usage_of_a_run_ending_decision_is_on_the_event_leaving_decide(
    case: EndingDecision,
) -> None:
    item = case.item()
    h = harness([item])
    result = h.run(config=case.config())
    events = h.recorder.events
    last = events[-1]
    assert (last.from_state, last.event) == (S.DECIDE, case.event)
    assert last.usage == item.usage
    assert [e.usage for e in decide_events(events)] == [item.usage]
    assert_no_usage_outside_decide(events)
    assert result.usage == item.usage


def test_decision_error_usage_is_on_its_fault_event() -> None:
    error = named_decision_error("Antwort unlesbar", cost="0.03")
    h = harness([error, decision(finish_success())])
    h.run()
    fault = only_event(h.recorder.events, E.FAULT)
    assert fault.from_state == S.DECIDE
    assert fault.usage == usage("0.03")


def test_decision_error_without_usage_records_no_usage() -> None:
    # Punkt 17: keine Angabe → `usage=None`, nicht `Usage()`.
    h = harness([bare_decision_error(), decision(finish_success(), "0.01")])
    result = h.run()
    events = h.recorder.events
    fault = only_event(events, E.FAULT)
    assert fault.from_state == S.DECIDE
    assert fault.usage is None
    assert [e.usage for e in decide_events(events)] == [None, usage("0.01")]
    assert result.usage == usage("0.01")


def test_decision_error_without_usage_ending_the_run_records_no_usage() -> None:
    h = harness([bare_decision_error()])
    result = h.run(config=RunConfig(max_consecutive_faults=1))
    events = h.recorder.events
    assert only_event(events, E.TOO_MANY_FAULTS).usage is None
    assert all(e.usage is None for e in events)
    assert result.usage == Usage()


def test_execution_fault_carries_no_usage_the_decision_carries_it() -> None:
    h = harness(
        [decision(click(30, 50), "0.01"), decision(finish_success(), "0.02")],
        execute_results=[ExecutionError("Fenster verschwunden")],
    )
    result = h.run()
    events = h.recorder.events
    fault = only_event(events, E.FAULT)
    assert fault.from_state == S.EXECUTE
    assert fault.usage is None
    assert only_event(events, E.DECIDED).usage == usage("0.01")
    assert_no_usage_outside_decide(events)
    assert result.usage == usage("0.03")


def test_goal_check_events_carry_no_usage() -> None:
    h = harness(
        [decision(finish_success(), "0.01"), decision(finish_success(), "0.02")],
        goal_answers=[False, True],
    )
    result = h.run()
    events = h.recorder.events
    assert only_event(events, E.GOAL_NOT_MET).usage is None
    assert only_event(events, E.GOAL_MET).usage is None
    assert [e.usage for e in events_of(events, E.CLAIM_SUCCESS)] == [usage("0.01"), usage("0.02")]
    assert_no_usage_outside_decide(events)
    assert result.usage == usage("0.03")


def test_finish_success_over_budget_records_usage_on_claim_not_on_budget_event() -> None:
    # Budget nach der Entscheidung überschritten, Finish(success) wird trotzdem geprüft (6):
    # Die Usage steht beim CLAIM_SUCCESS, das BUDGET_EXHAUSTED aus GOAL_CHECK trägt keine.
    h = harness([decision(finish_success(), "0.60")], goal_answers=[False])
    result = h.run()
    events = h.recorder.events
    assert only_event(events, E.CLAIM_SUCCESS).usage == usage("0.60")
    budget_event = only_event(events, E.BUDGET_EXHAUSTED)
    assert budget_event.from_state == S.GOAL_CHECK
    assert budget_event.usage is None
    assert result.usage == usage("0.60")


def test_budget_exhausted_before_a_step_carries_no_usage() -> None:
    h = harness([decision(click(30, 50), "0.50"), decision(finish_success(), "0.01")])
    result = h.run()  # genau 0.50 USD: nach der Entscheidung ok, vor dem nächsten Schritt nicht
    assert result.cause == EndCause.BUDGET_COST
    events = h.recorder.events
    budget_event = only_event(events, E.BUDGET_EXHAUSTED)
    assert budget_event.from_state != S.DECIDE
    assert budget_event.usage is None
    assert [e.usage for e in decide_events(events)] == [usage("0.50")]
    assert result.usage == usage("0.50")


def test_crash_in_decide_carries_no_usage() -> None:
    h = harness([decision(click(30, 50), "0.01"), Raise(RuntimeError("Bug im Adapter"))])
    result = h.run()
    assert result.cause == EndCause.CRASH
    events = h.recorder.events
    assert only_event(events, E.CRASH).usage is None
    assert_no_usage_outside_decide(events)
    assert result.usage == usage("0.01")


def test_usage_of_a_run_with_every_kind_of_step_adds_up_to_the_result() -> None:
    script: list[ScriptItem] = [
        decision(click(30, 50), "0.01", input_tokens=1, output_tokens=1),  # ausgeführt
        decision(click(500, 5), "0.02", input_tokens=2, output_tokens=2),  # Deny
        named_decision_error("Antwort unlesbar", cost="0.03"),  # FAULT aus DECIDE
        bare_decision_error(),  # FAULT ohne usage
        decision(click(5, 5), "0.04", input_tokens=4, output_tokens=4),  # Bestätigung ja
        decision(click(31, 50), "0.05", input_tokens=5, output_tokens=5),  # ExecutionError
        decision(finish_success(), "0.06", input_tokens=6, output_tokens=6),  # Ziel nicht erreicht
        decision(request_input(), "0.07", input_tokens=7, output_tokens=7),
    ]
    h = harness(
        script,
        fingerprints=None,
        execute_results=[None, None, ExecutionError("Fenster verschwunden")],
        confirm_answers=[True],
        goal_answers=[False],
    )
    result = h.run(confirm_task(), RunConfig(max_consecutive_faults=10))
    assert result.cause == EndCause.REQUEST_INPUT
    events = h.recorder.events
    expected = [usage_recorded_for(item) for item in script]
    assert [e.usage for e in decide_events(events)] == expected
    assert_no_usage_outside_decide(events)
    assert total([e.usage for e in events]) == result.usage


# --- Punkt 18: Der Mensch bekommt den Grund der Policy unverändert --------------------------------


@dataclass(frozen=True)
class ConfirmCase:
    name: str
    task: Callable[[], Task]
    action: Callable[[], ExecutableAction]


CONFIRM_CASES = [
    ConfirmCase("region_click", confirm_task, lambda: click(5, 5)),
    ConfirmCase(
        "key_enter",
        lambda: make_task(confirm_rules=(ConfirmKey(keys=("enter",)),)),
        lambda: Key(keys=("ctrl", "enter")),
    ),
    ConfirmCase(
        "kind_type_text",
        lambda: make_task(confirm_rules=(ConfirmKind(kind=ActionKind.TYPE_TEXT),)),
        lambda: TypeText(text="hallo"),
    ),
]


@pytest.mark.parametrize("case", CONFIRM_CASES, ids=lambda c: c.name)
def test_human_receives_the_reason_of_the_policy_unchanged(case: ConfirmCase) -> None:
    task = case.task()
    action = case.action()
    expected = policy_check(task, action, PolicyLimits())
    assert isinstance(expected, Confirm)
    h = harness([decision(action), decision(finish_success())], confirm_answers=[True])
    h.run(task)
    assert [(call.action, call.reason) for call in h.human.calls] == [(action, expected.reason)]


def test_human_receives_the_reason_of_an_exchanged_policy_unchanged() -> None:
    verdict = Confirm(reason="Regel Zahlung greift: Betrag über 100 Euro")

    def confirming_policy(
        task: Task, action: ExecutableAction, limits: PolicyLimits
    ) -> PolicyVerdict:
        return verdict

    h = harness([decision(click(30, 50))], confirm_answers=[False])
    h.run(policy=confirming_policy)
    assert [call.reason for call in h.human.calls] == [verdict.reason]


# --- Punkt 19: action und fingerprint, ergänzende Fälle -------------------------------------------


def test_events_without_a_decided_action_carry_no_action() -> None:
    # decide lieferte keine Aktion (DecisionError, Absturz in decide) → `action=None`.
    h = harness([bare_decision_error(), Raise(RuntimeError("Bug im Adapter"))])
    result = h.run()
    assert result.cause == EndCause.CRASH
    events = h.recorder.events
    assert only_event(events, E.FAULT).action is None
    assert only_event(events, E.CRASH).action is None


def test_events_after_the_decision_carry_action_and_fingerprint_of_the_step() -> None:
    region_click = click(5, 5)
    outside = click(500, 5)
    finish = finish_success()
    h = harness(
        [decision(outside), decision(finish), decision(region_click)],
        fingerprints=["A", "B", "C"],
        goal_answers=[False],
        confirm_answers=[False],
    )
    result = h.run(confirm_task())
    assert result.cause == EndCause.CONFIRM_REJECTED
    events = h.recorder.events
    deny = only_event(events, E.DENY)
    assert (deny.action, deny.fingerprint) == (outside, "A")
    not_met = only_event(events, E.GOAL_NOT_MET)
    assert (not_met.action, not_met.fingerprint) == (finish, "B")
    for event in (E.NEEDS_CONFIRM, E.REJECTED):
        e = only_event(events, event)
        assert (e.action, e.fingerprint) == (region_click, "C"), event


def test_run_ending_decisions_carry_their_action() -> None:
    for action in (finish_failure(), request_input()):
        h = harness([decision(action)])
        h.run()
        last = h.recorder.events[-1]
        assert last.from_state == S.DECIDE
        assert last.action == action


# --- Punkt 19 (Nachtrag): Ereignisse aus VERIFY und OBSERVE, Fingerprint nach Absturz ------------


def from_state(
    events: tuple[RecordedEvent, ...], state: RunState, event: RunEvent
) -> RecordedEvent:
    found = [e for e in events if e.from_state == state and e.event == event]
    assert len(found) == 1, (state, event, found)
    return found[0]


def test_verified_event_carries_the_executed_action() -> None:
    action = click(30, 50)
    h = harness([decision(action), decision(finish_success())], fingerprints=["A", "B"])
    h.run()
    assert only_event(h.recorder.events, E.VERIFIED).action == action


def test_loop_detected_event_carries_the_repeated_action() -> None:
    action = click(30, 50)
    h = harness(default=decision(action))
    result = h.run()
    assert result.cause == EndCause.LOOP
    assert only_event(h.recorder.events, E.LOOP_DETECTED).action == action


def test_screen_mismatch_after_an_action_carries_the_executed_action() -> None:
    action = click(30, 50)
    other = make_task().screen.model_copy(update={"width": 200})
    h = harness([decision(action)], sizes=[make_task().screen, other])
    result = h.run()
    assert result.cause == EndCause.SCREEN_MISMATCH
    assert from_state(h.recorder.events, S.VERIFY, E.SCREEN_MISMATCH).action == action


def test_budget_exhausted_in_verify_carries_the_executed_action() -> None:
    action = click(30, 50)
    h = harness([decision(action)], fingerprints=None)
    result = h.run(config=RunConfig(budget=BudgetLimits(max_steps=1)))
    assert result.cause == EndCause.BUDGET_STEPS
    assert from_state(h.recorder.events, S.VERIFY, E.BUDGET_EXHAUSTED).action == action


def test_observed_after_a_denied_or_failed_step_carries_no_action() -> None:
    h = harness(
        [decision(click(500, 5)), decision(click(30, 50)), decision(finish_success())],
        execute_results=[ExecutionError("Fenster verschwunden")],
    )
    h.run()
    observed = events_of(h.recorder.events, E.OBSERVED)
    assert len(observed) == 3  # Anfang, nach DENY, nach FAULT aus EXECUTE
    assert [e.action for e in observed] == [None, None, None]


def test_budget_exhausted_in_observe_carries_no_action() -> None:
    h = harness([decision(click(500, 5))])  # Deny, danach ist die Schrittgrenze erreicht
    result = h.run(config=RunConfig(budget=BudgetLimits(max_steps=1)))
    assert result.cause == EndCause.BUDGET_STEPS
    assert from_state(h.recorder.events, S.OBSERVE, E.BUDGET_EXHAUSTED).action is None


def test_screen_mismatch_in_observe_after_a_step_carries_no_action() -> None:
    other = make_task().screen.model_copy(update={"width": 200})
    h = harness(
        [decision(click(30, 50))],
        sizes=[make_task().screen, other],
        execute_results=[ExecutionError("Fenster verschwunden")],
    )
    result = h.run()
    assert result.cause == EndCause.SCREEN_MISMATCH
    assert from_state(h.recorder.events, S.OBSERVE, E.SCREEN_MISMATCH).action is None


def test_crash_in_observe_after_a_step_carries_no_action() -> None:
    h = harness(
        [decision(click(500, 5))],
        observe_errors=[None, RuntimeError("Kamera kaputt")],
    )
    result = h.run()
    assert result.cause == EndCause.CRASH
    assert from_state(h.recorder.events, S.OBSERVE, E.CRASH).action is None


def test_crash_of_observe_in_verify_carries_no_fingerprint() -> None:
    # Kein Bild nach der Aktion → das folgende Ereignis (CRASH) trägt `fingerprint=None`.
    h = harness([decision(click(30, 50))], observe_errors=[None, RuntimeError("Kamera kaputt")])
    result = h.run()
    assert result.cause == EndCause.CRASH
    crash = from_state(h.recorder.events, S.VERIFY, E.CRASH)
    assert crash.fingerprint is None
