"""Zustandsmaschine (Spezifikation: docs/SPEC-LAUFKERN.md, Abschnitt 8)."""

from __future__ import annotations

from enum import StrEnum


class RunState(StrEnum):
    INIT = "init"
    OBSERVE = "observe"
    DECIDE = "decide"
    POLICY = "policy"
    CONFIRM = "confirm"
    EXECUTE = "execute"
    VERIFY = "verify"
    GOAL_CHECK = "goal_check"
    ERFOLG = "erfolg"
    BRAUCHT_INPUT = "braucht_input"
    FEHLGESCHLAGEN = "fehlgeschlagen"
    ABGEBROCHEN = "abgebrochen"


class RunEvent(StrEnum):
    START = "start"
    OBSERVED = "observed"
    DECIDED = "decided"
    REQUEST_INPUT = "request_input"
    CLAIM_SUCCESS = "claim_success"
    CLAIM_FAILURE = "claim_failure"
    ALLOW = "allow"
    NEEDS_CONFIRM = "needs_confirm"
    DENY = "deny"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXECUTED = "executed"
    VERIFIED = "verified"
    GOAL_MET = "goal_met"
    GOAL_NOT_MET = "goal_not_met"
    FAULT = "fault"
    TOO_MANY_FAULTS = "too_many_faults"
    BUDGET_EXHAUSTED = "budget_exhausted"
    LOOP_DETECTED = "loop_detected"
    SCREEN_MISMATCH = "screen_mismatch"
    CRASH = "crash"
    STOPPED = "stopped"
    HUMAN_ANSWERED = "human_answered"
    GOAL_REJECTED_REPEATEDLY = "goal_rejected_repeatedly"
    NO_PROGRESS = "no_progress"  # docs/SPEC-ZYKLUS.md, Abschnitt 5
    FORBIDDEN_WINDOW = "forbidden_window"  # Task.forbidden_windows


TERMINAL_STATES: frozenset[RunState] = frozenset(
    {RunState.ERFOLG, RunState.BRAUCHT_INPUT, RunState.FEHLGESCHLAGEN, RunState.ABGEBROCHEN}
)


class InvalidTransition(Exception):  # noqa: N818  (Name laut Spezifikation)
    """Das Paar aus Zustand und Ereignis steht nicht in der Tabelle."""


S = RunState
E = RunEvent

# Die Übergangstabelle aus Abschnitt 8 als Daten (ohne die CRASH-Zeile).
_TRANSITIONS: dict[tuple[RunState, RunEvent], RunState] = {
    (S.INIT, E.START): S.OBSERVE,
    (S.OBSERVE, E.OBSERVED): S.DECIDE,
    (S.OBSERVE, E.BUDGET_EXHAUSTED): S.ABGEBROCHEN,
    (S.OBSERVE, E.SCREEN_MISMATCH): S.FEHLGESCHLAGEN,
    (S.OBSERVE, E.FORBIDDEN_WINDOW): S.FEHLGESCHLAGEN,
    (S.OBSERVE, E.STOPPED): S.ABGEBROCHEN,  # docs/SPEC-DEMO-UI.md, Abschnitt 2
    (S.DECIDE, E.DECIDED): S.POLICY,
    (S.DECIDE, E.REQUEST_INPUT): S.BRAUCHT_INPUT,
    (S.DECIDE, E.HUMAN_ANSWERED): S.OBSERVE,
    (S.DECIDE, E.CLAIM_SUCCESS): S.GOAL_CHECK,
    (S.DECIDE, E.CLAIM_FAILURE): S.FEHLGESCHLAGEN,
    (S.DECIDE, E.BUDGET_EXHAUSTED): S.ABGEBROCHEN,
    (S.DECIDE, E.FAULT): S.OBSERVE,
    (S.DECIDE, E.TOO_MANY_FAULTS): S.FEHLGESCHLAGEN,
    (S.DECIDE, E.STOPPED): S.ABGEBROCHEN,  # docs/SPEC-DEMO-UI.md, Abschnitt 13.1
    (S.POLICY, E.ALLOW): S.EXECUTE,
    (S.POLICY, E.NEEDS_CONFIRM): S.CONFIRM,
    (S.POLICY, E.DENY): S.OBSERVE,
    (S.POLICY, E.TOO_MANY_FAULTS): S.FEHLGESCHLAGEN,
    (S.CONFIRM, E.APPROVED): S.EXECUTE,
    (S.CONFIRM, E.REJECTED): S.BRAUCHT_INPUT,
    (S.EXECUTE, E.EXECUTED): S.VERIFY,
    (S.EXECUTE, E.FAULT): S.OBSERVE,
    (S.EXECUTE, E.TOO_MANY_FAULTS): S.FEHLGESCHLAGEN,
    (S.VERIFY, E.VERIFIED): S.DECIDE,
    (S.VERIFY, E.BUDGET_EXHAUSTED): S.ABGEBROCHEN,
    (S.VERIFY, E.LOOP_DETECTED): S.BRAUCHT_INPUT,
    (S.VERIFY, E.NO_PROGRESS): S.OBSERVE,
    (S.VERIFY, E.SCREEN_MISMATCH): S.FEHLGESCHLAGEN,
    (S.VERIFY, E.FORBIDDEN_WINDOW): S.FEHLGESCHLAGEN,
    (S.GOAL_CHECK, E.GOAL_MET): S.ERFOLG,
    (S.GOAL_CHECK, E.GOAL_NOT_MET): S.OBSERVE,
    (S.GOAL_CHECK, E.GOAL_REJECTED_REPEATEDLY): S.BRAUCHT_INPUT,
    (S.GOAL_CHECK, E.BUDGET_EXHAUSTED): S.ABGEBROCHEN,
    (S.GOAL_CHECK, E.TOO_MANY_FAULTS): S.FEHLGESCHLAGEN,
}


def transition(state: RunState, event: RunEvent) -> RunState:
    """Übergangsfunktion; jedes Paar außerhalb der Tabelle wirft `InvalidTransition`."""
    if event is E.CRASH and state not in TERMINAL_STATES and state is not S.INIT:
        return S.FEHLGESCHLAGEN
    try:
        return _TRANSITIONS[(state, event)]
    except KeyError:
        msg = f"Kein Übergang von {state.value} mit {event.value}."
        raise InvalidTransition(msg) from None
