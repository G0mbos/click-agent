"""`PlanDecider`: Zielsatz als Hinweis (`ctx.hint`) statt als Aufgabe (Auftrag 2026-12-17).

Festgelegt:
- Mit `versuche` (Wächter), direkte Schritte und Ende: `ctx.task` bleibt unverändert
  (task.goal = Aufgabentext des Nutzers); der Zielsatz steht in `ctx.hint` (Type
  `Type '{text}'.`, Key `The next action is already decided: …`, Ende
  `The task is complete. Finish.`). Beobachtung und Verlauf bleiben gleich.
  Wait-Schritte fragen den Ausführer nicht (Notlösung 2026-12-17, siehe
  `test_plan_decider_action_texte.py`).
- Mit `versuche`, Klick-Schritte (mit und ohne `bereich`): Entscheidung 2026-12-17 nach
  Probeläufen (mit Aufgabentext als Instruction und Hinweis klickt GUI-Owl falsch): wie ohne
  Wächter ersetzt `"{verb} on {target}."` das task.goal. Änderung 2026-12-17 (Diagnose: die
  Instruction steht nur im ältesten Abschnitt des Bildfensters): zusätzlich `ctx.hint` = genau
  derselbe Satz; ein eingehender Hinweis hat Vorrang und wird unverändert durchgereicht.
- Ohne `versuche`: unverändert, task.goal wird ersetzt, `hint` bleibt None.
"""

from __future__ import annotations

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from click_agent.core.protocols import (
    Decision,
    DecisionContext,
    DecisionError,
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


def _with_click_goal(ctx: DecisionContext, sentence: str) -> DecisionContext:
    return ctx.model_copy(update={"task": ctx.task.model_copy(update={"goal": sentence})})


@pytest.mark.parametrize("bereich", [None, BOX])
def test_with_versuche_click_gets_click_sentence_as_goal_and_as_hint(
    bereich: tuple[int, int, int, int] | None,
) -> None:
    executor = Recorder(Click(point=INSIDE))
    ctx = context()
    sentence = f"Click on {TARGET}."

    PlanDecider(click_plan(bereich), executor, versuche=5).decide(ctx)

    expected = _with_click_goal(ctx, sentence).model_copy(update={"hint": sentence})
    assert executor.contexts == [expected]


def test_with_versuche_double_click_gets_double_click_sentence_as_goal_and_hint() -> None:
    executor = Recorder(Click(point=INSIDE))
    ctx = context()
    sentence = f"Double-click on {TARGET}."
    plan = ResolvedPlan(name="probe", steps=(GroundStep(target=TARGET, count=2, bereich=BOX),))

    PlanDecider(plan, executor, versuche=3).decide(ctx)

    assert executor.contexts == [
        _with_click_goal(ctx, sentence).model_copy(update={"hint": sentence})
    ]


@pytest.mark.parametrize("bereich", [None, BOX])
def test_with_versuche_click_passes_incoming_hint_through_unchanged(
    bereich: tuple[int, int, int, int] | None,
) -> None:
    executor = Recorder(Click(point=INSIDE))
    ctx = context().model_copy(update={"hint": "vorheriger Hinweis"})

    PlanDecider(click_plan(bereich), executor, versuche=5).decide(ctx)

    assert executor.contexts == [_with_click_goal(ctx, f"Click on {TARGET}.")]
    assert executor.contexts[0].hint == "vorheriger Hinweis"


def test_with_versuche_click_retries_all_get_click_sentence_as_goal_and_hint() -> None:
    executor = Recorder(Click(point=Point(x=900, y=700)))  # immer außerhalb des Bereichs
    ctx = context()
    sentence = f"Click on {TARGET}."

    with pytest.raises(DecisionError):
        PlanDecider(click_plan(BOX), executor, versuche=3).decide(ctx)

    expected = _with_click_goal(ctx, sentence).model_copy(update={"hint": sentence})
    assert executor.contexts == [expected] * 3


def test_with_versuche_click_hint_has_placeholders_replaced_like_goal() -> None:
    """Der Hinweis ist exakt der Satz im task.goal (Ziel aus dem aufgelösten Plan)."""
    executor = Recorder(Click(point=INSIDE))
    target = "die Zeile mit Konto 4910 und Betrag 12,50"

    PlanDecider(
        ResolvedPlan(name="probe", steps=(GroundStep(target=target, count=1, bereich=BOX),)),
        executor,
        versuche=2,
    ).decide(context())

    assert executor.contexts[0].task.goal == f"Click on {target}."
    assert executor.contexts[0].hint == executor.contexts[0].task.goal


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
def test_with_versuche_goal_and_hint_depend_on_step_kind(goal: str, text: str, kind: str) -> None:
    """Type/Key: Aufgabe bleibt, Satz als Hinweis. Klick: Klick-Satz als Aufgabe und Hinweis."""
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

    if kind == "click":
        expected_task = ctx.task.model_copy(update={"goal": f"Click on {text}."})
        assert executor.contexts[0].task == expected_task
        assert executor.contexts[0].hint == f"Click on {text}."
    else:
        assert executor.contexts[0].task == ctx.task
        assert executor.contexts[0].hint is not None
    assert executor.contexts[0].observation == ctx.observation
    assert executor.contexts[0].history == ctx.history
