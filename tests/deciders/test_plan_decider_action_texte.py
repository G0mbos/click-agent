"""`PlanDecider` mit Wächter: Action-Texte für direkte Schritte und das Planende (Variante A).

Festgelegt im Auftrag „Action-Texte für direkte Schritte“ (2026-12-16):
- Ohne `versuche`: unverändert (direkte Schritte und Ende ohne Modell).
- Mit `versuche=n`: Bei `TypeText`, `Key` und `Wait` wird der Ausführer bis zu n-mal gefragt, mit
  demselben Kontext; Änderung 2026-12-17 (Hinweis an der richtigen Stelle): `task.goal` bleibt der
  Aufgabentext, der Satz steht stattdessen in `ctx.hint`. Der Satz lautet `Type '{text}'.` bzw.
  (Änderung 2026-12-17, Hinweis mit vorgegebener Aktion nach GUI-Owls
  „hint-guided rejection sampling“)
  `The next action is already decided: action=key with keys {k}. Perform exactly this action and
  describe it in the Action line.` mit k = `'+'.join` der normalisierten, sortierten Keys, und
  `The next action is already decided: action=wait. Perform exactly this action and describe it
  in the Action line.`
  Passend: gleiche Art und TypeText → text exakt gleich; Key → keys gleich nach Normalisierung;
  Wait → jede Dauer (ausgeführt wird die geplante Dauer).
  - Treffer: Decision mit der GEPLANTEN Aktion, usage = Summe aller Versuche,
    rationale = `"{prefix}: {answer.rationale}"` bzw. `prefix` bei leerer Begründung.
  - Fehlversuch (andere Art, andere Werte, RequestInput, DecisionError): INFO-Zeile auf
    `click_agent.deciders.plan`:
    `Plan {name}, Schritt {i}/{total}: Aktion {kind} statt {geplant} verworfen, Versuch {k}/{n}`
    (kind = `action.kind.value` bzw. `fehler`; geplant = kind.value des Schritts).
  - Nach n Fehlversuchen (Änderung 2026-12-17): `DecisionError` mit Meldung
    `"{prefix}: keine passende Antwort für {geplant} nach {n} Versuchen"`, usage = Summe aller
    Versuche; keine Texte oder Werte in der Meldung.
- `Wait` wird mit `versuche` wieder gefragt (Änderung 2026-12-17, nimmt „Wait ohne Anfrage“ zurück)
  und folgt derselben strikten Regel wie `Key` (Fehlversuch-Zeile, DecisionError nach n).
- Ende: Hinweis `The task is complete. Finish.`; passend ist `Finish(claimed="success")`. Dann die
  bisherige Finish-Aktion des Plans, rationale `"Plan {name}, Ende: {answer.rationale}"`.
  Fehlversuch-Zeile `Plan {name}, Ende: Aktion {kind} statt finish verworfen, Versuch {k}/{n}`;
  ein `Finish` mit `claimed="failure"` heißt dort `finish_failure` (Entscheidung 2026-12-16).
  Nach n Fehlversuchen: bisherige Finish-Decision mit rationale `Plan {name}, Ende`.
- Klick-Schritte: unverändert.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from decimal import Decimal

import pytest
from hypothesis import HealthCheck, given, settings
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
from click_agent.domain.actions import (
    Action,
    ActionKind,
    Click,
    Finish,
    Key,
    Point,
    RequestInput,
    TypeText,
    Wait,
)
from click_agent.domain.task import ScreenSize, Task
from click_agent.planfile import GroundStep, ResolvedPlan

LOGGER = "click_agent.deciders.plan"
MARKER = "verworfen, Versuch"
BOX = (100, 200, 300, 400)
INSIDE = Point(x=150, y=250)

TYPE_STEP = TypeText(text="abc")
KEY_STEP = Key(keys=("alt", "tab"))
WAIT_STEP = Wait(seconds=1.5)
END_REASON = "Plan probe vollständig ausgeführt"
END_GOAL = "The task is complete. Finish."
WAIT_GOAL = (
    "The next action is already decided: action=wait. "
    "Perform exactly this action and describe it in the Action line."
)


def key_goal(joined: str) -> str:
    return (
        f"The next action is already decided: action=key with keys {joined}. "
        "Perform exactly this action and describe it in the Action line."
    )


def make_plan(*, text: str = "abc", name: str = "probe") -> ResolvedPlan:
    """4 Schritte: Text, Taste, Warten, Klick mit Bereich."""
    return ResolvedPlan(
        name=name,
        steps=(
            TypeText(text=text),
            KEY_STEP,
            WAIT_STEP,
            GroundStep(target="ziel-a", count=1, bereich=BOX),
        ),
    )


def make_task() -> Task:
    return Task(
        id="t-action-texte",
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


def usage_of(attempt: int) -> Usage:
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


class SequenceExecutor:
    """Liefert der Reihe nach Antworten (Aktion oder Fehler) und zeichnet jeden ctx auf.

    Versuch k bekommt `usage_of(k)`; ein `DecisionError` trägt ebenfalls `usage_of(k)`.
    """

    def __init__(self, answers: Sequence[Action | str], rationale: str = "r") -> None:
        self.answers = list(answers)
        self.rationale = rationale
        self.contexts: list[DecisionContext] = []

    def decide(self, ctx: DecisionContext) -> Decision:
        if len(self.contexts) >= len(self.answers):
            raise AssertionError("Ausführer öfter gefragt als erwartet")
        k = len(self.contexts)
        answer = self.answers[k]
        self.contexts.append(ctx)
        if isinstance(answer, str):
            raise DecisionError(answer, usage=usage_of(k))
        return Decision(action=answer, usage=usage_of(k), rationale=f"{self.rationale}{k + 1}")


FAIL = "Antwort nicht lesbar"
OTHER_CLICK = Click(point=Point(x=1, y=2))
QUESTION = RequestInput(question="Welches?")


def lines(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [r.getMessage() for r in caplog.records if MARKER in r.getMessage()]


@pytest.fixture(autouse=True)
def _capture(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)


# --- Ohne Wächter: unverändert -------------------------------------------------------------------


@pytest.mark.parametrize("done", [0, 1, 2, 4])
def test_without_versuche_direct_steps_and_end_do_not_call_executor(done: int) -> None:
    executor = SequenceExecutor([])

    decision = PlanDecider(make_plan(), executor).decide(context(done))

    assert executor.contexts == []
    assert decision.usage == Usage()


# --- Action-Texte --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("done", "goal"),
    [
        (0, "Type 'abc'."),
        (1, key_goal("alt+tab")),
        (2, WAIT_GOAL),
        (4, END_GOAL),
    ],
)
def test_executor_gets_action_text_as_hint_and_keeps_task_goal(done: int, goal: str) -> None:
    answers: list[Action] = [
        TYPE_STEP,
        KEY_STEP,
        WAIT_STEP,
        OTHER_CLICK,
        Finish(claimed="success", reason="x"),
    ]
    executor = SequenceExecutor([answers[done]])

    PlanDecider(make_plan(), executor, versuche=3).decide(context(done))

    assert [c.hint for c in executor.contexts] == [goal]
    assert [c.task.goal for c in executor.contexts] == ["Gesamtziel"]


def test_only_the_hint_is_added_to_the_context() -> None:
    ctx = context(0)
    executor = SequenceExecutor([TYPE_STEP])

    PlanDecider(make_plan(), executor, versuche=3).decide(ctx)

    assert executor.contexts == [ctx.model_copy(update={"hint": "Type 'abc'."})]


def test_overall_goal_stays_task_goal_on_every_attempt() -> None:
    executor = SequenceExecutor([OTHER_CLICK, OTHER_CLICK, TYPE_STEP])

    PlanDecider(make_plan(), executor, versuche=3).decide(context(0))

    assert len(executor.contexts) == 3
    assert all(c.task.goal == "Gesamtziel" for c in executor.contexts)
    assert all(c.hint == "Type 'abc'." for c in executor.contexts)


def test_every_attempt_gets_the_same_context() -> None:
    executor = SequenceExecutor([OTHER_CLICK, QUESTION, FAIL, KEY_STEP])

    PlanDecider(make_plan(), executor, versuche=5).decide(context(1))

    assert len(executor.contexts) == 4
    assert all(c == executor.contexts[0] for c in executor.contexts)


def test_type_text_goal_keeps_text_unchanged() -> None:
    plan = make_plan(text="a b'c")
    executor = SequenceExecutor([TypeText(text="a b'c")])

    PlanDecider(plan, executor, versuche=1).decide(context(0))

    assert executor.contexts[0].hint == "Type 'a b'c'."


@pytest.mark.parametrize(
    ("keys", "goal"),
    [
        (("enter",), key_goal("enter")),
        (("ctrl", "shift", "t"), key_goal("ctrl+shift+t")),
        (("t", "Shift", "CTRL"), key_goal("ctrl+shift+t")),
        (("Return",), key_goal("enter")),
    ],
)
def test_key_goal_is_hint_with_normalised_sorted_keys(keys: tuple[str, ...], goal: str) -> None:
    step = Key(keys=keys)
    plan = ResolvedPlan(name="probe", steps=(step,))
    executor = SequenceExecutor([step])

    PlanDecider(plan, executor, versuche=1).decide(context(0))

    assert executor.contexts[0].hint == goal


# --- Warten mit Hinweis (wieder gefragt, Änderung 2026-12-17) ------------------------------------


@pytest.mark.parametrize("versuche", [1, 2, 5])
def test_wait_with_versuche_asks_executor_once_with_hint_goal(versuche: int) -> None:
    executor = SequenceExecutor([Wait(seconds=1.5)])

    decision = PlanDecider(make_plan(), executor, versuche=versuche).decide(context(2))

    assert [c.hint for c in executor.contexts] == [WAIT_GOAL]
    assert decision.action == WAIT_STEP
    assert decision.usage == usage_of(0)
    assert decision.rationale == "Plan probe, Schritt 3/4: r1"


@pytest.mark.parametrize("answer_seconds", [0.1, 1.0, 1.5, 30.0])
def test_wait_answer_with_any_seconds_is_a_hit(answer_seconds: float) -> None:
    executor = SequenceExecutor([Wait(seconds=answer_seconds)])

    decision = PlanDecider(make_plan(), executor, versuche=3).decide(context(2))

    assert decision.action == WAIT_STEP
    assert len(executor.contexts) == 1


@pytest.mark.parametrize("seconds", [0.25, 2.0, 60.0])
def test_wait_with_versuche_executes_planned_seconds_not_model_seconds(seconds: float) -> None:
    step = Wait(seconds=seconds)
    plan = ResolvedPlan(name="probe", steps=(step,))
    executor = SequenceExecutor([Wait(seconds=5)])

    decision = PlanDecider(plan, executor, versuche=3).decide(context(0))

    assert decision.action == step


def test_wait_hit_returns_planned_action_without_expectation_from_model() -> None:
    executor = SequenceExecutor([Wait(seconds=1.5, expectation="egal")])

    decision = PlanDecider(make_plan(), executor, versuche=2).decide(context(2))

    assert decision.action == WAIT_STEP


@pytest.mark.parametrize(
    "wrong",
    [
        OTHER_CLICK,
        KEY_STEP,
        TYPE_STEP,
        QUESTION,
        Finish(claimed="success", reason="fertig"),
        Finish(claimed="failure", reason="nein"),
        FAIL,
    ],
    ids=["klick", "taste", "text", "rueckfrage", "ende", "ende_failure", "fehler"],
)
def test_wait_mismatch_is_retried_with_summed_usage(wrong: Action | str) -> None:
    executor = SequenceExecutor([wrong, Wait(seconds=3)])

    decision = PlanDecider(make_plan(), executor, versuche=5).decide(context(2))

    assert decision.action == WAIT_STEP
    assert len(executor.contexts) == 2
    assert decision.usage == usage_sum(2)
    assert decision.rationale == "Plan probe, Schritt 3/4: r2"


def test_wait_without_versuche_still_does_not_ask() -> None:
    executor = SequenceExecutor([])

    decision = PlanDecider(make_plan(), executor).decide(context(2))

    assert executor.contexts == []
    assert decision == Decision(
        action=WAIT_STEP, usage=Usage(), rationale="Plan probe, Schritt 3/4"
    )


def test_wait_miss_lines_name_wait_as_planned(caplog: pytest.LogCaptureFixture) -> None:
    answers: list[Action | str] = [
        OTHER_CLICK,
        FAIL,
        Finish(claimed="failure", reason="n"),
        QUESTION,
        Wait(seconds=1),
    ]

    PlanDecider(make_plan(), SequenceExecutor(answers), versuche=5).decide(context(2))

    assert lines(caplog) == [
        "Plan probe, Schritt 3/4: Aktion click statt wait verworfen, Versuch 1/5",
        "Plan probe, Schritt 3/4: Aktion fehler statt wait verworfen, Versuch 2/5",
        "Plan probe, Schritt 3/4: Aktion finish_failure statt wait verworfen, Versuch 3/5",
        "Plan probe, Schritt 3/4: Aktion request_input statt wait verworfen, Versuch 4/5",
    ]


# --- Treffer -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("done", "planned", "answer", "prefix"),
    [
        (0, TYPE_STEP, TypeText(text="abc"), "Plan probe, Schritt 1/4"),
        (1, KEY_STEP, Key(keys=("alt", "tab")), "Plan probe, Schritt 2/4"),
    ],
)
def test_hit_on_first_attempt_returns_planned_action(
    done: int, planned: Action, answer: Action, prefix: str, caplog: pytest.LogCaptureFixture
) -> None:
    executor = SequenceExecutor([answer])

    decision = PlanDecider(make_plan(), executor, versuche=5).decide(context(done))

    assert decision.action == planned
    assert decision.usage == usage_of(0)
    assert decision.rationale == f"{prefix}: r1"
    assert len(executor.contexts) == 1
    assert lines(caplog) == []


@pytest.mark.parametrize("k", [2, 3, 5])
def test_hit_in_kth_attempt_calls_k_times_and_sums_usage(k: int) -> None:
    executor = SequenceExecutor([OTHER_CLICK] * (k - 1) + [TYPE_STEP])

    decision = PlanDecider(make_plan(), executor, versuche=5).decide(context(0))

    assert decision.action == TYPE_STEP
    assert len(executor.contexts) == k
    assert decision.usage == usage_sum(k)
    assert decision.rationale == f"Plan probe, Schritt 1/4: r{k}"


def test_hit_with_empty_rationale_has_only_prefix() -> None:
    class EmptyRationale(SequenceExecutor):
        def decide(self, ctx: DecisionContext) -> Decision:
            decision = super().decide(ctx)
            return decision.model_copy(update={"rationale": ""})

    executor = EmptyRationale([TYPE_STEP])

    decision = PlanDecider(make_plan(), executor, versuche=2).decide(context(0))

    assert decision.rationale == "Plan probe, Schritt 1/4"
    assert len(executor.contexts) == 1


def test_type_text_hit_returns_planned_action_not_executor_action() -> None:
    """Die Antwort darf Zusatzfelder (expectation) tragen; zurück kommt der geplante Schritt."""
    executor = SequenceExecutor([TypeText(text="abc", expectation="egal")])

    decision = PlanDecider(make_plan(), executor, versuche=2).decide(context(0))

    assert decision.action == TYPE_STEP
    assert len(executor.contexts) == 1


@pytest.mark.parametrize(
    "keys", [("ALT", "TAB"), ("Alt", "Tab"), ("tab", "alt")], ids=["gross", "gemischt", "reihe"]
)
def test_key_matches_after_normalisation(keys: tuple[str, ...]) -> None:
    executor = SequenceExecutor([Key(keys=keys)])

    decision = PlanDecider(make_plan(), executor, versuche=3).decide(context(1))

    assert decision.action == KEY_STEP
    assert len(executor.contexts) == 1


# --- Fehlversuche --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "wrong",
    [
        TypeText(text="ABC"),
        TypeText(text="abc "),
        TypeText(text="ab"),
        OTHER_CLICK,
        KEY_STEP,
        Wait(seconds=1.5),
        QUESTION,
        Finish(claimed="success", reason="fertig"),
        FAIL,
    ],
    ids=[
        "gross",
        "leerzeichen",
        "kuerzer",
        "klick",
        "taste",
        "warten",
        "rueckfrage",
        "ende",
        "fehler",
    ],
)
def test_type_text_mismatch_is_retried(wrong: Action | str) -> None:
    executor = SequenceExecutor([wrong, TYPE_STEP])

    decision = PlanDecider(make_plan(), executor, versuche=5).decide(context(0))

    assert decision.action == TYPE_STEP
    assert len(executor.contexts) == 2
    assert decision.usage == usage_sum(2)


@pytest.mark.parametrize(
    "wrong",
    [
        Key(keys=("tab",)),
        Key(keys=("alt", "tab", "shift")),
        Key(keys=("enter",)),
        TYPE_STEP,
        Wait(seconds=1),
    ],
    ids=["teilmenge", "obermenge", "andere", "text", "warten"],
)
def test_key_mismatch_is_retried(wrong: Action) -> None:
    executor = SequenceExecutor([wrong, KEY_STEP])

    decision = PlanDecider(make_plan(), executor, versuche=5).decide(context(1))

    assert decision.action == KEY_STEP
    assert len(executor.contexts) == 2


def test_request_input_is_not_passed_through_on_direct_steps() -> None:
    executor = SequenceExecutor([QUESTION, QUESTION])

    with pytest.raises(DecisionError):
        PlanDecider(make_plan(), executor, versuche=2).decide(context(0))

    assert len(executor.contexts) == 2


@pytest.mark.parametrize(
    ("done", "geplant"),
    [(0, "type_text"), (1, "key"), (2, "wait")],
    ids=["text", "taste", "warten"],
)
@pytest.mark.parametrize("versuche", [1, 2, 5])
def test_after_all_misses_raises_decision_error_with_summed_usage(
    done: int, geplant: str, versuche: int
) -> None:
    executor = SequenceExecutor([OTHER_CLICK] * versuche)

    with pytest.raises(DecisionError) as raised:
        PlanDecider(make_plan(), executor, versuche=versuche).decide(context(done))

    assert str(raised.value) == (
        f"Plan probe, Schritt {done + 1}/4: keine passende Antwort für {geplant} "
        f"nach {versuche} Versuchen"
    )
    assert raised.value.usage == usage_sum(versuche)
    assert len(executor.contexts) == versuche


def test_all_attempts_decision_error_raises_decision_error_with_summed_usage() -> None:
    executor = SequenceExecutor([FAIL, FAIL, FAIL])

    with pytest.raises(DecisionError) as raised:
        PlanDecider(make_plan(), executor, versuche=3).decide(context(0))

    assert str(raised.value) == (
        "Plan probe, Schritt 1/4: keine passende Antwort für type_text nach 3 Versuchen"
    )
    assert raised.value.usage == usage_sum(3)


def test_error_after_misses_uses_plan_name() -> None:
    executor = SequenceExecutor([OTHER_CLICK, OTHER_CLICK])

    with pytest.raises(DecisionError) as raised:
        PlanDecider(make_plan(name="barbuchung_nutzer"), executor, versuche=2).decide(context(1))

    assert str(raised.value) == (
        "Plan barbuchung_nutzer, Schritt 2/4: keine passende Antwort für key nach 2 Versuchen"
    )


def test_decision_error_without_usage_counts_as_zero() -> None:
    class NoUsageError:
        def __init__(self) -> None:
            self.calls = 0

        def decide(self, ctx: DecisionContext) -> Decision:
            self.calls += 1
            if self.calls == 1:
                raise DecisionError("kaputt")
            return Decision(action=TYPE_STEP, usage=usage_of(1), rationale="ok")

    executor = NoUsageError()

    decision = PlanDecider(make_plan(), executor, versuche=3).decide(context(0))

    assert decision.action == TYPE_STEP
    assert decision.usage == usage_of(1)
    assert executor.calls == 2


def test_each_decide_call_has_its_own_attempt_budget() -> None:
    executor = SequenceExecutor([OTHER_CLICK, OTHER_CLICK, OTHER_CLICK, TYPE_STEP])
    decider = PlanDecider(make_plan(), executor, versuche=2)

    with pytest.raises(DecisionError) as first:
        decider.decide(context(0))
    second = decider.decide(context(0))

    assert first.value.usage == usage_sum(2)
    assert second.rationale == "Plan probe, Schritt 1/4: r4"
    assert len(executor.contexts) == 4


# --- Ende ----------------------------------------------------------------------------------------


def test_end_with_success_finish_returns_plan_finish() -> None:
    executor = SequenceExecutor([Finish(claimed="success", reason="vom Modell")])

    decision = PlanDecider(make_plan(), executor, versuche=5).decide(context(4))

    assert decision.action == Finish(claimed="success", reason=END_REASON)
    assert decision.rationale == "Plan probe, Ende: r1"
    assert decision.usage == usage_of(0)
    assert len(executor.contexts) == 1


@pytest.mark.parametrize(
    "wrong",
    [Finish(claimed="failure", reason="nein"), TYPE_STEP, OTHER_CLICK, QUESTION, FAIL],
    ids=["failure", "text", "klick", "rueckfrage", "fehler"],
)
def test_end_mismatch_is_retried(wrong: Action | str) -> None:
    executor = SequenceExecutor([wrong, Finish(claimed="success", reason="x")])

    decision = PlanDecider(make_plan(), executor, versuche=5).decide(context(4))

    assert decision.action == Finish(claimed="success", reason=END_REASON)
    assert decision.rationale == "Plan probe, Ende: r2"
    assert decision.usage == usage_sum(2)


@pytest.mark.parametrize("versuche", [1, 3])
def test_end_after_all_misses_still_finishes_with_success(versuche: int) -> None:
    executor = SequenceExecutor([Finish(claimed="failure", reason="nein")] * versuche)

    decision = PlanDecider(make_plan(), executor, versuche=versuche).decide(context(4))

    assert decision.action == Finish(claimed="success", reason=END_REASON)
    assert decision.rationale == "Plan probe, Ende"
    assert decision.usage == usage_sum(versuche)
    assert len(executor.contexts) == versuche


def test_more_history_than_steps_still_asks_with_end_text() -> None:
    executor = SequenceExecutor([Finish(claimed="success", reason="x")])

    decision = PlanDecider(make_plan(), executor, versuche=2).decide(context(7))

    assert isinstance(decision.action, Finish)
    assert executor.contexts[0].hint == END_GOAL


# --- Klick-Schritte unverändert ------------------------------------------------------------------


def test_click_step_with_bereich_still_uses_click_text_and_guard() -> None:
    executor = SequenceExecutor([Click(point=INSIDE)])

    decision = PlanDecider(make_plan(), executor, versuche=5).decide(context(3))

    assert decision.action == Click(point=INSIDE, count=1, button="left")
    assert executor.contexts[0].hint == "Click on ziel-a."
    assert executor.contexts[0].task.goal == "Gesamtziel"


# --- Logzeilen -----------------------------------------------------------------------------------


def test_one_miss_then_hit_logs_exactly_one_line(caplog: pytest.LogCaptureFixture) -> None:
    PlanDecider(make_plan(), SequenceExecutor([OTHER_CLICK, TYPE_STEP]), versuche=5).decide(
        context(0)
    )

    assert lines(caplog) == [
        "Plan probe, Schritt 1/4: Aktion click statt type_text verworfen, Versuch 1/5"
    ]


def test_rejected_line_is_info_on_plan_logger(caplog: pytest.LogCaptureFixture) -> None:
    PlanDecider(make_plan(), SequenceExecutor([OTHER_CLICK, KEY_STEP]), versuche=5).decide(
        context(1)
    )

    records = [r for r in caplog.records if MARKER in r.getMessage()]
    assert len(records) == 1
    assert records[0].levelno == logging.INFO
    assert records[0].name == LOGGER


def test_each_miss_logs_its_kind_and_attempt(caplog: pytest.LogCaptureFixture) -> None:
    answers: list[Action | str] = [
        TypeText(text="xyz"),
        QUESTION,
        FAIL,
        Finish(claimed="success", reason="x"),
        Key(keys=("enter",)),
    ]

    with pytest.raises(DecisionError):
        PlanDecider(make_plan(), SequenceExecutor(answers), versuche=5).decide(context(1))

    assert lines(caplog) == [
        "Plan probe, Schritt 2/4: Aktion type_text statt key verworfen, Versuch 1/5",
        "Plan probe, Schritt 2/4: Aktion request_input statt key verworfen, Versuch 2/5",
        "Plan probe, Schritt 2/4: Aktion fehler statt key verworfen, Versuch 3/5",
        "Plan probe, Schritt 2/4: Aktion finish statt key verworfen, Versuch 4/5",
        "Plan probe, Schritt 2/4: Aktion key statt key verworfen, Versuch 5/5",
    ]


def test_end_miss_lines_use_end_prefix(caplog: pytest.LogCaptureFixture) -> None:
    answers: list[Action | str] = [Finish(claimed="failure", reason="n"), FAIL, OTHER_CLICK]

    PlanDecider(make_plan(), SequenceExecutor(answers), versuche=3).decide(context(4))

    assert lines(caplog) == [
        "Plan probe, Ende: Aktion finish_failure statt finish verworfen, Versuch 1/3",
        "Plan probe, Ende: Aktion fehler statt finish verworfen, Versuch 2/3",
        "Plan probe, Ende: Aktion click statt finish verworfen, Versuch 3/3",
    ]


def test_line_uses_plan_name(caplog: pytest.LogCaptureFixture) -> None:
    plan = make_plan(name="barbuchung_nutzer")

    PlanDecider(plan, SequenceExecutor([OTHER_CLICK, TYPE_STEP]), versuche=3).decide(context(0))

    assert lines(caplog) == [
        "Plan barbuchung_nutzer, Schritt 1/4: Aktion click statt type_text verworfen, Versuch 1/3"
    ]


def test_wait_all_misses_raise_with_summed_usage_and_wait_in_message() -> None:
    executor = SequenceExecutor([FAIL, QUESTION, OTHER_CLICK])

    with pytest.raises(DecisionError) as raised:
        PlanDecider(make_plan(name="barbuchung_nutzer"), executor, versuche=3).decide(context(2))

    assert str(raised.value) == (
        "Plan barbuchung_nutzer, Schritt 3/4: keine passende Antwort für wait nach 3 Versuchen"
    )
    assert raised.value.usage == usage_sum(3)


def test_without_versuche_no_lines(caplog: pytest.LogCaptureFixture) -> None:
    for done in (0, 1, 2, 4):
        PlanDecider(make_plan(), SequenceExecutor([])).decide(context(done))

    assert lines(caplog) == []


def test_log_contains_no_texts_or_values(caplog: pytest.LogCaptureFixture) -> None:
    plan = make_plan(text="wert-geheim-42")
    answers: list[Action | str] = [
        TypeText(text="antwort-geheim-7"),
        RequestInput(question="frage-geheim-9"),
        "fehler-geheim-3",
    ]

    with pytest.raises(DecisionError) as raised:
        PlanDecider(plan, SequenceExecutor(answers), versuche=3).decide(context(0))

    assert len(lines(caplog)) == 3
    for secret in ("wert-geheim-42", "antwort-geheim-7", "frage-geheim-9", "fehler-geheim-3"):
        assert secret not in caplog.text
        assert secret not in str(raised.value)


# --- Property-based ------------------------------------------------------------------------------

PLANNED_BY_DONE: dict[int, Action] = {0: TYPE_STEP, 1: KEY_STEP, 2: WAIT_STEP}
GEPLANT_BY_DONE: dict[int, str] = {0: "type_text", 1: "key", 2: "wait"}
HIT_BY_DONE: dict[int, Action] = {
    0: TYPE_STEP,
    1: Key(keys=("TAB", "Alt")),
    2: Wait(seconds=7),
    4: Finish(claimed="success", reason="egal"),
}
MISSES: list[Action | str] = [
    OTHER_CLICK,
    QUESTION,
    FAIL,
    TypeText(text="abd"),
    Key(keys=("enter",)),
    Finish(claimed="failure", reason="n"),
]


@st.composite
def answer_lists(draw: st.DrawFn, done: int) -> list[Action | str]:
    hit = HIT_BY_DONE[done]
    pool: list[Action | str] = [m for m in MISSES if m != hit]
    choices = st.one_of(st.sampled_from(pool), st.just(hit))
    return draw(st.lists(choices, min_size=6, max_size=6))


def _is_hit(answer: Action | str, done: int) -> bool:
    return (
        answer == HIT_BY_DONE[done]
        or (done == 0 and isinstance(answer, TypeText) and answer.text == "abc")
        or (done == 2 and isinstance(answer, Wait))
    )


@settings(max_examples=200, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(data=st.data(), done=st.sampled_from([0, 1, 2, 4]), versuche=st.integers(1, 6))
def test_calls_usage_and_action_follow_first_hit(
    caplog: pytest.LogCaptureFixture, data: st.DataObject, done: int, versuche: int
) -> None:
    caplog.clear()
    answers = data.draw(answer_lists(done))
    executor = SequenceExecutor(answers)
    first_hit = next((k for k, a in enumerate(answers[:versuche]) if _is_hit(a, done)), None)
    calls = versuche if first_hit is None else first_hit + 1
    decider = PlanDecider(make_plan(), executor, versuche=versuche)

    if first_hit is None and done != 4:
        with pytest.raises(DecisionError) as raised:
            decider.decide(context(done))
        assert str(raised.value) == (
            f"Plan probe, Schritt {done + 1}/4: keine passende Antwort für "
            f"{GEPLANT_BY_DONE[done]} nach {versuche} Versuchen"
        )
        assert raised.value.usage == usage_sum(calls)
    else:
        decision = decider.decide(context(done))
        expected: Action = (
            Finish(claimed="success", reason=END_REASON) if done == 4 else PLANNED_BY_DONE[done]
        )
        assert decision.action == expected
        assert decision.usage == usage_sum(calls)
    assert len(executor.contexts) == calls
    assert len(lines(caplog)) == (versuche if first_hit is None else first_hit)


@settings(max_examples=50)
@given(
    seconds=st.floats(min_value=0.01, max_value=600, allow_nan=False),
    answer_seconds=st.floats(min_value=0.01, max_value=600, allow_nan=False),
    versuche=st.integers(1, 6),
)
def test_wait_hit_always_executes_planned_seconds(
    seconds: float, answer_seconds: float, versuche: int
) -> None:
    step = Wait(seconds=seconds)
    executor = SequenceExecutor([Wait(seconds=answer_seconds)])

    decision = PlanDecider(
        ResolvedPlan(name="probe", steps=(step,)), executor, versuche=versuche
    ).decide(context(0))

    assert [c.hint for c in executor.contexts] == [WAIT_GOAL]
    assert decision.action == step
    assert decision.usage == usage_of(0)
    assert decision.rationale == "Plan probe, Schritt 1/1: r1"
