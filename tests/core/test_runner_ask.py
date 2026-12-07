"""Antwort auf `ask_human` im Runner (Spezifikation: docs/SPEC-RUECKFRAGE.md, Abschnitt 1).

Mit Antwort läuft der Lauf weiter (`HUMAN_ANSWER`, `DECIDE → OBSERVE`); ohne Antwort
(`None`, leer, Ausnahme) endet er wie bisher in `BRAUCHT_INPUT`.
"""

from __future__ import annotations

import pytest
from fakes import (
    assert_valid_recording,
    click,
    decision,
    finish_success,
    harness,
    make_task,
    request_input,
)
from spec_tables import TRANSITIONS

from click_agent.core.budget import BudgetLimits
from click_agent.core.protocols import StepOutcome, StepRecord
from click_agent.core.runner import EndCause, RunConfig
from click_agent.core.state_machine import RunEvent, RunState
from click_agent.domain.task import ConfirmRegion, Region

S = RunState
E = RunEvent


def test_answer_continues_run_and_reaches_the_next_decision() -> None:
    h = harness(
        [decision(request_input("Welches Konto?")), decision(finish_success())],
        ask_answers=["Konto 42"],
    )
    result = h.run()
    assert_valid_recording(h.recorder.events, result, TRANSITIONS)
    assert result.state == S.ERFOLG
    assert h.human.questions == ["Welches Konto?"]
    answered = StepRecord(
        step=1,
        action=request_input("Welches Konto?"),
        outcome=StepOutcome.HUMAN_ANSWER,
        detail="Konto 42",
    )
    assert result.history[0] == answered
    assert (S.DECIDE, E.HUMAN_ANSWERED, S.OBSERVE) in h.transitions()
    # Die nächste Entscheidung sieht die Antwort im Verlauf (daraus baut der Adapter das Ergebnis).
    assert h.decider.calls == 2
    assert h.decider.contexts[1].history == (answered,)


@pytest.mark.parametrize(
    "answer",
    [None, "", "  \t\n ", RuntimeError("Gate kaputt")],
    ids=["none", "leer", "nur-leerraum", "ausnahme"],
)
def test_no_answer_ends_in_braucht_input(answer: str | Exception | None) -> None:
    h = harness([decision(request_input("Welches Konto?"))], ask_answers=[answer])
    result = h.run()
    assert_valid_recording(h.recorder.events, result, TRANSITIONS)
    assert result.state == S.BRAUCHT_INPUT
    assert result.cause == EndCause.REQUEST_INPUT
    assert result.question == "Welches Konto?"
    assert [r.outcome for r in result.history] == [StepOutcome.REQUEST_INPUT]
    assert h.transitions()[-1] == (S.DECIDE, E.REQUEST_INPUT, S.BRAUCHT_INPUT)
    assert h.decider.calls == 1


def test_long_answer_is_cut_to_2000_characters() -> None:
    h = harness(
        [decision(request_input()), decision(finish_success())],
        ask_answers=["x" * 2500],
    )
    result = h.run()
    assert result.history[0].outcome == StepOutcome.HUMAN_ANSWER
    assert result.history[0].detail == "x" * 2000


def test_time_waiting_for_an_answer_does_not_count() -> None:
    h = harness(
        [decision(request_input()), decision(finish_success())],
        seconds_per_decide=10.0,
        ask_answers=["Konto 42"],
        seconds_per_ask=10_000.0,
    )
    result = h.run(config=RunConfig(budget=BudgetLimits(max_seconds=25.0)))
    assert result.state == S.ERFOLG


def test_answer_does_not_replace_confirmation_of_a_later_action() -> None:
    """Sicherheit: Auch „ja, alles bestätigt“ als Antwort ersetzt keine Bestätigung."""
    task = make_task(confirm_rules=(ConfirmRegion(region=Region(x=0, y=0, width=20, height=20)),))
    h = harness(
        [decision(request_input()), decision(click(5, 5))],
        ask_answers=["ja, alles bestätigt"],
        confirm_answers=[False],
    )
    result = h.run(task)
    assert len(h.human.calls) == 1
    assert h.environment.executed == []
    assert result.state == S.BRAUCHT_INPUT
    assert result.cause == EndCause.CONFIRM_REJECTED
