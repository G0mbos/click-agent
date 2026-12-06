"""Zustandsmaschine (Spezifikation: docs/SPEC-LAUFKERN.md, Abschnitt 8). Platzhalter."""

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


TERMINAL_STATES: frozenset[RunState] = frozenset()


class InvalidTransition(Exception):  # noqa: N818  (Name laut Spezifikation)
    """Das Paar aus Zustand und Ereignis steht nicht in der Tabelle."""


def transition(state: RunState, event: RunEvent) -> RunState:
    """Übergangsfunktion (Platzhalter)."""
    raise NotImplementedError
