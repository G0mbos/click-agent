"""Begründung pro Schritt im Laufkern (Spezifikation: docs/SPEC-DEMO-UI.md, Abschnitte 3 und 11.2).

- `Decision.rationale` und `RecordedEvent.rationale` haben den Standard `""`.
- Der Runner setzt `rationale` nur auf dem Übergang, der DECIDE verlässt (dort, wo `usage` steht).
- Bei `DecisionError` ist es `""`, auf allen anderen Ereignissen ebenfalls.
"""

from __future__ import annotations

from decimal import Decimal

from fakes import (
    OTHER_SCREEN,
    SCREEN,
    ScriptItem,
    assert_valid_recording,
    click,
    decision_error,
    finish_failure,
    finish_success,
    harness,
    make_task,
    request_input,
)
from hypothesis import given, settings
from hypothesis import strategies as st
from spec_tables import TRANSITIONS

from click_agent.core.budget import BudgetLimits
from click_agent.core.protocols import Decision, RecordedEvent, Usage
from click_agent.core.runner import RunConfig
from click_agent.core.state_machine import RunEvent, RunState
from click_agent.domain.actions import Action

S = RunState
E = RunEvent

OUTSIDE = click(500, 5)


def explained(action: Action, rationale: str, cost: str = "0") -> Decision:
    return Decision(action=action, usage=Usage(cost_usd=Decimal(cost)), rationale=rationale)


def test_decision_rationale_defaults_to_empty() -> None:
    assert Decision(action=click(), usage=Usage()).rationale == ""


def test_decision_keeps_rationale() -> None:
    assert explained(click(), "Ich sehe den Knopf.").rationale == "Ich sehe den Knopf."


def test_recorded_event_rationale_defaults_to_empty() -> None:
    event = RecordedEvent(
        seq=0, timestamp=0.0, from_state=S.INIT, to_state=S.OBSERVE, event=E.START, step=0
    )
    assert event.rationale == ""


def test_rationale_is_only_on_the_event_leaving_decide() -> None:
    h = harness([explained(click(1, 1), "Klick auf OK."), explained(finish_success(), "Fertig.")])
    result = h.run()
    assert_valid_recording(h.recorder.events, result, TRANSITIONS)
    leaving = [e for e in h.recorder.events if e.from_state == S.DECIDE]
    assert [(e.event, e.rationale) for e in leaving] == [
        (E.DECIDED, "Klick auf OK."),
        (E.CLAIM_SUCCESS, "Fertig."),
    ]
    others = [e for e in h.recorder.events if e.from_state != S.DECIDE]
    assert others
    assert all(e.rationale == "" for e in others)


def test_rationale_on_request_input_and_claim_failure() -> None:
    h = harness([explained(request_input(), "Ich weiß das Konto nicht.")])
    h.run()
    assert [e.rationale for e in h.recorder.events if e.from_state == S.DECIDE] == [
        "Ich weiß das Konto nicht."
    ]
    h2 = harness([explained(finish_failure(), "Geht nicht.")])
    h2.run()
    assert [e.rationale for e in h2.recorder.events if e.from_state == S.DECIDE] == ["Geht nicht."]


def test_rationale_on_budget_exhausted_after_decision() -> None:
    h = harness([explained(click(1, 1), "Teurer Klick.", cost="0.60")])
    h.run()
    leaving = [e for e in h.recorder.events if e.from_state == S.DECIDE]
    assert [(e.event, e.rationale) for e in leaving] == [(E.BUDGET_EXHAUSTED, "Teurer Klick.")]


def test_decision_error_has_empty_rationale() -> None:
    h = harness([decision_error(), explained(finish_success(), "Fertig.")])
    h.run()
    leaving = [e for e in h.recorder.events if e.from_state == S.DECIDE]
    assert [(e.event, e.rationale) for e in leaving] == [
        (E.FAULT, ""),
        (E.CLAIM_SUCCESS, "Fertig."),
    ]


def test_denied_action_keeps_rationale_only_on_decided() -> None:
    h = harness([explained(OUTSIDE, "Klick ganz rechts."), explained(finish_success(), "Ende.")])
    h.run()
    deny = [e for e in h.recorder.events if e.event == E.DENY]
    assert deny
    assert all(e.rationale == "" for e in deny)
    decided = [e for e in h.recorder.events if e.event == E.DECIDED]
    assert [e.rationale for e in decided] == ["Klick ganz rechts."]


# --- Property: Begründung steht genau auf dem DECIDE-Ausgang --------------------------------------

_RATIONALES = st.text(min_size=0, max_size=20)


@st.composite
def _script_item(draw: st.DrawFn) -> ScriptItem:
    kind = draw(st.sampled_from(["click", "outside", "error", "finish", "fail", "ask"]))
    if kind == "error":
        return decision_error()
    actions: dict[str, Action] = {
        "click": click(draw(st.integers(0, 50)), draw(st.integers(0, 50))),
        "outside": OUTSIDE,
        "finish": finish_success(),
        "fail": finish_failure(),
        "ask": request_input(),
    }
    return explained(actions[kind], draw(_RATIONALES))


@settings(max_examples=60, deadline=None)
@given(
    script=st.lists(_script_item(), max_size=8),
    goal=st.lists(st.booleans(), max_size=4),
    mismatch=st.booleans(),
)
def test_rationale_property(script: list[ScriptItem], goal: list[bool], mismatch: bool) -> None:
    h = harness(
        script,
        fingerprints=None,
        goal_answers=list(goal),
        goal_default=False,
        sizes=[SCREEN, SCREEN, OTHER_SCREEN] if mismatch else [SCREEN],
    )
    result = h.run(make_task(), RunConfig(budget=BudgetLimits(max_steps=10)))
    assert_valid_recording(h.recorder.events, result, TRANSITIONS)
    calls = iter(script)
    for event in h.recorder.events:
        if event.from_state == S.DECIDE and event.event != E.CRASH:
            item = next(calls, None)
            expected = item.rationale if isinstance(item, Decision) else ""
            assert event.rationale == expected
        else:
            assert event.rationale == ""
