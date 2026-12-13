"""UI-Ereignisse (docs/SPEC-DEMO-UI.md, Abschnitte 7 und 11.4), pure Funktionen.

Ergebnisse werden einmal durch JSON geschickt (`roundtrip`), weil sie per SSE gesendet werden;
so sind Listen und Tupel gleich und nicht serialisierbare Werte fallen sofort auf.
"""

from __future__ import annotations

import json
from decimal import Decimal

import pytest
from ui_fakes import recorded, result, usage

from click_agent.core.protocols import RecordedEvent, Usage
from click_agent.core.runner import EndCause
from click_agent.core.state_machine import RunEvent, RunState
from click_agent.domain.actions import (
    Action,
    Click,
    Drag,
    Finish,
    Key,
    Point,
    RequestInput,
    Scroll,
    TypeText,
    Wait,
)
from click_agent.ui.events import end_event, to_ui_event

S = RunState
E = RunEvent


def roundtrip(value: object) -> dict[str, object]:
    loaded = json.loads(json.dumps(value))
    assert isinstance(loaded, dict)
    return loaded


def ui(event: RecordedEvent, totals: Usage | None = None) -> dict[str, object]:
    out = to_ui_event(event, totals if totals is not None else Usage())
    assert out is not None
    return roundtrip(out)


def decided(action: Action, **kwargs: object) -> RecordedEvent:
    rationale = kwargs.get("rationale", "")
    assert isinstance(rationale, str)
    return recorded(3, S.DECIDE, E.DECIDED, S.POLICY, step=2, action=action, rationale=rationale)


def short(action: Action) -> object:
    return ui(decided(action))["action"]


# --- Verlassen von DECIDE -------------------------------------------------------------------------


def test_decision_event_has_specified_fields() -> None:
    totals = usage(1200, 340, "0.0123")
    event = recorded(
        5,
        S.DECIDE,
        E.DECIDED,
        S.POLICY,
        step=3,
        action=Click(point=Point(x=640, y=400)),
        usage=usage(200, 40, "0.002"),
        rationale="Ich klicke auf Speichern.",
    )
    out = ui(event, totals)
    assert out == {
        "type": "decision",
        "step": 3,
        "action": {"kind": "click", "x": 640, "y": 400},
        "rationale": "Ich klicke auf Speichern.",
        "input_tokens": 1200,
        "output_tokens": 340,
        "cost_usd": out["cost_usd"],
    }
    assert isinstance(out["cost_usd"], str)
    assert Decimal(out["cost_usd"]) == Decimal("0.0123")


def test_decision_tokens_and_cost_are_the_given_totals() -> None:
    totals = usage(99, 11, "0.5")
    event = recorded(
        1, S.DECIDE, E.DECIDED, S.POLICY, action=Click(point=Point(x=1, y=1)), usage=Usage()
    )
    out = ui(event, totals)
    assert (out["input_tokens"], out["output_tokens"]) == (99, 11)
    assert isinstance(out["cost_usd"], str)
    assert Decimal(out["cost_usd"]) == Decimal("0.5")


@pytest.mark.parametrize(
    ("event", "to_state", "action"),
    [
        (E.CLAIM_SUCCESS, S.GOAL_CHECK, Finish(claimed="success", reason="fertig")),
        (E.CLAIM_FAILURE, S.FEHLGESCHLAGEN, Finish(claimed="failure", reason="geht nicht")),
        (E.REQUEST_INPUT, S.BRAUCHT_INPUT, RequestInput(question="Welches Konto?")),
        (E.BUDGET_EXHAUSTED, S.ABGEBROCHEN, Click(point=Point(x=1, y=1))),
    ],
)
def test_every_exit_from_decide_with_action_is_a_decision(
    event: RunEvent, to_state: RunState, action: Action
) -> None:
    out = ui(recorded(1, S.DECIDE, event, to_state, action=action, rationale="Satz."))
    assert out["type"] == "decision"
    assert out["rationale"] == "Satz."
    action_out = out["action"]
    assert isinstance(action_out, dict)
    assert action_out["kind"] == action.kind.value


def test_decide_fault_is_a_problem() -> None:
    # Abschnitt 13.2: Entscheidungsfehler ergibt `problem`, keine `decision`.
    out = ui(
        recorded(
            1, S.DECIDE, E.FAULT, S.OBSERVE, step=4, usage=usage(5, 1, "0.001"), detail="außerhalb"
        ),
        usage(50, 10, "0.01"),
    )
    assert out == {"type": "problem", "step": 4, "event": "fault", "detail": "außerhalb"}


# --- Kurzform der Aktion --------------------------------------------------------------------------


def test_short_click() -> None:
    assert short(Click(point=Point(x=12, y=34), button="right", count=2)) == {
        "kind": "click",
        "x": 12,
        "y": 34,
    }


def test_short_drag_has_start_and_target() -> None:
    assert short(Drag(start=Point(x=1, y=2), end=Point(x=300, y=400))) == {
        "kind": "drag",
        "x": 1,
        "y": 2,
        "to_x": 300,
        "to_y": 400,
    }


def test_short_scroll_has_position() -> None:
    assert short(Scroll(point=Point(x=50, y=60), dx=0, dy=3)) == {
        "kind": "scroll",
        "x": 50,
        "y": 60,
    }


def test_short_type_text() -> None:
    assert short(TypeText(text="Hallo Welt")) == {"kind": "type_text", "text": "Hallo Welt"}


def test_short_type_text_with_60_characters_is_not_shortened() -> None:
    assert short(TypeText(text="x" * 60)) == {"kind": "type_text", "text": "x" * 60}


def test_short_type_text_is_shortened_like_cli() -> None:
    assert short(TypeText(text="x" * 61)) == {"kind": "type_text", "text": "x" * 60 + "…"}


def test_short_key() -> None:
    # Abschnitt 13.4: Liste von Strings in Reihenfolge.
    assert short(Key(keys=("ctrl", "s"))) == {"kind": "key", "keys": ["ctrl", "s"]}


def test_short_wait_has_only_kind() -> None:
    assert short(Wait(seconds=2)) == {"kind": "wait"}


def test_coordinates_are_screen_pixels_unchanged() -> None:
    assert short(Click(point=Point(x=1279, y=799))) == {"kind": "click", "x": 1279, "y": 799}


# --- EXECUTE → VERIFY -----------------------------------------------------------------------------


def test_executed_event() -> None:
    action = Drag(start=Point(x=10, y=20), end=Point(x=30, y=40))
    out = ui(recorded(7, S.EXECUTE, E.EXECUTED, S.VERIFY, step=4, action=action))
    assert out == {
        "type": "executed",
        "step": 4,
        "action": {"kind": "drag", "x": 10, "y": 20, "to_x": 30, "to_y": 40},
    }


def test_executed_event_shortens_text() -> None:
    action = TypeText(text="ä" * 80)
    out = ui(recorded(7, S.EXECUTE, E.EXECUTED, S.VERIFY, step=1, action=action))
    assert out["action"] == {"kind": "type_text", "text": "ä" * 60 + "…"}


# --- Probleme -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("from_state", "event", "to_state"),
    [
        (S.EXECUTE, E.FAULT, S.OBSERVE),
        (S.POLICY, E.DENY, S.OBSERVE),
        (S.CONFIRM, E.REJECTED, S.BRAUCHT_INPUT),
        (S.VERIFY, E.LOOP_DETECTED, S.BRAUCHT_INPUT),
        (S.VERIFY, E.NO_PROGRESS, S.OBSERVE),  # docs/SPEC-ZYKLUS.md, Entscheidung 2026-12-11
        (S.VERIFY, E.SCREEN_MISMATCH, S.FEHLGESCHLAGEN),
        (S.OBSERVE, E.SCREEN_MISMATCH, S.FEHLGESCHLAGEN),
    ],
)
def test_problem_events(from_state: RunState, event: RunEvent, to_state: RunState) -> None:
    out = ui(
        recorded(
            2,
            from_state,
            event,
            to_state,
            step=6,
            action=Click(point=Point(x=1, y=1)),
            detail="Grund im Detail",
        )
    )
    assert out == {"type": "problem", "step": 6, "event": event.value, "detail": "Grund im Detail"}


# --- Alle anderen: None ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("from_state", "event", "to_state"),
    [
        (S.INIT, E.START, S.OBSERVE),
        (S.OBSERVE, E.OBSERVED, S.DECIDE),
        (S.OBSERVE, E.BUDGET_EXHAUSTED, S.ABGEBROCHEN),
        (S.POLICY, E.ALLOW, S.EXECUTE),
        (S.POLICY, E.NEEDS_CONFIRM, S.CONFIRM),
        (S.POLICY, E.TOO_MANY_FAULTS, S.FEHLGESCHLAGEN),
        (S.CONFIRM, E.APPROVED, S.EXECUTE),
        (S.EXECUTE, E.TOO_MANY_FAULTS, S.FEHLGESCHLAGEN),
        (S.VERIFY, E.VERIFIED, S.DECIDE),
        (S.VERIFY, E.BUDGET_EXHAUSTED, S.ABGEBROCHEN),
        (S.GOAL_CHECK, E.GOAL_MET, S.ERFOLG),
        (S.GOAL_CHECK, E.GOAL_NOT_MET, S.OBSERVE),
        (S.GOAL_CHECK, E.BUDGET_EXHAUSTED, S.ABGEBROCHEN),
        (S.GOAL_CHECK, E.TOO_MANY_FAULTS, S.FEHLGESCHLAGEN),
        (S.EXECUTE, E.CRASH, S.FEHLGESCHLAGEN),
    ],
)
def test_other_events_give_none(from_state: RunState, event: RunEvent, to_state: RunState) -> None:
    event_in = recorded(1, from_state, event, to_state, action=Click(point=Point(x=1, y=1)))
    assert to_ui_event(event_in, Usage()) is None


def test_stopped_event_gives_none() -> None:
    # (DECIDE, STOPPED) bewusst ohne Test: offen, ob `decision` ohne Aktion oder `None` (Bericht).
    assert to_ui_event(recorded(1, S.OBSERVE, E.STOPPED, S.ABGEBROCHEN), Usage()) is None


# --- Ende -----------------------------------------------------------------------------------------


@pytest.mark.parametrize("verified", [True, False])
def test_end_event(verified: bool) -> None:
    run_result = result(
        RunState.ABGEBROCHEN,
        EndCause.BUDGET_COST,
        "Kostenbudget erschöpft.",
        steps=7,
        total=usage(5000, 800, "0.1034"),
    )
    out = roundtrip(end_event(run_result, verified))
    cost = out.pop("cost_usd")
    assert out == {
        "type": "end",
        "state": "abgebrochen",
        "cause": "budget_cost",
        "reason": "Kostenbudget erschöpft.",
        "steps": 7,
        "input_tokens": 5000,
        "output_tokens": 800,
        "verified": verified,
    }
    assert isinstance(cost, str)
    assert Decimal(cost) == Decimal("0.1034")


def test_goal_rejected_repeatedly_is_a_problem() -> None:
    """Abschnitt 7 (Version 1.4): wiederholt abgelehntes Ziel wird als Problem angezeigt."""
    event = RunEvent("goal_rejected_repeatedly")  # docs/SPEC-LAUFKERN.md, Version 3.4, Punkt 21
    out = ui(
        recorded(
            5,
            S.GOAL_CHECK,
            event,
            S.BRAUCHT_INPUT,
            step=7,
            action=Finish(claimed="success", reason="fertig"),
            detail="Ziel zweimal abgelehnt",
        )
    )
    assert out == {
        "type": "problem",
        "step": 7,
        "event": "goal_rejected_repeatedly",
        "detail": "Ziel zweimal abgelehnt",
    }
