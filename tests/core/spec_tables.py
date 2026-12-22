"""Tabellen aus der Spezifikation (docs/SPEC-LAUFKERN.md), unabhängig vom Code abgeschrieben.

Die Tests vergleichen den Code gegen diese Tabellen. Ändert sich die Spezifikation, ändert sich
diese Datei in einem eigenen Commit.
"""

from __future__ import annotations

from click_agent.core.runner import EndCause
from click_agent.core.state_machine import RunEvent, RunState

S = RunState
E = RunEvent

# Abschnitt 8, Tabelle ohne die CRASH-Zeile.
_TABLE_WITHOUT_CRASH: dict[tuple[RunState, RunEvent], RunState] = {
    (S.INIT, E.START): S.OBSERVE,
    (S.OBSERVE, E.OBSERVED): S.DECIDE,
    (S.OBSERVE, E.BUDGET_EXHAUSTED): S.ABGEBROCHEN,
    (S.OBSERVE, E.SCREEN_MISMATCH): S.FEHLGESCHLAGEN,
    (S.DECIDE, E.DECIDED): S.POLICY,
    (S.DECIDE, E.REQUEST_INPUT): S.BRAUCHT_INPUT,
    (S.DECIDE, E.HUMAN_ANSWERED): S.OBSERVE,  # docs/SPEC-RUECKFRAGE.md, Abschnitt 1
    (S.DECIDE, E.CLAIM_SUCCESS): S.GOAL_CHECK,
    (S.DECIDE, E.CLAIM_FAILURE): S.FEHLGESCHLAGEN,
    (S.DECIDE, E.BUDGET_EXHAUSTED): S.ABGEBROCHEN,
    (S.DECIDE, E.FAULT): S.OBSERVE,
    (S.DECIDE, E.TOO_MANY_FAULTS): S.FEHLGESCHLAGEN,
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
    (S.VERIFY, E.SCREEN_MISMATCH): S.FEHLGESCHLAGEN,
    (S.VERIFY, E.NO_PROGRESS): S.OBSERVE,  # docs/SPEC-ZYKLUS.md, Abschnitt 5
    (S.GOAL_CHECK, E.GOAL_MET): S.ERFOLG,
    (S.GOAL_CHECK, E.GOAL_NOT_MET): S.OBSERVE,
    (S.GOAL_CHECK, E.BUDGET_EXHAUSTED): S.ABGEBROCHEN,
    (S.GOAL_CHECK, E.TOO_MANY_FAULTS): S.FEHLGESCHLAGEN,
}

EXPECTED_TERMINAL_STATES: frozenset[RunState] = frozenset(
    {S.ERFOLG, S.BRAUCHT_INPUT, S.FEHLGESCHLAGEN, S.ABGEBROCHEN}
)

# Zustände, die keine Endzustände sind (für die CRASH-Zeile ohne INIT).
NON_TERMINAL_STATES: tuple[RunState, ...] = (
    S.INIT,
    S.OBSERVE,
    S.DECIDE,
    S.POLICY,
    S.CONFIRM,
    S.EXECUTE,
    S.VERIFY,
    S.GOAL_CHECK,
)

# docs/SPEC-DEMO-UI.md, Abschnitte 2 und 13.1: Stopp durch den Menschen, nur aus OBSERVE und DECIDE.
# Test-first: Solange `RunEvent.STOPPED` noch fehlt, bleibt die Zeile weg, damit die bestehenden
# Tests weiter gegen den alten Stand laufen. `test_runner_stop.py` prüft das Mitglied direkt und ist
# bis zur Umsetzung rot.
STOPPED_EVENT: RunEvent | None = RunEvent.__members__.get("STOPPED")
STOPPED_CAUSE: EndCause | None = EndCause.__members__.get("STOPPED_BY_HUMAN")
STOP_ROWS: dict[tuple[RunState, RunEvent], RunState] = (
    {}
    if STOPPED_EVENT is None
    else {
        (S.OBSERVE, STOPPED_EVENT): S.ABGEBROCHEN,
        (S.DECIDE, STOPPED_EVENT): S.ABGEBROCHEN,
    }
)

# docs/SPEC-LAUFKERN.md, Version 3.4, Punkt 21: wiederholt abgelehntes Ziel.
# Test-first wie beim Stopp: Solange `RunEvent.GOAL_REJECTED_REPEATEDLY` und
# `EndCause.GOAL_REJECTED` fehlen, bleiben Zeile und Ursache weg. `test_runner_goal_rejections.py`
# prüft die Mitglieder direkt und ist bis zur Umsetzung rot.
GOAL_REJECTED_EVENT: RunEvent | None = RunEvent.__members__.get("GOAL_REJECTED_REPEATEDLY")
GOAL_REJECTED_CAUSE: EndCause | None = EndCause.__members__.get("GOAL_REJECTED")
GOAL_REJECTED_ROWS: dict[tuple[RunState, RunEvent], RunState] = (
    {} if GOAL_REJECTED_EVENT is None else {(S.GOAL_CHECK, GOAL_REJECTED_EVENT): S.BRAUCHT_INPUT}
)

# Verbotene Fenster: Nach jeder Beobachtung (OBSERVE und VERIFY, wie die Prüfung der
# Bildschirmgröße) endet der Lauf, wenn ein Fenstertitel einen Eintrag aus
# `Task.forbidden_windows` enthält; Zielzustand wie bei SCREEN_MISMATCH.
# Test-first wie beim Stopp: Solange `RunEvent.FORBIDDEN_WINDOW` und `EndCause.FORBIDDEN_WINDOW`
# fehlen, bleiben Zeilen und Ursache weg. `test_runner_forbidden_window.py` prüft die Mitglieder
# direkt und ist bis zur Umsetzung rot.
FORBIDDEN_WINDOW_EVENT: RunEvent | None = RunEvent.__members__.get("FORBIDDEN_WINDOW")
FORBIDDEN_WINDOW_CAUSE: EndCause | None = EndCause.__members__.get("FORBIDDEN_WINDOW")
FORBIDDEN_WINDOW_STATE: RunState = S.FEHLGESCHLAGEN
FORBIDDEN_WINDOW_ROWS: dict[tuple[RunState, RunEvent], RunState] = (
    {}
    if FORBIDDEN_WINDOW_EVENT is None
    else {
        (S.OBSERVE, FORBIDDEN_WINDOW_EVENT): FORBIDDEN_WINDOW_STATE,
        (S.VERIFY, FORBIDDEN_WINDOW_EVENT): FORBIDDEN_WINDOW_STATE,
    }
)

CRASH_ROWS: dict[tuple[RunState, RunEvent], RunState] = {
    (state, E.CRASH): S.FEHLGESCHLAGEN for state in NON_TERMINAL_STATES if state is not S.INIT
}

TRANSITIONS: dict[tuple[RunState, RunEvent], RunState] = {
    **_TABLE_WITHOUT_CRASH,
    **STOP_ROWS,
    **GOAL_REJECTED_ROWS,
    **FORBIDDEN_WINDOW_ROWS,
    **CRASH_ROWS,
}
TRANSITIONS_WITHOUT_CRASH: dict[tuple[RunState, RunEvent], RunState] = {
    **_TABLE_WITHOUT_CRASH,
    **STOP_ROWS,
    **GOAL_REJECTED_ROWS,
    **FORBIDDEN_WINDOW_ROWS,
}

# Abschnitt 8: welche Endursache zu welchem Endzustand gehört (abgeleitet aus Tabelle und Ablauf).
CAUSE_TO_STATE: dict[EndCause, RunState] = {
    EndCause.GOAL_MET: S.ERFOLG,
    EndCause.CLAIM_FAILURE: S.FEHLGESCHLAGEN,
    EndCause.REQUEST_INPUT: S.BRAUCHT_INPUT,
    EndCause.CONFIRM_REJECTED: S.BRAUCHT_INPUT,
    EndCause.LOOP: S.BRAUCHT_INPUT,
    EndCause.TOO_MANY_FAULTS: S.FEHLGESCHLAGEN,
    EndCause.SCREEN_MISMATCH: S.FEHLGESCHLAGEN,
    EndCause.CRASH: S.FEHLGESCHLAGEN,
    EndCause.BUDGET_STEPS: S.ABGEBROCHEN,
    EndCause.BUDGET_COST: S.ABGEBROCHEN,
    EndCause.BUDGET_TOKENS: S.ABGEBROCHEN,
    EndCause.BUDGET_TIME: S.ABGEBROCHEN,
}
if STOPPED_CAUSE is not None:  # docs/SPEC-DEMO-UI.md, Abschnitt 2
    CAUSE_TO_STATE[STOPPED_CAUSE] = S.ABGEBROCHEN
if GOAL_REJECTED_CAUSE is not None:  # Version 3.4, Punkt 21
    CAUSE_TO_STATE[GOAL_REJECTED_CAUSE] = S.BRAUCHT_INPUT
if FORBIDDEN_WINDOW_CAUSE is not None:  # verbotene Fenster
    CAUSE_TO_STATE[FORBIDDEN_WINDOW_CAUSE] = FORBIDDEN_WINDOW_STATE

# Abschnitt 8 und Version 3.4, Punkt 21: Ursachen, bei denen `RunResult.question` gesetzt ist.
QUESTION_CAUSES: frozenset[EndCause] = frozenset(
    {EndCause.REQUEST_INPUT, EndCause.CONFIRM_REJECTED, EndCause.LOOP}
    | ({GOAL_REJECTED_CAUSE} if GOAL_REJECTED_CAUSE is not None else set())
)
