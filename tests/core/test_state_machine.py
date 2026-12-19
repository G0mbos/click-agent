"""Tests für `click_agent.core.state_machine` (Spezifikation: docs/SPEC-LAUFKERN.md, Abschnitt 8).

Die erlaubten Übergänge stehen in `spec_tables.py` (aus der Spezifikation abgeschrieben). Jedes
Paar aus Zustand und Ereignis wird geprüft: erlaubte führen in den Zielzustand, alle anderen
werfen `InvalidTransition`.
"""

from __future__ import annotations

import itertools

import pytest
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, precondition, rule
from spec_tables import EXPECTED_TERMINAL_STATES, TRANSITIONS

from click_agent.core.state_machine import (
    TERMINAL_STATES,
    InvalidTransition,
    RunEvent,
    RunState,
    transition,
)

ALL_PAIRS = list(itertools.product(list(RunState), list(RunEvent)))
ALLOWED_PAIRS = sorted(TRANSITIONS)
FORBIDDEN_PAIRS = [pair for pair in ALL_PAIRS if pair not in TRANSITIONS]


def test_run_state_has_exactly_the_specified_values() -> None:
    assert {state.value for state in RunState} == {
        "init",
        "observe",
        "decide",
        "policy",
        "confirm",
        "execute",
        "verify",
        "goal_check",
        "erfolg",
        "braucht_input",
        "fehlgeschlagen",
        "abgebrochen",
    }
    for state in RunState:
        assert state.value == state.name.lower()


def test_run_event_has_exactly_the_specified_values() -> None:
    assert {event.value for event in RunEvent} == {
        "start",
        "observed",
        "budget_exhausted",
        "screen_mismatch",
        "decided",
        "request_input",
        "claim_success",
        "claim_failure",
        "fault",
        "too_many_faults",
        "allow",
        "needs_confirm",
        "deny",
        "approved",
        "rejected",
        "executed",
        "verified",
        "loop_detected",
        "goal_met",
        "goal_not_met",
        "crash",
        "stopped",  # docs/SPEC-DEMO-UI.md, Abschnitt 2
        "human_answered",  # docs/SPEC-RUECKFRAGE.md, Abschnitt 1
        "goal_rejected_repeatedly",  # docs/SPEC-LAUFKERN.md, Version 3.4, Punkt 21
        "no_progress",  # docs/SPEC-ZYKLUS.md, Abschnitt 5
        "forbidden_window",  # verbotene Fenster (Task.forbidden_windows)
    }
    for event in RunEvent:
        assert event.value == event.name.lower()


def test_terminal_states_are_the_four_end_states() -> None:
    assert frozenset(TERMINAL_STATES) == EXPECTED_TERMINAL_STATES


@pytest.mark.parametrize(("state", "event"), ALLOWED_PAIRS)
def test_listed_transition_leads_to_target(state: RunState, event: RunEvent) -> None:
    assert transition(state, event) == TRANSITIONS[(state, event)]


@pytest.mark.parametrize(("state", "event"), FORBIDDEN_PAIRS)
def test_unlisted_transition_raises(state: RunState, event: RunEvent) -> None:
    with pytest.raises(InvalidTransition):
        transition(state, event)


@pytest.mark.parametrize("state", sorted(EXPECTED_TERMINAL_STATES))
@pytest.mark.parametrize("event", list(RunEvent))
def test_no_transition_leaves_a_terminal_state(state: RunState, event: RunEvent) -> None:
    with pytest.raises(InvalidTransition):
        transition(state, event)


def test_crash_is_not_allowed_from_init() -> None:
    with pytest.raises(InvalidTransition):
        transition(RunState.INIT, RunEvent.CRASH)


@pytest.mark.parametrize(
    "state", [s for s in RunState if s not in EXPECTED_TERMINAL_STATES and s is not RunState.INIT]
)
def test_crash_from_every_running_state_fails(state: RunState) -> None:
    assert transition(state, RunEvent.CRASH) == RunState.FEHLGESCHLAGEN


def test_every_state_is_reachable_from_init() -> None:
    reached = {RunState.INIT}
    frontier = [RunState.INIT]
    while frontier:
        current = frontier.pop()
        for (src, _event), dst in TRANSITIONS.items():
            if src == current and dst not in reached:
                reached.add(dst)
                frontier.append(dst)
    assert reached == set(RunState)


class TransitionMachine(RuleBasedStateMachine):
    """Zufällige Folgen von Ereignissen: das Modell (Tabelle) und `transition` stimmen überein."""

    def __init__(self) -> None:
        super().__init__()
        self.state = RunState.INIT

    @rule(event=st.sampled_from(list(RunEvent)))
    def fire(self, event: RunEvent) -> None:
        expected = TRANSITIONS.get((self.state, event))
        if expected is None:
            with pytest.raises(InvalidTransition):
                transition(self.state, event)
        else:
            assert transition(self.state, event) == expected
            self.state = expected

    @precondition(lambda self: self.state in EXPECTED_TERMINAL_STATES)
    @rule()
    def restart(self) -> None:
        self.state = RunState.INIT

    @rule(state=st.sampled_from(list(RunState)))
    def jump(self, state: RunState) -> None:
        # Reine Funktion: Das Ergebnis hängt nur vom Paar ab, nicht von der Vorgeschichte.
        self.state = state


TestTransitionMachine = TransitionMachine.TestCase


def test_invalid_transition_message_names_state_and_event() -> None:
    # Schlüsselwort statt Wortlaut: die Meldung nennt Zustand und Ereignis (Nutzer 2026-12-06).
    with pytest.raises(InvalidTransition) as info:
        transition(RunState.ERFOLG, RunEvent.START)
    message = str(info.value)
    assert RunState.ERFOLG.value in message
    assert RunEvent.START.value in message
