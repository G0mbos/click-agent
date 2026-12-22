"""`PlanDecider` mit Treffer-Wächter: Logzeile pro verworfenem Versuch.

Festgelegt:
- Logger `click_agent.deciders.plan`, Level INFO, je verworfenem Versuch (Klick außerhalb des
  Bereichs) genau eine Zeile im Format
  `Plan {name}, Schritt {i}/{total}: Klick ({x}, {y}) außerhalb des Trefferbereichs verworfen,
  Versuch {k}/{n}`.
- Keine Zielbeschreibung, keine Platzhalterwerte im Log.
- Angenommene Klicks, Schritte ohne `bereich` und Läufe ohne `versuche` erzeugen keine solche Zeile.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence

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

LOGGER = "click_agent.deciders.plan"
MARKER = "außerhalb des Trefferbereichs verworfen"
BOX = (100, 200, 300, 400)
INSIDE = Point(x=150, y=250)
OUTSIDE = Point(x=1234, y=777)


def make_task() -> Task:
    return Task(
        id="t-waechter-log",
        goal="Gesamtziel",
        screen=ScreenSize(width=1280, height=800),
        allowed_kinds=frozenset(
            {ActionKind.CLICK, ActionKind.TYPE_TEXT, ActionKind.KEY, ActionKind.WAIT}
        ),
    )


def context(done: int) -> DecisionContext:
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
    bereich: tuple[int, int, int, int] | None = BOX,
    *,
    name: str = "probe",
    target: str = "ziel-a",
    text: str = "t",
) -> ResolvedPlan:
    """3 Schritte: Text, Klick-Schritt (Schritt 2/3), Taste."""
    return ResolvedPlan(
        name=name,
        steps=(
            TypeText(text=text),
            GroundStep(target=target, count=1, bereich=bereich),
            Key(keys=("tab",)),
        ),
    )


class SequenceExecutor:
    def __init__(self, answers: Sequence[Decision]) -> None:
        self.answers = list(answers)
        self.calls = 0

    def decide(self, ctx: DecisionContext) -> Decision:
        del ctx
        if self.calls >= len(self.answers):
            raise AssertionError("Ausführer öfter gefragt als erwartet")
        answer = self.answers[self.calls]
        self.calls += 1
        return answer


def clicks(points: Sequence[Point]) -> SequenceExecutor:
    return SequenceExecutor(
        [Decision(action=Click(point=p), usage=Usage(), rationale="r") for p in points]
    )


def expected_line(x: int, y: int, k: int, n: int, *, name: str = "probe") -> str:
    return (
        f"Plan {name}, Schritt 2/3: Klick ({x}, {y}) außerhalb des Trefferbereichs verworfen, "
        f"Versuch {k}/{n}"
    )


def rejected(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [r for r in caplog.records if MARKER in r.getMessage()]


@pytest.fixture(autouse=True)
def _capture_info(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)


# --- Anzahl und Text -----------------------------------------------------------------------------


def test_one_miss_then_hit_logs_exactly_one_line(caplog: pytest.LogCaptureFixture) -> None:
    PlanDecider(plan(), clicks([OUTSIDE, INSIDE]), versuche=5).decide(context(1))

    assert [r.getMessage() for r in rejected(caplog)] == [expected_line(1234, 777, 1, 5)]


def test_rejected_line_has_info_level_and_plan_logger(caplog: pytest.LogCaptureFixture) -> None:
    PlanDecider(plan(), clicks([OUTSIDE, INSIDE]), versuche=5).decide(context(1))

    records = rejected(caplog)
    assert len(records) == 1
    assert records[0].levelno == logging.INFO
    assert records[0].name == LOGGER


def test_each_miss_logs_its_own_point_and_attempt_number(
    caplog: pytest.LogCaptureFixture,
) -> None:
    points = [Point(x=99, y=250), Point(x=0, y=0), Point(x=301, y=401), INSIDE]

    PlanDecider(plan(), clicks(points), versuche=5).decide(context(1))

    assert [r.getMessage() for r in rejected(caplog)] == [
        expected_line(99, 250, 1, 5),
        expected_line(0, 0, 2, 5),
        expected_line(301, 401, 3, 5),
    ]


@pytest.mark.parametrize("versuche", [1, 2, 5])
def test_all_misses_log_one_line_each_before_decision_error(
    caplog: pytest.LogCaptureFixture, versuche: int
) -> None:
    with pytest.raises(DecisionError):
        PlanDecider(plan(), clicks([OUTSIDE] * versuche), versuche=versuche).decide(context(1))

    assert [r.getMessage() for r in rejected(caplog)] == [
        expected_line(1234, 777, k, versuche) for k in range(1, versuche + 1)
    ]


def test_line_uses_plan_name_and_step_position(caplog: pytest.LogCaptureFixture) -> None:
    the_plan = ResolvedPlan(
        name="barbuchung_nutzer",
        steps=(
            GroundStep(target="a", count=1, bereich=BOX),
            Key(keys=("tab",)),
            GroundStep(target="b", count=2, bereich=BOX),
            Key(keys=("tab",)),
        ),
    )

    PlanDecider(the_plan, clicks([Point(x=5, y=6), INSIDE]), versuche=3).decide(context(2))

    assert [r.getMessage() for r in rejected(caplog)] == [
        "Plan barbuchung_nutzer, Schritt 3/4: Klick (5, 6) außerhalb des Trefferbereichs "
        "verworfen, Versuch 1/3"
    ]


# --- Keine Zeile ---------------------------------------------------------------------------------


def test_hit_on_first_attempt_logs_no_rejection(caplog: pytest.LogCaptureFixture) -> None:
    PlanDecider(plan(), clicks([INSIDE]), versuche=5).decide(context(1))

    assert rejected(caplog) == []


def test_step_without_bereich_logs_no_rejection(caplog: pytest.LogCaptureFixture) -> None:
    PlanDecider(plan(None), clicks([OUTSIDE]), versuche=5).decide(context(1))

    assert rejected(caplog) == []


def test_without_versuche_logs_no_rejection(caplog: pytest.LogCaptureFixture) -> None:
    PlanDecider(plan(), clicks([OUTSIDE])).decide(context(1))

    assert rejected(caplog) == []


def test_request_input_is_not_logged_as_rejection(caplog: pytest.LogCaptureFixture) -> None:
    question = Decision(action=RequestInput(question="Welches?"), usage=Usage(), rationale="r")
    executor = SequenceExecutor(
        [Decision(action=Click(point=OUTSIDE), usage=Usage(), rationale="r"), question]
    )

    PlanDecider(plan(), executor, versuche=5).decide(context(1))

    assert [r.getMessage() for r in rejected(caplog)] == [expected_line(1234, 777, 1, 5)]


# --- Sicherheit: keine Ziele, keine Werte --------------------------------------------------------


def test_log_contains_no_target_and_no_placeholder_values(
    caplog: pytest.LogCaptureFixture,
) -> None:
    the_plan = plan(target="ziel-geheim-b", text="wert-geheim-42")

    with pytest.raises(DecisionError):
        PlanDecider(the_plan, clicks([OUTSIDE] * 5), versuche=5).decide(context(1))

    assert len(rejected(caplog)) == 5
    assert "ziel-geheim-b" not in caplog.text
    assert "wert-geheim-42" not in caplog.text


# --- Property-based ------------------------------------------------------------------------------

points_strategy = st.builds(Point, x=st.integers(0, 1279), y=st.integers(0, 799))


def _inside(point: Point) -> bool:
    x1, y1, x2, y2 = BOX
    return x1 <= point.x <= x2 and y1 <= point.y <= y2


@settings(max_examples=150, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(
    versuche=st.integers(min_value=1, max_value=6),
    points=st.lists(points_strategy, min_size=6, max_size=6),
)
def test_number_of_lines_equals_number_of_misses_before_first_hit(
    caplog: pytest.LogCaptureFixture, versuche: int, points: list[Point]
) -> None:
    caplog.clear()
    first_hit = next((k for k, p in enumerate(points[:versuche]) if _inside(p)), None)
    misses = points[:versuche] if first_hit is None else points[:first_hit]

    try:
        PlanDecider(plan(), clicks(points), versuche=versuche).decide(context(1))
    except DecisionError:
        assert first_hit is None

    assert [r.getMessage() for r in rejected(caplog)] == [
        expected_line(p.x, p.y, k, versuche) for k, p in enumerate(misses, start=1)
    ]


# --- Falsche Art und Fehler als Fehlversuch (Änderung 2026-12-17) --------------------------------


class MixedExecutor:
    """Liefert Antworten oder wirft `DecisionError` (für Strings), der Reihe nach."""

    def __init__(self, answers: Sequence[Decision | str]) -> None:
        self.answers = list(answers)
        self.calls = 0

    def decide(self, ctx: DecisionContext) -> Decision:
        del ctx
        if self.calls >= len(self.answers):
            raise AssertionError("Ausführer öfter gefragt als erwartet")
        answer = self.answers[self.calls]
        self.calls += 1
        if isinstance(answer, str):
            raise DecisionError(answer, usage=Usage())
        return answer


def _decision(action: Click | TypeText | Key | Finish) -> Decision:
    return Decision(action=action, usage=Usage(), rationale="r")


def all_rejections(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [r for r in caplog.records if "verworfen, Versuch" in r.getMessage()]


def test_wrong_kinds_and_errors_on_click_step_log_one_line_each(
    caplog: pytest.LogCaptureFixture,
) -> None:
    answers: list[Decision | str] = [
        _decision(TypeText(text="x")),
        "nicht lesbar",
        _decision(Finish(claimed="failure", reason="n")),
        _decision(Finish(claimed="success", reason="f")),
        _decision(Click(point=OUTSIDE)),
        _decision(Click(point=INSIDE)),
    ]

    PlanDecider(plan(), MixedExecutor(answers), versuche=6).decide(context(1))

    assert [r.getMessage() for r in all_rejections(caplog)] == [
        "Plan probe, Schritt 2/3: Aktion type_text statt click verworfen, Versuch 1/6",
        "Plan probe, Schritt 2/3: Aktion fehler statt click verworfen, Versuch 2/6",
        "Plan probe, Schritt 2/3: Aktion finish_failure statt click verworfen, Versuch 3/6",
        "Plan probe, Schritt 2/3: Aktion finish statt click verworfen, Versuch 4/6",
        expected_line(1234, 777, 5, 6),
    ]
    assert all(r.levelno == logging.INFO and r.name == LOGGER for r in all_rejections(caplog))


def test_wrong_kind_on_double_click_step_names_double_click(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Annahme: geplant = `double_click` bei Schritten mit count 2."""
    the_plan = ResolvedPlan(
        name="probe",
        steps=(
            TypeText(text="t"),
            GroundStep(target="ziel-a", count=2, bereich=BOX),
            Key(keys=("tab",)),
        ),
    )
    answers: list[Decision | str] = [
        _decision(Key(keys=("enter",))),
        _decision(Click(point=INSIDE)),
    ]

    PlanDecider(the_plan, MixedExecutor(answers), versuche=3).decide(context(1))

    assert [r.getMessage() for r in all_rejections(caplog)] == [
        "Plan probe, Schritt 2/3: Aktion key statt double_click verworfen, Versuch 1/3"
    ]


def test_click_step_error_line_contains_no_error_text_or_values(
    caplog: pytest.LogCaptureFixture,
) -> None:
    the_plan = plan(target="ziel-geheim-b", text="wert-geheim-42")
    answers: list[Decision | str] = [
        "fehler-geheim-3",
        _decision(TypeText(text="antwort-geheim-7")),
    ]

    with pytest.raises(DecisionError):
        PlanDecider(the_plan, MixedExecutor(answers), versuche=2).decide(context(1))

    assert len(all_rejections(caplog)) == 2
    for secret in ("ziel-geheim-b", "wert-geheim-42", "fehler-geheim-3", "antwort-geheim-7"):
        assert secret not in caplog.text


def test_without_versuche_wrong_kind_logs_no_rejection(caplog: pytest.LogCaptureFixture) -> None:
    with pytest.raises(DecisionError):
        PlanDecider(plan(), MixedExecutor([_decision(TypeText(text="x"))])).decide(context(1))

    assert all_rejections(caplog) == []
