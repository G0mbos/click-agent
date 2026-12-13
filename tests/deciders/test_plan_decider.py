"""`PlanDecider`: Plan schrittweise ausführen (docs/SPEC-PLANER.md 1.1, Abschnitte 2 bis 5, 10).

Festgelegt im Auftrag zu Baustein 17:
- Schrittindex `i` = Anzahl der Verlaufseinträge mit `executed` oder `no_progress`, höchstens
  `len(steps)`; kein eigener Zustand.
- `i == len(steps)`: `Finish(claimed="success")` mit `usage=Usage()`, reason nennt den Plannamen.
- Direkter Schritt: genau diese Aktion, `usage=Usage()`, `rationale="Plan <name>, Schritt i+1/n"`.
- `GroundStep`: Der Ausführer bekommt `ctx` mit `task.goal` = „Click on <target>.“ bzw.
  „Double-click on <target>.“, sonst unverändert. `Click` → `count` aus dem Plan, `button="left"`,
  Punkt und usage vom Ausführer, rationale beginnt mit dem Präfix, danach die des Ausführers.
  `RequestInput` → unverändert. Jede andere Art → `DecisionError` mit der usage des Ausführers.
  `DecisionError` des Ausführers → unverändert weiter.
"""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from click_agent.core.protocols import (
    Decider,
    Decision,
    DecisionContext,
    DecisionError,
    Observation,
    StepOutcome,
    StepRecord,
    Usage,
)
from click_agent.deciders.plan import PlanDecider
from click_agent.domain.actions import (
    Action,
    ActionKind,
    Click,
    ClickRef,
    Drag,
    Finish,
    Key,
    Point,
    RequestInput,
    Scroll,
    TypeText,
    Wait,
)
from click_agent.domain.task import ScreenSize, Task
from click_agent.planfile import GroundStep, ResolvedPlan

GOAL = "Buche 8,50 EUR Porto, Beleg K-0815 (Gesamtziel, darf den Ausführer nicht erreichen)"
ADVANCING = frozenset({StepOutcome.EXECUTED, StepOutcome.NO_PROGRESS})
NOT_ADVANCING = [outcome for outcome in StepOutcome if outcome not in ADVANCING]


def make_task(goal: str = GOAL) -> Task:
    return Task(
        id="t-plan",
        goal=goal,
        screen=ScreenSize(width=1280, height=800),
        allowed_kinds=frozenset(
            {ActionKind.CLICK, ActionKind.TYPE_TEXT, ActionKind.KEY, ActionKind.WAIT}
        ),
    )


def record(number: int, outcome: StepOutcome, action: Action | None = None) -> StepRecord:
    return StepRecord(step=number, action=action, outcome=outcome, detail="d")


def executed(count: int) -> tuple[StepRecord, ...]:
    return tuple(record(n + 1, StepOutcome.EXECUTED) for n in range(count))


def context(history: Sequence[StepRecord] = ()) -> DecisionContext:
    return DecisionContext(
        task=make_task(),
        observation=Observation(
            fingerprint="fp-1", size=ScreenSize(width=1280, height=800), image=b"\x89PNG"
        ),
        history=tuple(history),
    )


def plan() -> ResolvedPlan:
    """5 Schritte: direkt, Klick, direkt, Doppelklick, direkt."""
    return ResolvedPlan(
        name="barbuchung",
        steps=(
            TypeText(text="8,50"),
            GroundStep(target="das Konto 4910 im Kontenbaum", count=1),
            Key(keys=("tab",)),
            GroundStep(target="die Zeile K-0815", count=2),
            Wait(seconds=0.5),
        ),
    )


def executor_usage() -> Usage:
    return Usage(input_tokens=1200, output_tokens=80, cost_usd=Decimal("0.0042"))


class ScriptedExecutor:
    """Ausführer-Fake: liefert immer dieselbe Antwort (oder wirft) und zeichnet jeden ctx auf."""

    def __init__(self, answer: Decision | DecisionError) -> None:
        self.answer = answer
        self.contexts: list[DecisionContext] = []

    def decide(self, ctx: DecisionContext) -> Decision:
        self.contexts.append(ctx)
        if isinstance(self.answer, DecisionError):
            raise self.answer
        return self.answer


def click_answer(
    x: int = 311, y: int = 422, *, count: int = 1, rationale: str = "Ich sehe das Konto."
) -> Decision:
    return Decision(
        action=Click(point=Point(x=x, y=y), count=count),
        usage=executor_usage(),
        rationale=rationale,
    )


def must_not_be_called() -> ScriptedExecutor:
    return ScriptedExecutor(DecisionError("Ausführer darf nicht aufgerufen werden"))


def test_plan_decider_satisfies_decider_protocol() -> None:
    decider: Decider = PlanDecider(plan(), must_not_be_called())
    assert isinstance(decider, PlanDecider)


# --- Direkte Schritte ---------------------------------------------------------------------------


def test_first_direct_step_is_returned_without_executor() -> None:
    executor = must_not_be_called()

    decision = PlanDecider(plan(), executor).decide(context())

    assert decision == Decision(
        action=TypeText(text="8,50"), usage=Usage(), rationale="Plan barbuchung, Schritt 1/5"
    )
    assert executor.contexts == []


@pytest.mark.parametrize(
    ("done", "expected"),
    [
        pytest.param(2, Key(keys=("tab",)), id="key"),
        pytest.param(4, Wait(seconds=0.5), id="wait"),
    ],
)
def test_later_direct_steps_are_returned_with_step_number(done: int, expected: Action) -> None:
    executor = must_not_be_called()

    decision = PlanDecider(plan(), executor).decide(context(executed(done)))

    assert decision == Decision(
        action=expected, usage=Usage(), rationale=f"Plan barbuchung, Schritt {done + 1}/5"
    )
    assert executor.contexts == []


# --- Klick-Schritte -----------------------------------------------------------------------------


def test_click_step_gives_executor_only_the_step_text() -> None:
    executor = ScriptedExecutor(click_answer())
    ctx = context(executed(1))

    PlanDecider(plan(), executor).decide(ctx)

    expected_task = ctx.task.model_copy(update={"goal": "Click on das Konto 4910 im Kontenbaum."})
    assert executor.contexts == [ctx.model_copy(update={"task": expected_task})]


def test_double_click_step_gives_executor_double_click_text() -> None:
    executor = ScriptedExecutor(click_answer())
    ctx = context(executed(3))

    PlanDecider(plan(), executor).decide(ctx)

    assert len(executor.contexts) == 1
    received = executor.contexts[0]
    assert received.task.goal == "Double-click on die Zeile K-0815."
    assert received.history == ctx.history
    assert received.observation == ctx.observation
    assert received.task.model_copy(update={"goal": GOAL}) == ctx.task


def test_overall_goal_never_reaches_executor() -> None:
    executor = ScriptedExecutor(click_answer())

    PlanDecider(plan(), executor).decide(context(executed(1)))

    assert len(executor.contexts) == 1
    assert all(GOAL not in c.model_dump_json() for c in executor.contexts)


def test_click_step_returns_executor_point_with_plan_count() -> None:
    executor = ScriptedExecutor(click_answer(311, 422))

    decision = PlanDecider(plan(), executor).decide(context(executed(1)))

    assert decision.action == Click(point=Point(x=311, y=422), count=1, button="left")
    assert decision.usage == executor_usage()


def test_double_click_step_returns_count_two() -> None:
    executor = ScriptedExecutor(click_answer(50, 60, count=1))

    decision = PlanDecider(plan(), executor).decide(context(executed(3)))

    assert decision.action == Click(point=Point(x=50, y=60), count=2, button="left")
    assert decision.usage == executor_usage()


def test_click_count_and_button_come_from_plan_not_executor() -> None:
    answer = Decision(
        action=Click(point=Point(x=7, y=8), button="right", count=3),
        usage=executor_usage(),
        rationale="r",
    )

    decision = PlanDecider(plan(), ScriptedExecutor(answer)).decide(context(executed(1)))

    assert isinstance(decision.action, Click)
    assert decision.action.point == Point(x=7, y=8)
    assert decision.action.count == 1
    assert decision.action.button == "left"


def test_click_step_rationale_has_prefix_then_executor_rationale() -> None:
    executor = ScriptedExecutor(click_answer(rationale="Konto 4910 steht links oben."))

    decision = PlanDecider(plan(), executor).decide(context(executed(1)))

    prefix = "Plan barbuchung, Schritt 2/5"
    assert decision.rationale.startswith(prefix)
    assert "Konto 4910 steht links oben." in decision.rationale[len(prefix) :]


def test_request_input_from_executor_is_passed_through() -> None:
    answer = Decision(
        action=RequestInput(question="Welches Konto ist gemeint?"),
        usage=executor_usage(),
        rationale="unklar",
    )

    decision = PlanDecider(plan(), ScriptedExecutor(answer)).decide(context(executed(1)))

    assert decision.action == RequestInput(question="Welches Konto ist gemeint?")
    assert decision.usage == executor_usage()


def _wrong_kinds() -> list[Action]:
    return [
        Finish(claimed="success", reason="fertig"),
        Finish(claimed="failure", reason="geht nicht"),
        TypeText(text="4910"),
        Key(keys=("enter",)),
        Wait(seconds=1),
        Scroll(point=Point(x=1, y=1), dx=0, dy=3),
        Drag(start=Point(x=1, y=1), end=Point(x=2, y=2)),
        ClickRef(ref="ref_1", role="button", name="OK", nth=0),
    ]


@pytest.mark.parametrize("wrong", _wrong_kinds(), ids=lambda a: f"{a.kind}")
def test_wrong_action_kind_becomes_decision_error_with_executor_usage(wrong: Action) -> None:
    answer = Decision(action=wrong, usage=executor_usage(), rationale="r")

    with pytest.raises(DecisionError) as caught:
        PlanDecider(plan(), ScriptedExecutor(answer)).decide(context(executed(1)))

    assert caught.value.usage == executor_usage()
    message = str(caught.value).lower()
    assert "click" in message
    assert wrong.kind.value in message or type(wrong).__name__.lower() in message


def test_wrong_action_kind_on_double_click_step_is_also_rejected() -> None:
    answer = Decision(action=Finish(claimed="success", reason="x"), usage=executor_usage())
    with pytest.raises(DecisionError):
        PlanDecider(plan(), ScriptedExecutor(answer)).decide(context(executed(3)))


def test_executor_decision_error_is_passed_on_unchanged() -> None:
    error = DecisionError("Antwort nicht lesbar", usage=executor_usage())

    with pytest.raises(DecisionError) as caught:
        PlanDecider(plan(), ScriptedExecutor(error)).decide(context(executed(1)))

    assert caught.value is error


# --- Planende ------------------------------------------------------------------------------------


def test_after_last_step_plan_decider_finishes_itself() -> None:
    executor = must_not_be_called()

    decision = PlanDecider(plan(), executor).decide(context(executed(5)))

    assert isinstance(decision.action, Finish)
    assert decision.action.claimed == "success"
    assert "barbuchung" in decision.action.reason
    assert decision.usage == Usage()
    assert executor.contexts == []


def test_more_history_than_steps_still_finishes() -> None:
    decision = PlanDecider(plan(), must_not_be_called()).decide(context(executed(9)))
    assert isinstance(decision.action, Finish)
    assert decision.action.claimed == "success"


# --- Schrittzählung -----------------------------------------------------------------------------


def test_no_progress_advances_the_plan() -> None:
    history = (record(1, StepOutcome.EXECUTED), record(2, StepOutcome.NO_PROGRESS))

    decision = PlanDecider(plan(), must_not_be_called()).decide(context(history))

    assert decision.action == Key(keys=("tab",))
    assert decision.rationale == "Plan barbuchung, Schritt 3/5"


@pytest.mark.parametrize("outcome", NOT_ADVANCING, ids=lambda o: o.value)
def test_other_outcomes_repeat_the_current_step(outcome: StepOutcome) -> None:
    history = (record(1, StepOutcome.EXECUTED), record(2, outcome), record(3, outcome))
    executor = ScriptedExecutor(click_answer())

    decision = PlanDecider(plan(), executor).decide(context(history))

    assert decision.rationale.startswith("Plan barbuchung, Schritt 2/5")
    assert [c.task.goal for c in executor.contexts] == ["Click on das Konto 4910 im Kontenbaum."]


@pytest.mark.parametrize(
    "outcome",
    [StepOutcome.DENIED, StepOutcome.DECISION_ERROR, StepOutcome.GOAL_NOT_MET],
    ids=lambda o: o.value,
)
def test_denied_decision_error_and_goal_not_met_do_not_advance(outcome: StepOutcome) -> None:
    """Ausdrücklich bestätigt: nur EXECUTED und NO_PROGRESS rücken vor, diese wiederholen."""
    history = (record(1, StepOutcome.EXECUTED), record(2, StepOutcome.EXECUTED), record(3, outcome))

    decision = PlanDecider(plan(), must_not_be_called()).decide(context(history))

    assert decision.action == Key(keys=("tab",))
    assert decision.rationale == "Plan barbuchung, Schritt 3/5"


def test_mixed_outcomes_advance_only_on_executed_and_no_progress() -> None:
    history = (
        record(1, StepOutcome.EXECUTED),
        record(2, StepOutcome.DENIED),
        record(3, StepOutcome.NO_PROGRESS),
        record(4, StepOutcome.DECISION_ERROR),
        record(5, StepOutcome.GOAL_NOT_MET),
    )

    decision = PlanDecider(plan(), must_not_be_called()).decide(context(history))

    assert decision.rationale == "Plan barbuchung, Schritt 3/5"
    assert decision.action == Key(keys=("tab",))


def test_goal_not_met_after_finish_finishes_again() -> None:
    history = (*executed(5), record(6, StepOutcome.GOAL_NOT_MET))

    decision = PlanDecider(plan(), must_not_be_called()).decide(context(history))

    assert isinstance(decision.action, Finish)


def test_same_context_gives_same_decision_twice() -> None:
    """Kein eigener Zustand: zweimal derselbe ctx, zweimal dieselbe Entscheidung."""
    decider = PlanDecider(plan(), ScriptedExecutor(click_answer()))
    for done in range(6):
        ctx = context(executed(done))
        assert decider.decide(ctx) == decider.decide(ctx)


def test_decisions_do_not_depend_on_call_history() -> None:
    """Ein frischer Decider entscheidet für denselben ctx genauso wie ein schon benutzter."""
    used = PlanDecider(plan(), ScriptedExecutor(click_answer()))
    for done in range(5):
        used.decide(context(executed(done)))
    fresh = PlanDecider(plan(), ScriptedExecutor(click_answer()))
    ctx = context(executed(2))
    assert used.decide(ctx) == fresh.decide(ctx)


# --- Property: Schrittindex ---------------------------------------------------------------------


@settings(max_examples=150)
@given(
    length=st.integers(min_value=1, max_value=6),
    ground=st.lists(st.booleans(), min_size=6, max_size=6),
    outcomes=st.lists(st.sampled_from(list(StepOutcome)), max_size=16),
)
def test_step_index_counts_executed_and_no_progress_capped(
    length: int, ground: list[bool], outcomes: list[StepOutcome]
) -> None:
    steps = tuple(
        GroundStep(target=f"Ziel {k}", count=1) if ground[k] else TypeText(text=f"Text {k}")
        for k in range(length)
    )
    the_plan = ResolvedPlan(name="p", steps=steps)
    history = tuple(record(n + 1, outcome) for n, outcome in enumerate(outcomes))
    executor = ScriptedExecutor(click_answer(rationale="r"))

    decision = PlanDecider(the_plan, executor).decide(context(history))

    index = min(sum(1 for o in outcomes if o in ADVANCING), length)
    if index == length:
        assert isinstance(decision.action, Finish)
        assert decision.action.claimed == "success"
        assert executor.contexts == []
        return
    assert decision.rationale.startswith(f"Plan p, Schritt {index + 1}/{length}")
    step = steps[index]
    if isinstance(step, GroundStep):
        assert [c.task.goal for c in executor.contexts] == [f"Click on Ziel {index}."]
    else:
        assert decision.action == step
        assert executor.contexts == []


# --- Nachtests (Mutation Testing): genaue Texte, SPEC-PLANER 1.3 -------------------------------


def test_finish_after_last_step_has_exact_rationale_and_reason() -> None:
    decision = PlanDecider(plan(), must_not_be_called()).decide(context(executed(5)))

    assert decision.rationale == "Plan barbuchung, Ende"
    assert isinstance(decision.action, Finish)
    assert decision.action.reason == "Plan barbuchung vollständig ausgeführt"


def test_click_step_rationale_is_exactly_prefix_colon_executor_rationale() -> None:
    executor = ScriptedExecutor(click_answer(rationale="Konto 4910 steht links oben."))

    decision = PlanDecider(plan(), executor).decide(context(executed(1)))

    assert decision.rationale == "Plan barbuchung, Schritt 2/5: Konto 4910 steht links oben."


def test_click_step_with_empty_executor_rationale_has_only_the_prefix() -> None:
    executor = ScriptedExecutor(click_answer(rationale=""))

    decision = PlanDecider(plan(), executor).decide(context(executed(3)))

    assert decision.rationale == "Plan barbuchung, Schritt 4/5"


def test_click_step_returns_left_button_for_ordinary_executor_click() -> None:
    """Absicht festhalten: Plan-Klicks sind immer Linksklicks."""
    decision = PlanDecider(plan(), ScriptedExecutor(click_answer())).decide(context(executed(1)))

    assert isinstance(decision.action, Click)
    assert decision.action.button == "left"


def test_wrong_action_kind_message_names_step_and_both_kinds_exactly() -> None:
    answer = Decision(action=TypeText(text="4910"), usage=executor_usage(), rationale="r")

    with pytest.raises(DecisionError) as caught:
        PlanDecider(plan(), ScriptedExecutor(answer)).decide(context(executed(1)))

    assert str(caught.value) == (
        "Plan barbuchung, Schritt 2/5: erwartet wurde click, geliefert wurde type_text"
    )
