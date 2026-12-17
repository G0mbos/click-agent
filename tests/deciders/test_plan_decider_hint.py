"""`PlanDecider`: Zielsatz als Hinweis (`ctx.hint`) statt als Aufgabe (Auftrag 2026-12-17).

Festgelegt:
- Mit `versuche` (Wächter) bleibt `ctx.task` unverändert (task.goal = Aufgabentext des Nutzers);
  der Zielsatz des Schritts steht in `ctx.hint` (Klick `"{verb} on {target}."`, Type
  `Type '{text}'.`, Key/Wait `The next action is already decided: …`, Ende
  `The task is complete. Finish.`). Beobachtung und Verlauf bleiben gleich.
  Das gilt auch für Klick-Schritte ohne `bereich`.
- Ohne `versuche`: unverändert, task.goal wird ersetzt, `hint` bleibt None.
"""

from __future__ import annotations

from hypothesis import given, settings
from hypothesis import strategies as st

from click_agent.core.protocols import (
    Decision,
    DecisionContext,
    Observation,
    StepOutcome,
    StepRecord,
    Usage,
)
from click_agent.deciders.plan import PlanDecider
from click_agent.domain.actions import Action, ActionKind, Click, Finish, Key, Point, TypeText
from click_agent.domain.task import ScreenSize, Task
from click_agent.planfile import GroundStep, ResolvedPlan

GOAL = "Buche den Beleg K-1 auf Konto 4910."
TARGET = "den OK-Knopf"
INSIDE = Point(x=150, y=250)
BOX = (100, 200, 300, 400)


def make_task(goal: str = GOAL) -> Task:
    return Task(
        id="t-hint",
        goal=goal,
        screen=ScreenSize(width=1280, height=800),
        allowed_kinds=frozenset(
            {ActionKind.CLICK, ActionKind.TYPE_TEXT, ActionKind.KEY, ActionKind.WAIT}
        ),
    )


def context(done: int = 0, goal: str = GOAL) -> DecisionContext:
    history = tuple(
        StepRecord(step=n + 1, action=None, outcome=StepOutcome.EXECUTED, detail="d")
        for n in range(done)
    )
    return DecisionContext(
        task=make_task(goal),
        observation=Observation(
            fingerprint="fp-1", size=ScreenSize(width=1280, height=800), image=b"\x89PNG"
        ),
        history=history,
    )


class Recorder:
    """Antwortet immer mit derselben Aktion und zeichnet jeden ctx auf."""

    def __init__(self, action: Action) -> None:
        self.action = action
        self.contexts: list[DecisionContext] = []

    def decide(self, ctx: DecisionContext) -> Decision:
        self.contexts.append(ctx)
        return Decision(action=self.action, usage=Usage(), rationale="r")


def click_plan(bereich: tuple[int, int, int, int] | None) -> ResolvedPlan:
    return ResolvedPlan(name="probe", steps=(GroundStep(target=TARGET, count=1, bereich=bereich),))


# --- Ohne Wächter: unverändert -------------------------------------------------------------------


def test_without_versuche_click_goal_is_replaced_and_hint_is_none() -> None:
    executor = Recorder(Click(point=INSIDE))

    PlanDecider(click_plan(BOX), executor).decide(context())

    assert [c.task.goal for c in executor.contexts] == [f"Click on {TARGET}."]
    assert [c.hint for c in executor.contexts] == [None]


# --- Mit Wächter: Hinweis statt Aufgabe ----------------------------------------------------------


def test_with_versuche_click_without_bereich_gets_hint_and_original_task() -> None:
    executor = Recorder(Click(point=INSIDE))
    ctx = context()

    PlanDecider(click_plan(None), executor, versuche=5).decide(ctx)

    assert executor.contexts == [ctx.model_copy(update={"hint": f"Click on {TARGET}."})]


def test_with_versuche_click_with_bereich_keeps_task_unchanged() -> None:
    executor = Recorder(Click(point=INSIDE))
    ctx = context()

    PlanDecider(click_plan(BOX), executor, versuche=5).decide(ctx)

    assert executor.contexts[0].task == ctx.task
    assert executor.contexts[0].hint == f"Click on {TARGET}."


def test_with_versuche_end_hint_and_original_task() -> None:
    executor = Recorder(Finish(claimed="success", reason="x"))
    ctx = context(done=1)

    PlanDecider(click_plan(BOX), executor, versuche=2).decide(ctx)

    assert executor.contexts == [ctx.model_copy(update={"hint": "The task is complete. Finish."})]


def test_with_versuche_decision_is_unchanged_by_hint() -> None:
    """Ergebnis wie bisher: geplante Klickart, rationale mit Präfix."""
    executor = Recorder(Click(point=INSIDE, button="right"))

    decision = PlanDecider(click_plan(BOX), executor, versuche=5).decide(context())

    assert decision.action == Click(point=INSIDE, count=1, button="left")
    assert decision.rationale == "Plan probe, Schritt 1/1: r"


@settings(max_examples=50)
@given(
    goal=st.text(min_size=1, max_size=60).filter(lambda s: s.strip() != ""),
    text=st.text(min_size=1, max_size=20).filter(lambda s: s.strip() != ""),
    kind=st.sampled_from(["type", "key", "click"]),
)
def test_with_versuche_task_goal_always_stays_user_goal(goal: str, text: str, kind: str) -> None:
    step: TypeText | Key | GroundStep
    answer: Action
    if kind == "type":
        step, answer = TypeText(text=text), TypeText(text=text)
    elif kind == "key":
        step, answer = Key(keys=("enter",)), Key(keys=("enter",))
    else:
        step, answer = GroundStep(target=text, count=1, bereich=BOX), Click(point=INSIDE)
    executor = Recorder(answer)
    ctx = context(goal=goal)

    PlanDecider(ResolvedPlan(name="probe", steps=(step,)), executor, versuche=3).decide(ctx)

    assert executor.contexts[0].task == ctx.task
    assert executor.contexts[0].hint is not None
    assert executor.contexts[0].observation == ctx.observation
    assert executor.contexts[0].history == ctx.history
