"""Verbotene Fenster im Runner (Aufgabe `forbidden_windows`, Beobachtung `windows`).

Spezifikation (Auftrag „verbotene Fenster“, Punkt 4):
- `RunEvent.FORBIDDEN_WINDOW = "forbidden_window"`,
  `EndCause.FORBIDDEN_WINDOW = "forbidden_window"`.
- Nach jeder Beobachtung (dort, wo die Bildschirmgröße geprüft wird, und nach dieser Prüfung):
  Enthält ein Fenstertitel einen Eintrag aus `task.forbidden_windows` als Teilstring
  (Groß-/Kleinschreibung zählt), endet der Lauf sofort. Danach keine Entscheidung und keine
  Aktion mehr. Die `detail`-Meldung des Ereignisses nennt den gefundenen Fenstertitel.
- Ohne Treffer bzw. mit leerer Liste: Verhalten unverändert.
- Zielzustand wie bei SCREEN_MISMATCH (`spec_tables.FORBIDDEN_WINDOW_STATE`), nie ERFOLG.

`Task.forbidden_windows` und `Observation.windows` werden über `model_validate` gesetzt, damit
mypy auch ohne die neuen Felder grün bleibt; bis zur Umsetzung sind die Tests deshalb mit
`ValidationError` (unbekanntes Feld) bzw. `ValueError` (unbekannter Enum-Wert) rot.
"""

from __future__ import annotations

from collections.abc import Sequence

from fakes import (
    OTHER_SCREEN,
    SCREEN,
    Harness,
    assert_valid_recording,
    click,
    decision,
    finish_success,
    harness,
    make_task,
)
from hypothesis import given, settings
from hypothesis import strategies as st
from spec_tables import CAUSE_TO_STATE, FORBIDDEN_WINDOW_STATE, TRANSITIONS

from click_agent.cli import format_summary
from click_agent.core.protocols import RecordedEvent
from click_agent.core.runner import EndCause, RunResult
from click_agent.core.state_machine import RunEvent, RunState, transition
from click_agent.domain.task import Task
from click_agent.ui.events import end_event

S = RunState
E = RunEvent

OUTSIDE = click(500, 5)  # außerhalb des 100x80-Bildschirms → Deny → zurück nach OBSERVE


def forbidden_event() -> RunEvent:
    return RunEvent("forbidden_window")


def forbidden_cause() -> EndCause:
    return EndCause("forbidden_window")


def task_with(forbidden: Sequence[str]) -> Task:
    data = make_task().model_dump()
    data["forbidden_windows"] = list(forbidden)
    return Task.model_validate(data)


def events_of(h: Harness, event: RunEvent) -> list[RecordedEvent]:
    return [e for e in h.recorder.events if e.event == event]


def check_forbidden_end(h: Harness, result: RunResult) -> None:
    """Gemeinsame Garantien für einen Lauf, der an einem verbotenen Fenster endet."""
    assert result.cause == forbidden_cause()
    assert result.state == FORBIDDEN_WINDOW_STATE
    assert result.state != S.ERFOLG
    assert CAUSE_TO_STATE[result.cause] == result.state
    assert h.recorder.events[-1].event == forbidden_event()
    assert len(events_of(h, forbidden_event())) == 1
    assert_valid_recording(h.recorder.events, result, TRANSITIONS)


# --- Enum-Werte und Zustandsmaschine -------------------------------------------------------------


def test_run_event_forbidden_window_has_specified_value() -> None:
    assert RunEvent.__members__["FORBIDDEN_WINDOW"].value == "forbidden_window"


def test_end_cause_forbidden_window_has_specified_value() -> None:
    assert EndCause.__members__["FORBIDDEN_WINDOW"].value == "forbidden_window"


def test_forbidden_window_from_observe_ends_like_screen_mismatch() -> None:
    assert transition(S.OBSERVE, forbidden_event()) == transition(S.OBSERVE, E.SCREEN_MISMATCH)


def test_forbidden_window_from_verify_ends_like_screen_mismatch() -> None:
    assert transition(S.VERIFY, forbidden_event()) == transition(S.VERIFY, E.SCREEN_MISMATCH)


def test_forbidden_window_end_state_is_terminal_and_not_success() -> None:
    target = transition(S.OBSERVE, forbidden_event())
    assert target in {S.FEHLGESCHLAGEN, S.ABGEBROCHEN, S.BRAUCHT_INPUT}


# --- Treffer in der ersten Beobachtung -----------------------------------------------------------


def test_forbidden_window_in_first_observation_ends_before_any_decision() -> None:
    h = harness([decision(finish_success())], windows=[("GnuCash", "Neues Konto")])
    result = h.run(task_with(["Neues Konto"]))
    check_forbidden_end(h, result)
    assert h.decider.calls == 0
    assert h.environment.attempted == []
    assert result.steps == 0
    assert result.history == ()
    assert h.transitions()[-1] == (S.OBSERVE, forbidden_event(), FORBIDDEN_WINDOW_STATE)


def test_forbidden_window_detail_names_the_found_window_title() -> None:
    title = "(3) Neue Konten - 2Aufwendungen 2/4:verschiedene Kosten"
    h = harness(windows=[("GnuCash - mandant.gnucash", title)])
    h.run(task_with(["Neue Konten"]))
    (event,) = events_of(h, forbidden_event())
    assert title in event.detail


def test_forbidden_window_matches_as_substring_of_the_title() -> None:
    h = harness(windows=[("(3) Neue Konten - 2Aufwendungen …",)])
    result = h.run(task_with(["Neue Konten"]))
    check_forbidden_end(h, result)
    assert h.decider.calls == 0


def test_any_entry_of_the_list_triggers() -> None:
    h = harness(windows=[("Konto bearbeiten - 4910 Porto",)])
    result = h.run(task_with(["Neues Konto", "Neue Konten", "Konto bearbeiten"]))
    check_forbidden_end(h, result)


def test_forbidden_window_is_found_among_several_titles_in_any_position() -> None:
    h = harness(windows=[("Neues Konto", "GnuCash", "Terminal")])
    result = h.run(task_with(["Neues Konto"]))
    check_forbidden_end(h, result)


# --- Treffer nach einigen Schritten --------------------------------------------------------------


def test_forbidden_window_after_three_actions_stops_with_exactly_three_executed() -> None:
    # Beobachtung 0 vor dem ersten Schritt, 1 bis 3 nach je einer Aktion; Treffer in Nummer 3.
    h = harness(
        default=decision(click(1, 1)),
        fingerprints=None,
        windows=[("GnuCash",), ("GnuCash",), ("GnuCash",), ("GnuCash", "Neues Konto")],
    )
    result = h.run(task_with(["Neues Konto"]))
    check_forbidden_end(h, result)
    assert len(h.environment.executed) == 3
    assert h.decider.calls == 3
    assert h.environment.observe_calls == 4
    assert h.transitions()[-1] == (S.VERIFY, forbidden_event(), FORBIDDEN_WINDOW_STATE)


def test_no_decision_follows_a_forbidden_window_after_an_action() -> None:
    h = harness(
        [decision(click(1, 1)), decision(finish_success())],
        windows=[("GnuCash",), ("Konto bearbeiten",)],
    )
    result = h.run(task_with(["Konto bearbeiten"]))
    check_forbidden_end(h, result)
    assert h.decider.calls == 1
    assert h.goal_check.calls == 0
    assert len(h.environment.executed) == 1


def test_forbidden_window_after_a_denied_action_is_caught_in_observe() -> None:
    # Deny → FAULT → OBSERVE: auch die Beobachtung nach einem Fehler wird geprüft.
    h = harness([decision(OUTSIDE), decision(finish_success())], windows=[(), ("Neues Konto",)])
    result = h.run(task_with(["Neues Konto"]))
    check_forbidden_end(h, result)
    assert h.environment.attempted == []
    assert h.decider.calls == 1
    assert h.transitions()[-1] == (S.OBSERVE, forbidden_event(), FORBIDDEN_WINDOW_STATE)


# --- Kein Treffer --------------------------------------------------------------------------------


def test_different_case_does_not_match() -> None:
    h = harness(
        [decision(click(1, 1)), decision(finish_success())],
        windows=[("neues konto", "NEUES KONTO", "Neues konto")],
    )
    result = h.run(task_with(["Neues Konto"]))
    assert result.state == S.ERFOLG
    assert result.cause == EndCause.GOAL_MET
    assert events_of(h, forbidden_event()) == []


def test_empty_forbidden_list_never_matches() -> None:
    h = harness(
        [decision(click(1, 1)), decision(finish_success())],
        windows=[("Neues Konto", "Konto bearbeiten")],
    )
    result = h.run(task_with([]))
    assert result.state == S.ERFOLG
    assert events_of(h, forbidden_event()) == []


def test_task_without_field_ignores_window_titles() -> None:
    h = harness([decision(click(1, 1)), decision(finish_success())], windows=[("Neues Konto",)])
    result = h.run(make_task())
    assert result.state == S.ERFOLG
    assert result.cause == EndCause.GOAL_MET


def test_forbidden_entry_longer_than_title_does_not_match() -> None:
    h = harness([decision(finish_success())], windows=[("Konto",)])
    result = h.run(task_with(["Konto bearbeiten"]))
    assert result.state == S.ERFOLG


# --- Reihenfolge der Prüfungen -------------------------------------------------------------------


def test_screen_mismatch_is_checked_before_forbidden_window() -> None:
    h = harness(sizes=[OTHER_SCREEN], windows=[("Neues Konto",)])
    result = h.run(task_with(["Neues Konto"]))
    assert result.cause == EndCause.SCREEN_MISMATCH
    assert events_of(h, forbidden_event()) == []


def test_screen_mismatch_after_action_wins_over_forbidden_window() -> None:
    h = harness(
        [decision(click(1, 1))],
        sizes=[SCREEN, OTHER_SCREEN],
        windows=[(), ("Neues Konto",)],
    )
    result = h.run(task_with(["Neues Konto"]))
    assert result.cause == EndCause.SCREEN_MISMATCH


# --- Ergebnis nach außen (CLI-Zusammenfassung, Exit-Code, Web-UI) -------------------------------


def test_cli_summary_shows_forbidden_window_cause_and_failed_end_state() -> None:
    h = harness(windows=[("Neues Konto",)])
    result = h.run(task_with(["Neues Konto"]))
    summary = format_summary(result)
    assert "Ursache: forbidden_window" in summary
    assert f"Endzustand: {FORBIDDEN_WINDOW_STATE.value}" in summary


def test_forbidden_window_run_is_not_successful_so_cli_exits_non_zero() -> None:
    # `click_agent run` endet mit 0 nur bei ERFOLG, sonst mit 1 (cli._run_task_logged).
    h = harness(windows=[("Neues Konto",)])
    result = h.run(task_with(["Neues Konto"]))
    assert result.state is not S.ERFOLG


def test_web_ui_end_event_reports_forbidden_window() -> None:
    h = harness(windows=[("Neues Konto",)])
    result = h.run(task_with(["Neues Konto"]))
    payload = end_event(result, verified=False)
    assert payload["cause"] == "forbidden_window"
    assert payload["state"] == FORBIDDEN_WINDOW_STATE.value


# --- Eigenschaften (Hypothesis) ------------------------------------------------------------------

# Titel nur aus Kleinbuchstaben, verbotene Einträge mit mindestens einem Großbuchstaben:
# So kann kein Eintrag Teilstring eines Titels sein, ohne dass `assume` viel verwirft.
_TITLE = st.text(alphabet="abcäö -", max_size=20)
_ENTRY = st.text(alphabet="abcABC", min_size=1, max_size=10).filter(
    lambda text: any(ch.isupper() for ch in text)
)
_WINDOWS = st.lists(st.lists(_TITLE, max_size=4).map(tuple), max_size=5)
_SCRIPT = st.lists(st.sampled_from(["click", "outside"]), max_size=4)


def _harness_for(script: list[str], windows: list[tuple[str, ...]]) -> Harness:
    items = [decision(click(1, 1) if kind == "click" else OUTSIDE) for kind in script]
    return harness(
        [*items, decision(finish_success())],
        fingerprints=None,
        windows=windows or [()],
    )


@settings(max_examples=60, deadline=None)
@given(
    script=_SCRIPT,
    windows=_WINDOWS,
    forbidden=st.lists(_ENTRY, max_size=4),
)
def test_without_match_the_run_is_identical_to_a_task_without_forbidden_windows(
    script: list[str], windows: list[tuple[str, ...]], forbidden: list[str]
) -> None:
    with_list = _harness_for(script, windows)
    without = _harness_for(script, windows)
    result_with = with_list.run(task_with(forbidden))
    result_without = without.run(make_task())
    assert with_list.transitions() == without.transitions()
    assert (result_with.state, result_with.cause, result_with.steps) == (
        result_without.state,
        result_without.cause,
        result_without.steps,
    )
    assert with_list.environment.executed == without.environment.executed


@settings(max_examples=60, deadline=None)
@given(
    entry=_ENTRY,
    prefix=_TITLE,
    suffix=_TITLE,
    others=st.lists(_TITLE, max_size=3),
    script=_SCRIPT,
)
def test_title_containing_an_entry_always_ends_the_run_before_any_decision(
    entry: str, prefix: str, suffix: str, others: list[str], script: list[str]
) -> None:
    h = _harness_for(script, [(*others, prefix + entry + suffix)])
    result = h.run(task_with([entry]))
    check_forbidden_end(h, result)
    assert h.decider.calls == 0
    assert h.environment.attempted == []
    (event,) = events_of(h, forbidden_event())
    assert prefix + entry + suffix in event.detail
