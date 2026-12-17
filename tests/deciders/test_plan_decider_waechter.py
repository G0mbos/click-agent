"""`PlanDecider` mit Treffer-Wächter: Klicks nur im Trefferbereich (Auftrag „Treffer-Wächter“).

Festgelegt:
- `PlanDecider(plan, executor, *, versuche=None)`; `versuche < 1` → `ValueError` beim Erzeugen.
- Ohne `versuche` oder bei Schritten ohne `bereich`: genau ein Aufruf des Ausführers, wie bisher.
- Klick-Satz als Aufgabe (Entscheidung 2026-12-17 nach Probeläufen, nimmt „Hinweis an der
  richtigen Stelle“ für Klicks zurück): Auch mit `versuche` ersetzt der Klick-Satz
  (`Click on …` bzw. `Double-click on …`) `task.goal`; Änderung 2026-12-17: mit `versuche`
  zusätzlich `ctx.hint` = derselbe Satz (eingehender Hinweis hat Vorrang).
- Mit `versuche=n` und `bereich`: bis zu n Aufrufe mit demselben Kontext.
  - `RequestInput` → sofort zurück (usage = Summe).
  - Änderung 2026-12-17: Falsche Aktionsart (z. B. finish, type_text) oder `DecisionError` des
    Ausführers zählt als Fehlversuch innerhalb der n Versuche (statt sofortigem Abbruch).
  - Click im Bereich (Ränder eingeschlossen) → Click(point, count des Schritts, left), rationale
    wie bisher, usage = Summe aller Versuche dieses Schritts.
  - Nach n Fehlversuchen: Waren alle „außerhalb des Bereichs“: `DecisionError("{prefix}: Klick
    außerhalb des Trefferbereichs nach {n} Versuchen")`, sonst `DecisionError("{prefix}: keine
    passende Antwort für {geplant} nach {n} Versuchen")` mit geplant = click bzw. double_click;
    usage = Summe; ohne Ziel-Text, Koordinaten oder Werte.
  - Ohne Wächter: falsche Art → sofort `erwartet wurde click, geliefert wurde …` (unverändert).
- Konstanten `WAECHTER_VERSUCHE = 10` (Änderung 2026-12-17, vorher 5), `WAECHTER_TEMPERATURE = 0.5`.
"""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal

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
from click_agent.deciders import plan as plan_module
from click_agent.deciders.plan import PlanDecider
from click_agent.domain.actions import (
    Action,
    ActionKind,
    Click,
    Finish,
    Key,
    Point,
    RequestInput,
    TypeText,
)
from click_agent.domain.task import ScreenSize, Task
from click_agent.planfile import GroundStep, ResolvedPlan

BOX = (100, 200, 300, 400)
TARGET = "ziel-a"
INSIDE = Point(x=150, y=250)
OUTSIDE = Point(x=1234, y=777)


def make_task() -> Task:
    return Task(
        id="t-waechter",
        goal="Gesamtziel",
        screen=ScreenSize(width=1280, height=800),
        allowed_kinds=frozenset(
            {ActionKind.CLICK, ActionKind.TYPE_TEXT, ActionKind.KEY, ActionKind.WAIT}
        ),
    )


def context(done: int = 0) -> DecisionContext:
    history = tuple(
        StepRecord(step=n + 1, action=None, outcome=StepOutcome.EXECUTED, detail="d")
        for n in range(done)
    )
    return DecisionContext(
        task=make_task(),
        observation=Observation(
            fingerprint="fp-1", size=ScreenSize(width=1280, height=800), image=b"\x89PNG"
        ),
        history=history,
    )


def plan(
    bereich: tuple[int, int, int, int] | None = BOX, *, count: int = 1, name: str = "probe"
) -> ResolvedPlan:
    """3 Schritte: Text, Klick-Schritt (mit/ohne Bereich), Taste."""
    assert count in (1, 2)
    ground = (
        GroundStep(target=TARGET, count=1, bereich=bereich)
        if count == 1
        else GroundStep(target=TARGET, count=2, bereich=bereich)
    )
    return ResolvedPlan(name=name, steps=(TypeText(text="t"), ground, Key(keys=("tab",))))


PREFIX = "Plan probe, Schritt 2/3"


def usage_of(attempt: int) -> Usage:
    """Je Versuch unterschiedliche Werte, damit die Summe eindeutig ist."""
    return Usage(
        input_tokens=1000 + attempt,
        output_tokens=10 * attempt + 1,
        cost_usd=Decimal("0.0010") * attempt + Decimal("0.0001"),
    )


def usage_sum(count: int) -> Usage:
    return Usage(
        input_tokens=sum(usage_of(k).input_tokens for k in range(count)),
        output_tokens=sum(usage_of(k).output_tokens for k in range(count)),
        cost_usd=sum((usage_of(k).cost_usd for k in range(count)), Decimal(0)),
    )


def click_at(point: Point, attempt: int, rationale: str | None = None) -> Decision:
    return Decision(
        action=Click(point=point),
        usage=usage_of(attempt),
        rationale=rationale if rationale is not None else f"Versuch {attempt + 1}",
    )


class SequenceExecutor:
    """Liefert der Reihe nach die gegebenen Antworten und zeichnet jeden ctx auf."""

    def __init__(self, answers: Sequence[Decision | DecisionError]) -> None:
        self.answers = list(answers)
        self.contexts: list[DecisionContext] = []

    def decide(self, ctx: DecisionContext) -> Decision:
        if len(self.contexts) >= len(self.answers):
            raise AssertionError("Ausführer öfter gefragt als erwartet")
        answer = self.answers[len(self.contexts)]
        self.contexts.append(ctx)
        if isinstance(answer, DecisionError):
            raise answer
        return answer


def clicks(points: Sequence[Point]) -> SequenceExecutor:
    return SequenceExecutor([click_at(p, k) for k, p in enumerate(points)])


# --- Konstanten und Konstruktor ------------------------------------------------------------------


def test_waechter_constants_have_specified_values() -> None:
    assert plan_module.WAECHTER_VERSUCHE == 10
    assert plan_module.WAECHTER_TEMPERATURE == 0.5


@pytest.mark.parametrize("versuche", [0, -1, -5])
def test_versuche_below_one_is_rejected(versuche: int) -> None:
    with pytest.raises(ValueError, match="versuche"):
        PlanDecider(plan(), clicks([]), versuche=versuche)


@pytest.mark.parametrize("versuche", [1, 2, 5, 10])
def test_positive_versuche_is_accepted(versuche: int) -> None:
    PlanDecider(plan(), clicks([]), versuche=versuche)


# --- Ohne Wächter wie bisher ---------------------------------------------------------------------


def test_without_versuche_point_outside_bereich_is_accepted_after_one_call() -> None:
    executor = clicks([OUTSIDE, INSIDE])

    decision = PlanDecider(plan(), executor).decide(context(1))

    assert decision.action == Click(point=OUTSIDE, count=1, button="left")
    assert decision.usage == usage_of(0)
    assert len(executor.contexts) == 1


def test_versuche_none_explicit_behaves_like_before() -> None:
    executor = clicks([OUTSIDE, INSIDE])

    decision = PlanDecider(plan(), executor, versuche=None).decide(context(1))

    assert decision.action == Click(point=OUTSIDE, count=1, button="left")
    assert len(executor.contexts) == 1


def test_step_without_bereich_is_not_guarded_even_with_versuche() -> None:
    executor = clicks([OUTSIDE, INSIDE])

    decision = PlanDecider(plan(None), executor, versuche=5).decide(context(1))

    assert decision.action == Click(point=OUTSIDE, count=1, button="left")
    assert decision.usage == usage_of(0)
    assert decision.rationale == f"{PREFIX}: Versuch 1"
    assert len(executor.contexts) == 1


@pytest.mark.parametrize("done", [0, 2, 3])
def test_direct_steps_and_finish_never_call_executor_without_versuche(done: int) -> None:
    """Geändert 2026-12-16 (Action-Texte, Variante A): mit `versuche` fragen auch direkte
    Schritte und das Ende den Ausführer; ohne `versuche` bleibt es bei keinem Aufruf."""
    executor = clicks([])

    decision = PlanDecider(plan(), executor, versuche=None).decide(context(done))

    assert executor.contexts == []
    assert decision.usage == Usage()
    if done == 3:
        assert isinstance(decision.action, Finish)


# --- Treffer -------------------------------------------------------------------------------------


def test_hit_on_first_attempt_calls_executor_once() -> None:
    executor = clicks([INSIDE, OUTSIDE])

    decision = PlanDecider(plan(), executor, versuche=5).decide(context(1))

    assert decision == Decision(
        action=Click(point=INSIDE, count=1, button="left"),
        usage=usage_of(0),
        rationale=f"{PREFIX}: Versuch 1",
    )
    assert len(executor.contexts) == 1


def test_hit_on_third_attempt_calls_executor_three_times_and_sums_usage() -> None:
    executor = clicks([OUTSIDE, Point(x=99, y=250), INSIDE, INSIDE])

    decision = PlanDecider(plan(), executor, versuche=5).decide(context(1))

    assert decision.action == Click(point=INSIDE, count=1, button="left")
    assert decision.usage == usage_sum(3)
    assert decision.rationale == f"{PREFIX}: Versuch 3"
    assert len(executor.contexts) == 3


def test_every_attempt_gets_the_same_context() -> None:
    executor = clicks([OUTSIDE, OUTSIDE, INSIDE])
    ctx = context(1)

    PlanDecider(plan(), executor, versuche=5).decide(ctx)

    sentence = f"Click on {TARGET}."
    expected_task = ctx.task.model_copy(update={"goal": sentence})
    expected = ctx.model_copy(update={"task": expected_task, "hint": sentence})
    assert executor.contexts == [expected, expected, expected]


def test_hit_on_last_allowed_attempt_is_accepted() -> None:
    executor = clicks([OUTSIDE, OUTSIDE, INSIDE])

    decision = PlanDecider(plan(), executor, versuche=3).decide(context(1))

    assert decision.action == Click(point=INSIDE, count=1, button="left")
    assert decision.usage == usage_sum(3)


def test_double_click_step_with_bereich_keeps_count_two() -> None:
    executor = clicks([OUTSIDE, INSIDE])

    decision = PlanDecider(plan(count=2), executor, versuche=5).decide(context(1))

    assert decision.action == Click(point=INSIDE, count=2, button="left")
    assert executor.contexts[0].task.goal == f"Double-click on {TARGET}."
    assert executor.contexts[0].hint == f"Double-click on {TARGET}."
    assert len(executor.contexts) == 2


def test_accepted_click_has_left_button_and_plan_count_even_if_executor_differs() -> None:
    answer = Decision(
        action=Click(point=INSIDE, button="right", count=3), usage=usage_of(0), rationale="r"
    )

    decision = PlanDecider(plan(), SequenceExecutor([answer]), versuche=5).decide(context(1))

    assert decision.action == Click(point=INSIDE, count=1, button="left")


def test_accepted_click_with_empty_rationale_has_only_prefix() -> None:
    executor = SequenceExecutor([click_at(OUTSIDE, 0), click_at(INSIDE, 1, rationale="")])

    decision = PlanDecider(plan(), executor, versuche=5).decide(context(1))

    assert decision.rationale == PREFIX


@pytest.mark.parametrize(
    "point",
    [
        pytest.param(Point(x=100, y=200), id="oben-links"),
        pytest.param(Point(x=300, y=200), id="oben-rechts"),
        pytest.param(Point(x=100, y=400), id="unten-links"),
        pytest.param(Point(x=300, y=400), id="unten-rechts"),
        pytest.param(Point(x=100, y=300), id="linker-rand"),
        pytest.param(Point(x=200, y=400), id="unterer-rand"),
    ],
)
def test_points_on_the_border_are_inside(point: Point) -> None:
    executor = clicks([point, OUTSIDE])

    decision = PlanDecider(plan(), executor, versuche=2).decide(context(1))

    assert decision.action == Click(point=point, count=1, button="left")
    assert len(executor.contexts) == 1


@pytest.mark.parametrize(
    "point",
    [
        pytest.param(Point(x=99, y=300), id="links-daneben"),
        pytest.param(Point(x=301, y=300), id="rechts-daneben"),
        pytest.param(Point(x=200, y=199), id="oben-daneben"),
        pytest.param(Point(x=200, y=401), id="unten-daneben"),
        pytest.param(Point(x=99, y=199), id="ecke-daneben"),
        pytest.param(Point(x=0, y=0), id="ursprung"),
    ],
)
def test_points_just_outside_are_rejected_and_retried(point: Point) -> None:
    executor = clicks([point, INSIDE])

    decision = PlanDecider(plan(), executor, versuche=2).decide(context(1))

    assert decision.action == Click(point=INSIDE, count=1, button="left")
    assert len(executor.contexts) == 2


def test_degenerate_single_pixel_bereich_accepts_only_that_pixel() -> None:
    executor = clicks([Point(x=11, y=10), Point(x=10, y=11), Point(x=10, y=10)])

    decision = PlanDecider(plan((10, 10, 10, 10)), executor, versuche=3).decide(context(1))

    assert decision.action == Click(point=Point(x=10, y=10), count=1, button="left")
    assert len(executor.contexts) == 3


# --- Fehlversuche --------------------------------------------------------------------------------


@pytest.mark.parametrize("versuche", [1, 2, 5])
def test_all_attempts_outside_raise_decision_error_with_summed_usage(versuche: int) -> None:
    executor = clicks([OUTSIDE] * versuche)

    with pytest.raises(DecisionError) as caught:
        PlanDecider(plan(), executor, versuche=versuche).decide(context(1))

    assert str(caught.value) == (
        f"{PREFIX}: Klick außerhalb des Trefferbereichs nach {versuche} Versuchen"
    )
    assert caught.value.usage == usage_sum(versuche)
    assert len(executor.contexts) == versuche


def test_failure_message_contains_no_target_coordinates_or_values() -> None:
    the_plan = ResolvedPlan(
        name="probe",
        steps=(
            TypeText(text="wert-geheim-42"),
            GroundStep(target="ziel-geheim-b", count=1, bereich=(111, 222, 333, 444)),
        ),
    )
    executor = clicks([Point(x=987, y=654)] * 5)

    with pytest.raises(DecisionError) as caught:
        PlanDecider(the_plan, executor, versuche=5).decide(context(1))

    message = str(caught.value)
    for forbidden in ("ziel-geheim-b", "wert-geheim-42", "987", "654", "111", "222", "333", "444"):
        assert forbidden not in message


def test_executor_is_never_called_more_than_versuche_times() -> None:
    executor = clicks([OUTSIDE] * 10)

    with pytest.raises(DecisionError):
        PlanDecider(plan(), executor, versuche=4).decide(context(1))

    assert len(executor.contexts) == 4


# --- Andere Antworten während der Versuche -------------------------------------------------------


@pytest.mark.parametrize("k", [0, 1, 3])
def test_request_input_is_returned_immediately(k: int) -> None:
    question = Decision(
        action=RequestInput(question="Welches Ziel?"), usage=usage_of(k), rationale="unklar"
    )
    answers: list[Decision | DecisionError] = [click_at(OUTSIDE, j) for j in range(k)]
    executor = SequenceExecutor([*answers, question, click_at(INSIDE, k + 1)])

    decision = PlanDecider(plan(), executor, versuche=5).decide(context(1))

    assert decision.action == RequestInput(question="Welches Ziel?")
    assert len(executor.contexts) == k + 1


@pytest.mark.parametrize("k", [0, 1, 3])
def test_request_input_after_misses_has_summed_usage_and_unchanged_rationale(k: int) -> None:
    """Entscheidung 2026-12-16: usage = Summe aller Versuche; Aktion und rationale unverändert."""
    question = Decision(
        action=RequestInput(question="Welches Ziel?"), usage=usage_of(k), rationale="unklar"
    )
    answers: list[Decision | DecisionError] = [click_at(OUTSIDE, j) for j in range(k)]
    executor = SequenceExecutor([*answers, question])

    decision = PlanDecider(plan(), executor, versuche=5).decide(context(1))

    assert decision == Decision(
        action=RequestInput(question="Welches Ziel?"), usage=usage_sum(k + 1), rationale="unklar"
    )


def _wrong() -> list[Action]:
    return [
        TypeText(text="x"),
        Key(keys=("enter",)),
        Finish(claimed="success", reason="fertig"),
    ]


def _wrong_answers() -> list[Action]:
    return [*_wrong(), Finish(claimed="failure", reason="geht nicht")]


@pytest.mark.parametrize("wrong", _wrong_answers(), ids=["text", "taste", "ende", "ende_failure"])
@pytest.mark.parametrize("k", [0, 2])
def test_wrong_kind_counts_as_miss_and_next_inside_click_is_accepted(wrong: Action, k: int) -> None:
    """Änderung 2026-12-17: falsche Art ist ein Fehlversuch, kein sofortiger Abbruch."""
    answers: list[Decision | DecisionError] = [click_at(OUTSIDE, j) for j in range(k)]
    bad = Decision(action=wrong, usage=usage_of(k), rationale="r")
    executor = SequenceExecutor([*answers, bad, click_at(INSIDE, k + 1)])

    decision = PlanDecider(plan(), executor, versuche=5).decide(context(1))

    assert decision.action == Click(point=INSIDE, count=1, button="left")
    assert decision.usage == usage_sum(k + 2)
    assert decision.rationale == f"{PREFIX}: Versuch {k + 2}"
    assert len(executor.contexts) == k + 2


@pytest.mark.parametrize("k", [0, 1, 3])
def test_executor_decision_error_counts_as_miss_and_next_inside_click_is_accepted(
    k: int,
) -> None:
    answers: list[Decision | DecisionError] = [click_at(OUTSIDE, j) for j in range(k)]
    error = DecisionError("Antwort nicht lesbar", usage=usage_of(k))
    executor = SequenceExecutor([*answers, error, click_at(INSIDE, k + 1)])

    decision = PlanDecider(plan(), executor, versuche=5).decide(context(1))

    assert decision.action == Click(point=INSIDE, count=1, button="left")
    assert decision.usage == usage_sum(k + 2)
    assert len(executor.contexts) == k + 2


def test_executor_decision_error_without_usage_counts_as_zero() -> None:
    """Annahme: Ein Fehler ohne usage zählt als `Usage()`; die Fehlversuche gehen nicht verloren."""
    error = DecisionError("Antwort nicht lesbar")
    executor = SequenceExecutor([click_at(OUTSIDE, 0), error, click_at(INSIDE, 1)])

    decision = PlanDecider(plan(), executor, versuche=5).decide(context(1))

    assert decision.usage == usage_sum(2)
    assert len(executor.contexts) == 3


@pytest.mark.parametrize("versuche", [1, 2, 5])
def test_only_wrong_kinds_raise_no_matching_answer_with_summed_usage(versuche: int) -> None:
    bad = [
        Decision(action=Finish(claimed="success", reason="f"), usage=usage_of(j), rationale="r")
        for j in range(versuche)
    ]
    executor = SequenceExecutor(bad)

    with pytest.raises(DecisionError) as caught:
        PlanDecider(plan(), executor, versuche=versuche).decide(context(1))

    assert (
        str(caught.value) == f"{PREFIX}: keine passende Antwort für click nach {versuche} Versuchen"
    )
    assert caught.value.usage == usage_sum(versuche)
    assert len(executor.contexts) == versuche


def test_only_decision_errors_raise_no_matching_answer_with_summed_usage() -> None:
    errors: list[Decision | DecisionError] = [
        DecisionError("nicht lesbar", usage=usage_of(j)) for j in range(3)
    ]
    executor = SequenceExecutor(errors)

    with pytest.raises(DecisionError) as caught:
        PlanDecider(plan(), executor, versuche=3).decide(context(1))

    assert str(caught.value) == f"{PREFIX}: keine passende Antwort für click nach 3 Versuchen"
    assert caught.value.usage == usage_sum(3)


def test_mixed_outside_and_wrong_kind_raise_no_matching_answer() -> None:
    executor = SequenceExecutor(
        [
            click_at(OUTSIDE, 0),
            Decision(action=TypeText(text="x"), usage=usage_of(1), rationale="r"),
            click_at(OUTSIDE, 2),
        ]
    )

    with pytest.raises(DecisionError) as caught:
        PlanDecider(plan(), executor, versuche=3).decide(context(1))

    assert str(caught.value) == f"{PREFIX}: keine passende Antwort für click nach 3 Versuchen"
    assert caught.value.usage == usage_sum(3)


def test_double_click_step_names_double_click_in_no_matching_answer() -> None:
    """Annahme: geplant = `double_click` bei Schritten mit count 2."""
    executor = SequenceExecutor(
        [DecisionError("nicht lesbar", usage=usage_of(0)), click_at(OUTSIDE, 1)]
    )

    with pytest.raises(DecisionError) as caught:
        PlanDecider(plan(count=2), executor, versuche=2).decide(context(1))

    assert str(caught.value) == (
        f"{PREFIX}: keine passende Antwort für double_click nach 2 Versuchen"
    )


def test_no_matching_answer_message_contains_no_executor_error_text() -> None:
    executor = SequenceExecutor([DecisionError("fehler-geheim-3", usage=usage_of(0))])

    with pytest.raises(DecisionError) as caught:
        PlanDecider(plan(), executor, versuche=1).decide(context(1))

    assert "fehler-geheim-3" not in str(caught.value)


def test_request_input_after_wrong_kind_and_error_is_returned_with_summed_usage() -> None:
    question = Decision(action=RequestInput(question="Welches?"), usage=usage_of(2), rationale="q")
    executor = SequenceExecutor(
        [
            Decision(action=Key(keys=("enter",)), usage=usage_of(0), rationale="r"),
            DecisionError("nicht lesbar", usage=usage_of(1)),
            question,
        ]
    )

    decision = PlanDecider(plan(), executor, versuche=5).decide(context(1))

    assert decision == Decision(
        action=RequestInput(question="Welches?"), usage=usage_sum(3), rationale="q"
    )


# --- Ohne Wächter: falsche Art bricht sofort ab (unverändert) ------------------------------------


@pytest.mark.parametrize("wrong", _wrong_answers(), ids=["text", "taste", "ende", "ende_failure"])
def test_without_versuche_wrong_kind_raises_immediately(wrong: Action) -> None:
    bad = Decision(action=wrong, usage=usage_of(0), rationale="r")
    executor = SequenceExecutor([bad, click_at(INSIDE, 1)])

    with pytest.raises(DecisionError) as caught:
        PlanDecider(plan(), executor).decide(context(1))

    assert str(caught.value) == (
        f"{PREFIX}: erwartet wurde click, geliefert wurde {wrong.kind.value}"
    )
    assert len(executor.contexts) == 1


def test_without_versuche_executor_error_is_passed_through() -> None:
    executor = SequenceExecutor([DecisionError("Antwort nicht lesbar"), click_at(INSIDE, 1)])

    with pytest.raises(DecisionError) as caught:
        PlanDecider(plan(), executor).decide(context(1))

    assert str(caught.value) == "Antwort nicht lesbar"
    assert len(executor.contexts) == 1


# --- Kein eigener Zustand ------------------------------------------------------------------------


def test_each_decide_call_has_its_own_attempt_budget() -> None:
    """Fehlversuche eines Aufrufs zählen nicht in den nächsten Aufruf hinein."""
    executor = clicks([OUTSIDE, OUTSIDE, OUTSIDE, INSIDE])
    decider = PlanDecider(plan(), executor, versuche=2)

    with pytest.raises(DecisionError):
        decider.decide(context(1))
    decision = decider.decide(context(1))

    assert decision.action == Click(point=INSIDE, count=1, button="left")
    assert decision.usage == Usage(
        input_tokens=usage_of(2).input_tokens + usage_of(3).input_tokens,
        output_tokens=usage_of(2).output_tokens + usage_of(3).output_tokens,
        cost_usd=usage_of(2).cost_usd + usage_of(3).cost_usd,
    )
    assert len(executor.contexts) == 4


# --- Property-based ------------------------------------------------------------------------------


@st.composite
def boxes(draw: st.DrawFn) -> tuple[int, int, int, int]:
    a, c = draw(st.integers(0, 1279)), draw(st.integers(0, 1279))
    b, d = draw(st.integers(0, 799)), draw(st.integers(0, 799))
    return (min(a, c), min(b, d), max(a, c), max(b, d))


points_strategy = st.builds(Point, x=st.integers(0, 1279), y=st.integers(0, 799))


def inside(point: Point, box: tuple[int, int, int, int]) -> bool:
    x1, y1, x2, y2 = box
    return x1 <= point.x <= x2 and y1 <= point.y <= y2


@settings(max_examples=300)
@given(
    box=boxes(),
    versuche=st.integers(min_value=1, max_value=6),
    points=st.lists(points_strategy, min_size=6, max_size=6),
)
def test_calls_equal_first_hit_or_versuche_and_accepted_point_is_inside(
    box: tuple[int, int, int, int], versuche: int, points: list[Point]
) -> None:
    executor = clicks(points)
    decider = PlanDecider(plan(box), executor, versuche=versuche)
    first_hit = next((k for k, p in enumerate(points[:versuche]) if inside(p, box)), None)

    if first_hit is None:
        with pytest.raises(DecisionError) as caught:
            decider.decide(context(1))
        assert len(executor.contexts) == versuche
        assert caught.value.usage == usage_sum(versuche)
        return

    decision = decider.decide(context(1))
    assert isinstance(decision.action, Click)
    assert inside(decision.action.point, box)
    assert decision.action.point == points[first_hit]
    assert len(executor.contexts) == first_hit + 1
    assert decision.usage == usage_sum(first_hit + 1)


@settings(max_examples=150)
@given(
    box=boxes(),
    versuche=st.integers(min_value=1, max_value=6),
    points=st.lists(points_strategy, min_size=6, max_size=6),
)
def test_accepted_point_is_never_outside_bereich(
    box: tuple[int, int, int, int], versuche: int, points: list[Point]
) -> None:
    decider = PlanDecider(plan(box), clicks(points), versuche=versuche)
    try:
        decision = decider.decide(context(1))
    except DecisionError:
        return
    assert isinstance(decision.action, Click)
    assert inside(decision.action.point, box)


MIXED_MISSES: list[Decision | DecisionError] = [
    click_at(OUTSIDE, 0),
    Decision(action=TypeText(text="x"), usage=usage_of(0), rationale="r"),
    Decision(action=Finish(claimed="failure", reason="n"), usage=usage_of(0), rationale="r"),
    DecisionError("nicht lesbar", usage=usage_of(0)),
]


@settings(max_examples=200)
@given(
    versuche=st.integers(min_value=1, max_value=6),
    picks=st.lists(st.integers(min_value=0, max_value=4), min_size=6, max_size=6),
)
def test_mixed_answers_follow_first_inside_click_or_end_with_fitting_message(
    versuche: int, picks: list[int]
) -> None:
    """0 bis 3: Fehlversuche (außerhalb, Text, Ende failure, Fehler); 4: Klick im Bereich."""
    answers: list[Decision | DecisionError] = [
        click_at(INSIDE, 0) if p == 4 else MIXED_MISSES[p] for p in picks
    ]
    executor = SequenceExecutor(answers)
    used = picks[:versuche]
    first_hit = next((k for k, p in enumerate(used) if p == 4), None)

    if first_hit is not None:
        decision = PlanDecider(plan(), executor, versuche=versuche).decide(context(1))
        assert decision.action == Click(point=INSIDE, count=1, button="left")
        assert len(executor.contexts) == first_hit + 1
        return

    with pytest.raises(DecisionError) as caught:
        PlanDecider(plan(), executor, versuche=versuche).decide(context(1))
    assert len(executor.contexts) == versuche
    if all(p == 0 for p in used):
        expected = f"{PREFIX}: Klick außerhalb des Trefferbereichs nach {versuche} Versuchen"
    else:
        expected = f"{PREFIX}: keine passende Antwort für click nach {versuche} Versuchen"
    assert str(caught.value) == expected
