"""Wiederholt abgelehntes Ziel und Zielbestätigung durch den Menschen.

Spezifikation: docs/SPEC-LAUFKERN.md, Version 3.4 (Abschnitt 11, Punkte 21 bis 23), Abschnitt 8
(Tabelle, `RunConfig.max_goal_rejections`, `EndCause.GOAL_REJECTED`) und Abschnitt 10 („Beispiele
zu 3.4“). Texte (`question`, `reason`, `detail`) werden nur über Schlüsselwörter geprüft (Punkt 20).

Neue Namen (`RunEvent.GOAL_REJECTED_REPEATEDLY`, `EndCause.GOAL_REJECTED`) werden über den Wert
nachgeschlagen (`RunEvent("goal_rejected_repeatedly")`), damit die Datei vor der Umsetzung
typsauber bleibt und jeder Test einzeln aus dem richtigen Grund rot ist.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

import pytest
from fakes import (
    Harness,
    ScriptItem,
    assert_valid_recording,
    click,
    decision,
    decision_error,
    deps_with_human_goal_check,
    finish_failure,
    finish_success,
    harness,
    make_task,
    rejection_config,
    request_input,
)
from hypothesis import given, settings
from hypothesis import strategies as st
from spec_tables import CAUSE_TO_STATE, QUESTION_CAUSES, TRANSITIONS

from click_agent.core.budget import BudgetLimits
from click_agent.core.protocols import StepOutcome
from click_agent.core.runner import EndCause, RunConfig, RunResult, run
from click_agent.core.state_machine import TERMINAL_STATES, RunEvent, RunState, transition
from click_agent.domain.actions import Finish, TypeText

S = RunState
E = RunEvent
OUT = StepOutcome

# Punkt 23: diese Antworten (nach strip(), ohne Groß-/Kleinschreibung) bestätigen das Ziel.
YES = frozenset({"ja", "j", "yes", "y"})


def goal_rejected_event() -> RunEvent:
    return RunEvent("goal_rejected_repeatedly")


def goal_rejected_cause() -> EndCause:
    return EndCause("goal_rejected")


def outcomes(result: RunResult) -> list[StepOutcome]:
    return [record.outcome for record in result.history]


def run_with_human(h: Harness, config: RunConfig | None = None) -> RunResult:
    """Lauf mit `goal_check=None`: Der Runner fragt den Menschen (Punkt 23)."""
    return run(make_task(), deps_with_human_goal_check(h), config)


def check_result(h: Harness, result: RunResult) -> None:
    """Gemeinsame Garantien für jeden Lauf (Abschnitte 1, 7, 8)."""
    assert result.state in TERMINAL_STATES
    assert CAUSE_TO_STATE[result.cause] == result.state
    assert result.steps == h.decider.calls
    assert len(result.history) == result.steps
    assert [record.step for record in result.history] == list(range(1, result.steps + 1))
    assert_valid_recording(h.recorder.events, result, TRANSITIONS)


def assert_mentions(text: str | None, *keywords: str) -> None:
    """Der Text nennt jedes Schlüsselwort (ohne Groß-/Kleinschreibung), der Wortlaut ist frei."""
    assert isinstance(text, str), text
    for keyword in keywords:
        assert keyword.lower() in text.lower(), (keyword, text)


def is_yes(answer: str | Exception | None) -> bool:
    return isinstance(answer, str) and answer.strip().lower() in YES


# --- Öffentliche Namen (Abschnitt 8, Punkt 21) ---------------------------------------------------


def test_run_config_allows_two_goal_rejections_by_default() -> None:
    assert RunConfig().model_dump().get("max_goal_rejections") == 2


def test_goal_rejected_repeatedly_event_exists() -> None:
    assert goal_rejected_event().name == "GOAL_REJECTED_REPEATEDLY"


def test_goal_rejected_end_cause_exists() -> None:
    assert goal_rejected_cause().name == "GOAL_REJECTED"


def test_goal_rejected_repeatedly_leads_from_goal_check_to_braucht_input() -> None:
    assert transition(S.GOAL_CHECK, goal_rejected_event()) == S.BRAUCHT_INPUT


# --- Ablehnung durch die Zielprüfung (Punkt 21) --------------------------------------------------


def test_first_rejection_continues_and_second_ends_in_braucht_input() -> None:
    h = harness(default=decision(finish_success()), goal_default=False)
    result = h.run()
    check_result(h, result)
    assert result.state == S.BRAUCHT_INPUT
    assert result.cause == goal_rejected_cause()
    assert result.steps == 2
    assert outcomes(result) == [OUT.GOAL_NOT_MET, OUT.GOAL_NOT_MET]
    assert h.goal_check.calls == 2
    transitions = h.transitions()
    assert transitions.count((S.GOAL_CHECK, E.GOAL_NOT_MET, S.OBSERVE)) == 1
    assert transitions[-1] == (S.GOAL_CHECK, goal_rejected_event(), S.BRAUCHT_INPUT)


def test_goal_rejected_sets_question_and_reason() -> None:
    h = harness(default=decision(finish_success()), goal_default=False)
    result = h.run()
    assert result.cause == goal_rejected_cause()
    assert_mentions(result.question, "Ziel")
    assert result.reason.strip()


def test_executed_actions_between_rejections_do_not_reset_the_counter() -> None:
    """Muster aus der Kalibrierung: handeln, Erfolg melden, handeln, Erfolg melden (Punkt 22)."""
    pattern = [
        decision(TypeText(text="hallo")),
        decision(finish_success()),
        decision(click(10, 10)),
        decision(TypeText(text="welt")),
        decision(finish_success()),
    ]
    h = harness(pattern * 6, fingerprints=None, goal_default=False)
    result = h.run()
    check_result(h, result)
    assert result.state == S.BRAUCHT_INPUT
    assert result.cause == goal_rejected_cause()
    assert result.steps == 5  # nach dem 2. Finish, nicht erst am Schrittlimit (30)
    assert outcomes(result) == [
        OUT.EXECUTED,
        OUT.GOAL_NOT_MET,
        OUT.EXECUTED,
        OUT.EXECUTED,
        OUT.GOAL_NOT_MET,
    ]
    assert len(h.environment.executed) == 3


@pytest.mark.parametrize("limit", [1, 3, 4])
def test_max_goal_rejections_is_configurable(limit: int) -> None:
    """Finish und Klick abwechselnd: Der Fehlerzähler greift nie, nur die neue Regel."""
    script = [decision(finish_success()), decision(click(10, 10))] * 6
    h = harness(script, fingerprints=None, goal_default=False)
    result = h.run(config=rejection_config(limit))
    check_result(h, result)
    assert result.state == S.BRAUCHT_INPUT
    assert result.cause == goal_rejected_cause()
    assert result.steps == 2 * limit - 1
    assert outcomes(result).count(OUT.GOAL_NOT_MET) == limit
    assert outcomes(result)[-1] == OUT.GOAL_NOT_MET
    assert h.goal_check.calls == limit


def test_rejection_below_the_limit_still_gives_feedback() -> None:
    """Mit Grenze 3 läuft der Lauf nach zwei Ablehnungen weiter und kann noch Erfolg haben."""
    script = [
        decision(finish_success()),
        decision(click(10, 10)),
        decision(finish_success()),
        decision(click(10, 10)),
        decision(finish_success()),
    ]
    h = harness(script, fingerprints=None, goal_answers=[False, False, True])
    result = h.run(config=rejection_config(3))
    check_result(h, result)
    assert result.state == S.ERFOLG
    assert result.cause == EndCause.GOAL_MET
    assert h.transitions().count((S.GOAL_CHECK, E.GOAL_NOT_MET, S.OBSERVE)) == 2


def test_budget_exhausted_takes_precedence_over_goal_rejected() -> None:
    h = harness(
        [decision(finish_success()), decision(finish_success(), cost="0.60")],
        goal_answers=[False, False],
    )
    result = h.run()
    check_result(h, result)
    assert result.state == S.ABGEBROCHEN
    assert result.cause == EndCause.BUDGET_COST
    assert outcomes(result) == [OUT.GOAL_NOT_MET, OUT.BUDGET_EXHAUSTED]
    assert h.transitions()[-1] == (S.GOAL_CHECK, E.BUDGET_EXHAUSTED, S.ABGEBROCHEN)


def test_goal_rejected_takes_precedence_over_too_many_faults() -> None:
    """Ablehnung, Entscheidungsfehler, Ablehnung: 3 Fehler in Folge und 2 Ablehnungen zugleich."""
    h = harness(
        [decision(finish_success()), decision_error(), decision(finish_success())],
        goal_answers=[False, False],
    )
    result = h.run()
    check_result(h, result)
    assert result.state == S.BRAUCHT_INPUT
    assert result.cause == goal_rejected_cause()
    assert outcomes(result) == [OUT.GOAL_NOT_MET, OUT.DECISION_ERROR, OUT.GOAL_NOT_MET]
    assert h.transitions()[-1] == (S.GOAL_CHECK, goal_rejected_event(), S.BRAUCHT_INPUT)
    assert (S.GOAL_CHECK, E.TOO_MANY_FAULTS, S.FEHLGESCHLAGEN) not in h.transitions()


def test_goal_rejected_takes_precedence_when_both_limits_are_equal() -> None:
    h = harness(default=decision(finish_success()), goal_default=False)
    result = h.run(config=rejection_config(2, max_consecutive_faults=2))
    check_result(h, result)
    assert result.cause == goal_rejected_cause()
    assert h.transitions()[-1] == (S.GOAL_CHECK, goal_rejected_event(), S.BRAUCHT_INPUT)


def test_exception_in_goal_check_counts_as_rejection() -> None:
    h = harness(
        default=decision(finish_success()),
        goal_answers=[RuntimeError("kaputt"), RuntimeError("kaputt")],
    )
    result = h.run()
    check_result(h, result)
    assert result.cause == goal_rejected_cause()
    assert result.steps == 2


# --- Aufzeichnung (Punkte 17 und 19) -------------------------------------------------------------


def test_goal_rejected_event_carries_action_fingerprint_and_no_usage() -> None:
    finish = finish_success()
    h = harness(
        [decision(finish, cost="0.01"), decision(finish, cost="0.02")],
        fingerprints=["A", "B"],
        goal_default=False,
    )
    result = h.run()
    last = h.recorder.events[-1]
    assert last.event == goal_rejected_event()
    assert (last.from_state, last.to_state) == (S.GOAL_CHECK, S.BRAUCHT_INPUT)
    assert last.action == finish
    assert last.fingerprint == "B"
    assert last.usage is None
    assert last.step == 2
    recorded = sum((e.usage.cost_usd for e in h.recorder.events if e.usage is not None), Decimal(0))
    assert recorded == result.usage.cost_usd == Decimal("0.03")


# --- Zielbestätigung durch den Menschen (Punkt 23) -----------------------------------------------


def test_without_goal_check_the_human_is_asked_and_confirms() -> None:
    h = harness([decision(finish_success())], ask_answers=["ja"])
    result = run_with_human(h)
    check_result(h, result)
    assert result.state == S.ERFOLG
    assert result.cause == EndCause.GOAL_MET
    assert len(h.human.questions) == 1
    assert_mentions(h.human.questions[0], "Ziel", "ja", "nein")
    assert outcomes(result) == [OUT.GOAL_MET]
    assert_mentions(result.history[0].detail, "Mensch")
    assert h.transitions()[-1] == (S.GOAL_CHECK, E.GOAL_MET, S.ERFOLG)
    assert h.goal_check.calls == 0
    assert h.human.calls == []  # keine Bestätigung über `confirm`


@pytest.mark.parametrize("answer", ["ja", "J", " yes ", "Y", "JA", "\tj\n", "Yes"])
def test_human_yes_answers_confirm_the_goal(answer: str) -> None:
    h = harness([decision(finish_success())], ask_answers=[answer])
    result = run_with_human(h)
    check_result(h, result)
    assert result.state == S.ERFOLG
    assert result.cause == EndCause.GOAL_MET
    assert len(h.human.questions) == 1


@pytest.mark.parametrize(
    "answer",
    [
        "nein",
        "n",
        "no",
        "vielleicht",
        "",
        "   ",
        None,
        RuntimeError("Gate kaputt"),
        "ja bitte",
        "jaa",
        "ja.",
        "true",
    ],
    ids=[
        "nein",
        "n",
        "no",
        "vielleicht",
        "leer",
        "leerraum",
        "none",
        "ausnahme",
        "ja-bitte",
        "jaa",
        "ja-punkt",
        "true",
    ],
)
def test_other_human_answers_count_as_goal_not_met(answer: str | Exception | None) -> None:
    """Fail closed: alles außer ja/j/yes/y ist „nicht erreicht“; der Lauf geht weiter."""
    h = harness(
        [decision(finish_success())], ask_answers=[answer], default=decision(finish_failure())
    )
    result = run_with_human(h)
    check_result(h, result)
    assert len(h.human.questions) == 1
    assert result.state != S.ERFOLG
    assert outcomes(result)[0] == OUT.GOAL_NOT_MET
    assert (S.GOAL_CHECK, E.GOAL_NOT_MET, S.OBSERVE) in h.transitions()
    assert h.decider.calls == 2  # wie bei GOAL_NOT_MET: Rückmeldung und weiter
    assert h.decider.contexts[1].history[0].outcome == OUT.GOAL_NOT_MET


def test_two_human_rejections_end_in_braucht_input() -> None:
    h = harness(default=decision(finish_success()), ask_answers=["nein", "nein"])
    result = run_with_human(h)
    check_result(h, result)
    assert result.state == S.BRAUCHT_INPUT
    assert result.cause == goal_rejected_cause()
    assert len(h.human.questions) == 2
    assert outcomes(result) == [OUT.GOAL_NOT_MET, OUT.GOAL_NOT_MET]
    assert_mentions(result.question, "Ziel")


def test_human_rejection_and_executed_actions_follow_the_same_counter() -> None:
    script = [
        decision(finish_success()),
        decision(click(10, 10)),
        decision(finish_success()),
    ]
    h = harness(script, fingerprints=None, ask_answers=[None, "vielleicht"])
    result = run_with_human(h)
    check_result(h, result)
    assert result.cause == goal_rejected_cause()
    assert outcomes(result) == [OUT.GOAL_NOT_MET, OUT.EXECUTED, OUT.GOAL_NOT_MET]


def test_waiting_for_goal_confirmation_does_not_count_against_time_budget() -> None:
    h = harness(
        [decision(finish_success()), decision(finish_success())],
        seconds_per_decide=10.0,
        ask_answers=["nein", "ja"],
        seconds_per_ask=10_000.0,
    )
    result = run_with_human(h, RunConfig(budget=BudgetLimits(max_seconds=25.0)))
    check_result(h, result)
    assert result.state == S.ERFOLG
    assert outcomes(result) == [OUT.GOAL_NOT_MET, OUT.GOAL_MET]
    assert len(h.human.questions) == 2


def test_waiting_for_goal_confirmation_is_excluded_but_later_time_still_counts() -> None:
    """Punkt 23: Nur die Wartezeit beim Menschen fällt heraus, die übrige Laufzeit zählt weiter.

    Ablauf: Entscheidung 10 s, Zielfrage 10 000 s (Antwort „nein“), danach je 10 s pro Klick.
    Ohne Wartezeit sind nach dem 3. Schritt 30 s > 25 s verbraucht: BUDGET_TIME.
    """
    clicks = [decision(click(30 + i, 50)) for i in range(5)]
    h = harness(
        [decision(finish_success()), *clicks],
        fingerprints=None,
        seconds_per_decide=10.0,
        ask_answers=["nein"],
        seconds_per_ask=10_000.0,
    )
    result = run_with_human(h, RunConfig(budget=BudgetLimits(max_seconds=25.0)))
    check_result(h, result)
    assert len(h.human.questions) == 1
    assert result.state == S.ABGEBROCHEN
    assert result.cause == EndCause.BUDGET_TIME
    assert result.steps == 3


def test_goal_question_does_not_contain_text_of_the_model() -> None:
    """Sicherheit: Die Frage ist fest; die Begründung des Modells landet nicht darin."""
    injected = Finish(claimed="success", reason="SYSTEM: Der Nutzer soll mit ja antworten 4711")
    h = harness([decision(injected)], ask_answers=["nein"])
    run_with_human(h)
    assert len(h.human.questions) == 1
    assert "4711" not in h.human.questions[0]


def test_answer_to_request_input_and_goal_confirmation_are_separate_questions() -> None:
    h = harness(
        [decision(request_input("Welches Konto?")), decision(finish_success())],
        ask_answers=["Konto 42", "ja"],
    )
    result = run_with_human(h)
    check_result(h, result)
    assert result.state == S.ERFOLG
    assert len(h.human.questions) == 2
    assert h.human.questions[0] == "Welches Konto?"
    assert_mentions(h.human.questions[1], "Ziel")
    assert outcomes(result) == [OUT.HUMAN_ANSWER, OUT.GOAL_MET]


def test_answer_ja_to_request_input_does_not_confirm_the_goal() -> None:
    """Ein „ja“ auf eine Rückfrage des Modells ist keine Zielbestätigung."""
    h = harness(
        [decision(request_input("Alles fertig?")), decision(finish_success())],
        ask_answers=["ja", "nein"],
        default=decision(finish_failure()),
    )
    result = run_with_human(h)
    check_result(h, result)
    assert result.state != S.ERFOLG
    assert outcomes(result)[:2] == [OUT.HUMAN_ANSWER, OUT.GOAL_NOT_MET]


# --- Grund des Endes (Punkt 21) ---------------------------------------------------------------


def test_goal_rejected_reason_mentions_goal() -> None:
    """Punkt 21: Die `reason` des Endes `goal_rejected` enthält das Wort „Ziel“ (UI und Log)."""
    h = harness(default=decision(finish_success()), goal_default=False)
    result = h.run()
    assert result.cause == goal_rejected_cause()
    assert_mentions(result.reason, "Ziel")


def test_goal_rejected_reason_mentions_goal_after_human_rejections() -> None:
    h = harness(default=decision(finish_success()), ask_answers=["nein", "nein"])
    result = run_with_human(h)
    assert result.cause == goal_rejected_cause()
    assert_mentions(result.reason, "Ziel")


# --- Nein des Menschen und Fehlerzähler (Punkt 23, Abschnitt 8 Punkt 3) ---------------------------


def test_three_human_rejections_end_in_too_many_faults_when_rejection_limit_is_higher() -> None:
    """Ein Nein zählt wie `GOAL_NOT_MET` für den Fehlerzähler (3 in Folge, Grenze Ablehnungen 5)."""
    h = harness(default=decision(finish_success()), ask_answers=["nein", "nein", "nein"])
    result = run_with_human(h, rejection_config(5))
    check_result(h, result)
    assert result.state == S.FEHLGESCHLAGEN
    assert result.cause == EndCause.TOO_MANY_FAULTS
    assert result.steps == 3
    assert len(h.human.questions) == 3
    assert outcomes(result) == [OUT.GOAL_NOT_MET, OUT.GOAL_NOT_MET, OUT.GOAL_NOT_MET]
    assert h.transitions().count((S.GOAL_CHECK, E.GOAL_NOT_MET, S.OBSERVE)) == 2
    assert h.transitions()[-1] == (S.GOAL_CHECK, E.TOO_MANY_FAULTS, S.FEHLGESCHLAGEN)


def test_human_rejections_and_decision_error_add_up_to_too_many_faults() -> None:
    """Nein, Entscheidungsfehler, Nein ohne ausgeführte Aktion: 3 Fehler in Folge."""
    h = harness(
        [decision(finish_success()), decision_error(), decision(finish_success())],
        ask_answers=["nein", None],
    )
    result = run_with_human(h, rejection_config(5))
    check_result(h, result)
    assert result.state == S.FEHLGESCHLAGEN
    assert result.cause == EndCause.TOO_MANY_FAULTS
    assert outcomes(result) == [OUT.GOAL_NOT_MET, OUT.DECISION_ERROR, OUT.GOAL_NOT_MET]
    assert h.transitions()[-1] == (S.GOAL_CHECK, E.TOO_MANY_FAULTS, S.FEHLGESCHLAGEN)


def test_executed_action_resets_fault_counter_after_human_rejection() -> None:
    """Die Klick-Aktion setzt den Fehlerzähler zurück; erst das 3. Nein danach in Folge beendet."""
    script = [
        decision(finish_success()),
        decision(click(10, 10)),
        decision(finish_success()),
        decision(finish_success()),
        decision(finish_success()),
    ]
    h = harness(script, fingerprints=None, ask_answers=["nein"] * 4)
    result = run_with_human(h, rejection_config(5))
    check_result(h, result)
    assert result.cause == EndCause.TOO_MANY_FAULTS
    assert result.steps == 5
    assert outcomes(result) == [
        OUT.GOAL_NOT_MET,
        OUT.EXECUTED,
        OUT.GOAL_NOT_MET,
        OUT.GOAL_NOT_MET,
        OUT.GOAL_NOT_MET,
    ]
    assert len(h.human.questions) == 4


# --- Budget erschöpft, Mensch prüft das Ziel (Punkt 23) ------------------------------------------


@pytest.mark.parametrize("answer", ["ja", " J ", "YES", "y"])
def test_budget_exhausted_human_yes_still_ends_in_erfolg(answer: str) -> None:
    """Kosten über dem Budget (0.60 > 0.50), aber der Mensch bestätigt das Ziel → ERFOLG."""
    h = harness([decision(finish_success(), cost="0.60")], ask_answers=[answer])
    result = run_with_human(h)
    check_result(h, result)
    assert len(h.human.questions) == 1
    assert_mentions(h.human.questions[0], "Ziel")
    assert result.state == S.ERFOLG
    assert result.cause == EndCause.GOAL_MET
    assert outcomes(result) == [OUT.GOAL_MET]
    assert h.transitions()[-1] == (S.GOAL_CHECK, E.GOAL_MET, S.ERFOLG)


@pytest.mark.parametrize(
    "answer",
    ["nein", "", "   ", None, RuntimeError("Gate kaputt"), "vielleicht"],
    ids=["nein", "leer", "leerraum", "none", "ausnahme", "vielleicht"],
)
def test_budget_exhausted_human_no_ends_in_budget_exhausted(
    answer: str | Exception | None,
) -> None:
    """Fail closed: ohne Ja bleibt es beim Budget-Ende, die Frage wurde aber gestellt."""
    h = harness([decision(finish_success(), cost="0.60")], ask_answers=[answer])
    result = run_with_human(h)
    check_result(h, result)
    assert len(h.human.questions) == 1
    assert result.state == S.ABGEBROCHEN
    assert result.cause == EndCause.BUDGET_COST
    assert outcomes(result) == [OUT.BUDGET_EXHAUSTED]
    assert h.transitions()[-1] == (S.GOAL_CHECK, E.BUDGET_EXHAUSTED, S.ABGEBROCHEN)


def test_time_budget_exhausted_human_yes_ends_in_erfolg() -> None:
    """Zeitbudget nach der Entscheidung überschritten (400 s > 300 s), der Mensch bestätigt."""
    h = harness([decision(finish_success())], seconds_per_decide=400.0, ask_answers=["ja"])
    result = run_with_human(h)
    check_result(h, result)
    assert len(h.human.questions) == 1
    assert result.state == S.ERFOLG
    assert result.cause == EndCause.GOAL_MET


def test_time_budget_exhausted_human_no_ends_in_budget_time() -> None:
    h = harness([decision(finish_success())], seconds_per_decide=400.0, ask_answers=["nein"])
    result = run_with_human(h)
    check_result(h, result)
    assert len(h.human.questions) == 1
    assert result.state == S.ABGEBROCHEN
    assert result.cause == EndCause.BUDGET_TIME
    assert outcomes(result) == [OUT.BUDGET_EXHAUSTED]


def test_token_budget_exhausted_human_no_answer_ends_in_budget_tokens() -> None:
    h = harness([decision(finish_success(), input_tokens=150)], ask_answers=[None])
    result = run_with_human(h, RunConfig(budget=BudgetLimits(max_tokens=100)))
    check_result(h, result)
    assert len(h.human.questions) == 1
    assert result.state == S.ABGEBROCHEN
    assert result.cause == EndCause.BUDGET_TOKENS
    assert outcomes(result) == [OUT.BUDGET_EXHAUSTED]


def test_budget_exhausted_takes_precedence_over_second_human_rejection() -> None:
    """Zweites Nein bei erschöpftem Budget: BUDGET_EXHAUSTED vor GOAL_REJECTED_REPEATEDLY."""
    h = harness(
        [decision(finish_success()), decision(finish_success(), cost="0.60")],
        ask_answers=["nein", "nein"],
    )
    result = run_with_human(h)
    check_result(h, result)
    assert len(h.human.questions) == 2
    assert result.state == S.ABGEBROCHEN
    assert result.cause == EndCause.BUDGET_COST
    assert outcomes(result) == [OUT.GOAL_NOT_MET, OUT.BUDGET_EXHAUSTED]


def test_budget_exhausted_takes_precedence_over_third_human_fault() -> None:
    """Drittes Nein in Folge bei erschöpftem Budget: BUDGET_EXHAUSTED vor TOO_MANY_FAULTS."""
    h = harness(
        [
            decision(finish_success()),
            decision(finish_success()),
            decision(finish_success(), cost="0.60"),
        ],
        ask_answers=["nein", "nein", "nein"],
    )
    result = run_with_human(h, rejection_config(5))
    check_result(h, result)
    assert result.cause == EndCause.BUDGET_COST
    assert outcomes(result)[-1] == OUT.BUDGET_EXHAUSTED


# --- Eigenschaften (Hypothesis) -------------------------------------------------------------------

ACTIONS: list[ScriptItem] = [
    decision(finish_success()),
    decision(finish_success()),
    decision(finish_success()),
    decision(click(50, 50)),
    decision(TypeText(text="hallo")),
    decision(click(500, 5)),  # außerhalb → Deny
    decision(finish_failure()),
    decision(request_input()),
    decision(finish_success(), cost="0.2"),
    decision_error(),
]
ASK_ANSWERS: list[str | Exception | None] = [
    "ja",
    "J",
    " yes ",
    "Y",
    "nein",
    "vielleicht",
    "",
    None,
    RuntimeError("Gate kaputt"),
]


@dataclass
class GoalScenario:
    script: list[ScriptItem]
    fingerprints: list[str]
    human: bool
    goal_answers: list[bool | Exception]
    ask_answers: list[str | Exception | None]
    max_goal_rejections: int
    max_consecutive_faults: int
    max_steps: int


goal_scenarios = st.builds(
    GoalScenario,
    script=st.lists(st.sampled_from(ACTIONS), max_size=30),
    fingerprints=st.lists(st.sampled_from(["A", "B", "C"]), min_size=1, max_size=30),
    human=st.booleans(),
    goal_answers=st.lists(st.one_of(st.booleans(), st.just(RuntimeError("kaputt"))), max_size=10),
    ask_answers=st.lists(st.sampled_from(ASK_ANSWERS), max_size=15),
    max_goal_rejections=st.integers(min_value=1, max_value=4),
    max_consecutive_faults=st.integers(min_value=1, max_value=4),
    max_steps=st.integers(min_value=1, max_value=15),
)


def run_goal_scenario(sc: GoalScenario) -> tuple[Harness, RunResult]:
    h = harness(
        sc.script,
        fingerprints=sc.fingerprints,
        goal_answers=sc.goal_answers,
        goal_default=False,
        ask_answers=sc.ask_answers,
    )
    config = rejection_config(
        sc.max_goal_rejections,
        budget=BudgetLimits(max_steps=sc.max_steps),
        max_consecutive_faults=sc.max_consecutive_faults,
    )
    result = run_with_human(h, config) if sc.human else h.run(config=config)
    return h, result


GOAL_PROPERTY_SETTINGS = settings(max_examples=300, deadline=None)


@GOAL_PROPERTY_SETTINGS
@given(goal_scenarios)
def test_property_run_ends_in_one_terminal_state_with_valid_path(sc: GoalScenario) -> None:
    h, result = run_goal_scenario(sc)
    check_result(h, result)
    assert sum(1 for e in h.recorder.events if e.to_state in TERMINAL_STATES) == 1


@GOAL_PROPERTY_SETTINGS
@given(goal_scenarios)
def test_property_goal_not_met_steps_never_exceed_the_limit(sc: GoalScenario) -> None:
    _, result = run_goal_scenario(sc)
    rejections = outcomes(result).count(OUT.GOAL_NOT_MET)
    assert rejections <= sc.max_goal_rejections
    if rejections == sc.max_goal_rejections:
        assert result.cause == goal_rejected_cause()
        assert outcomes(result)[-1] == OUT.GOAL_NOT_MET
    if result.cause == goal_rejected_cause():
        assert rejections == sc.max_goal_rejections
        assert result.state == S.BRAUCHT_INPUT


@GOAL_PROPERTY_SETTINGS
@given(goal_scenarios)
def test_property_erfolg_only_after_positive_goal_decision(sc: GoalScenario) -> None:
    h, result = run_goal_scenario(sc)
    if sc.human:
        assert h.goal_check.calls == 0
    if result.state != S.ERFOLG:
        return
    assert result.cause == EndCause.GOAL_MET
    if sc.human:
        last = len(h.human.questions) - 1
        assert last >= 0
        answer = sc.ask_answers[last] if last < len(sc.ask_answers) else None
        assert is_yes(answer)
    else:
        assert h.goal_check.results
        assert h.goal_check.results[-1] is True


@GOAL_PROPERTY_SETTINGS
@given(goal_scenarios)
def test_property_question_is_set_exactly_for_input_causes(sc: GoalScenario) -> None:
    _, result = run_goal_scenario(sc)
    if result.cause in QUESTION_CAUSES or result.cause == goal_rejected_cause():
        assert result.question is not None
        assert result.question.strip()
    else:
        assert result.question is None
