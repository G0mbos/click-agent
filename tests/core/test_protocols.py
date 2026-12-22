"""Tests für `click_agent.core.protocols` (Spezifikation: docs/SPEC-LAUFKERN.md, 2 und 7).

Datentypen (Validierung, Geld als Decimal, keine Bilddaten in Aufzeichnungen), Ausnahmen und die
statische Garantie, dass die Fakes die Protocols erfüllen (mypy --strict prüft die Zuweisungen).
"""

from __future__ import annotations

from decimal import Decimal

import pytest
from fakes import (
    SCREEN,
    FailingRecorder,
    FakeClock,
    FakeEnvironment,
    FakeGoalCheck,
    FakeHumanGate,
    ScriptedDecider,
    click,
    decision,
    finish_success,
    make_task,
)
from pydantic import ValidationError

from click_agent.core.protocols import (
    Clock,
    Decider,
    Decision,
    DecisionContext,
    DecisionError,
    Environment,
    ExecutionError,
    GoalCheck,
    HumanGate,
    Observation,
    RecordedEvent,
    Recorder,
    StepOutcome,
    StepRecord,
    Usage,
)
from click_agent.core.runner import EndCause
from click_agent.core.state_machine import RunEvent, RunState
from click_agent.record.memory import InMemoryRecorder


def test_step_outcome_has_exactly_the_specified_values() -> None:
    assert {o.value for o in StepOutcome} == {
        "executed",
        "denied",
        "execution_error",
        "decision_error",
        "rejected",
        "budget_exhausted",
        "request_input",
        "claim_failure",
        "goal_met",
        "goal_not_met",
        "loop_detected",
        "crash",  # Version 3, Abschnitt 11.1
        "human_answer",  # docs/SPEC-RUECKFRAGE.md, Abschnitt 1
        "no_progress",  # docs/SPEC-ZYKLUS.md, Abschnitt 5
    }
    for o in StepOutcome:
        assert o.value == o.name.lower()


def test_end_cause_has_exactly_the_specified_values() -> None:
    assert {c.value for c in EndCause} == {
        "goal_met",
        "claim_failure",
        "request_input",
        "confirm_rejected",
        "loop",
        "too_many_faults",
        "screen_mismatch",
        "crash",
        "budget_steps",
        "budget_cost",
        "budget_tokens",
        "budget_time",
        "stopped_by_human",  # docs/SPEC-DEMO-UI.md, Abschnitt 2
        "goal_rejected",  # Version 3.4, Punkt 21
        "forbidden_window",  # verbotene Fenster (Task.forbidden_windows)
    }
    for c in EndCause:
        assert c.value == c.name.lower()


# --- Usage ---------------------------------------------------------------------------------------


def test_usage_defaults_to_zero() -> None:
    u = Usage()
    assert (u.input_tokens, u.output_tokens, u.cost_usd) == (0, 0, Decimal(0))


@pytest.mark.parametrize(
    "data",
    [{"input_tokens": -1}, {"output_tokens": -1}, {"cost_usd": Decimal("-0.01")}],
)
def test_usage_rejects_negative_values(data: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        Usage.model_validate(data)


def test_usage_rejects_float_money() -> None:
    with pytest.raises(ValidationError):
        Usage.model_validate({"cost_usd": 0.1})


def test_usage_is_frozen() -> None:
    u = Usage()
    with pytest.raises(ValidationError):
        u.input_tokens = 5  # type: ignore[misc]


# --- Observation, Decision, StepRecord, RecordedEvent --------------------------------------------


def test_observation_keeps_fields() -> None:
    o = Observation(fingerprint="abc", size=SCREEN, image=b"png")
    assert (o.fingerprint, o.size, o.image) == ("abc", SCREEN, b"png")


def test_decision_context_and_step_record_keep_fields() -> None:
    obs = Observation(fingerprint="abc", size=SCREEN, image=b"")
    record = StepRecord(step=1, action=click(1, 1), outcome=StepOutcome.EXECUTED, detail="")
    ctx = DecisionContext(task=make_task(), observation=obs, history=(record,))
    assert ctx.history == (record,)
    assert ctx.observation == obs
    assert (
        StepRecord(step=2, action=None, outcome=StepOutcome.DECISION_ERROR, detail="x").action
        is None
    )


def test_decision_requires_valid_action() -> None:
    with pytest.raises(ValidationError):
        Decision.model_validate({"action": {"kind": "shell"}, "usage": {}})


def test_recorded_event_has_no_image_data() -> None:
    assert "image" not in RecordedEvent.model_fields
    for name, info in RecordedEvent.model_fields.items():
        assert info.annotation is not bytes, name


def test_recorded_event_defaults() -> None:
    event = RecordedEvent(
        seq=0,
        timestamp=1.0,
        from_state=RunState.INIT,
        to_state=RunState.OBSERVE,
        event=RunEvent.START,
        step=0,
    )
    assert event.action is None
    assert event.fingerprint is None
    assert event.usage is None
    assert event.detail == ""


# --- Ausnahmen ----------------------------------------------------------------------------------


def test_decision_error_carries_optional_usage() -> None:
    u = Usage(input_tokens=3, cost_usd=Decimal("0.01"))
    assert isinstance(DecisionError("kaputt"), Exception)
    assert DecisionError("kaputt", usage=u).usage == u
    assert DecisionError("kaputt").usage is None


def test_execution_error_is_exception_with_message() -> None:
    error = ExecutionError("Fenster weg")
    assert isinstance(error, Exception)
    assert "Fenster weg" in str(error)


# --- Fakes erfüllen die Protocols (statisch durch mypy --strict) ---------------------------------


def test_fakes_satisfy_protocols() -> None:
    clock = FakeClock(start=5.0)
    decider: Decider = ScriptedDecider([decision(finish_success())])
    environment: Environment = FakeEnvironment()
    human: HumanGate = FakeHumanGate([True])
    goal: GoalCheck = FakeGoalCheck([False])
    recorders: list[Recorder] = [InMemoryRecorder(), FailingRecorder(fail_at=99)]
    typed_clock: Clock = clock

    observation = environment.observe()
    ctx = DecisionContext(task=make_task(), observation=observation, history=())
    assert decider.decide(ctx).action == finish_success()
    assert human.confirm(click(1, 1), "Grund") is True
    assert goal.check(make_task()) is False
    assert typed_clock.now() == 5.0
    for recorder in recorders:
        recorder.append(
            RecordedEvent(
                seq=0,
                timestamp=typed_clock.now(),
                from_state=RunState.INIT,
                to_state=RunState.OBSERVE,
                event=RunEvent.START,
                step=0,
            )
        )
