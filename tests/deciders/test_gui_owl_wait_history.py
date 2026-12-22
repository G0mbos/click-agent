"""GUI-Owl-Adapter: nicht gefragte Warte-Schritte erscheinen im Verlauf als mechanischer Text.

Festgelegt im Auftrag „Warte-Schritte im Verlauf“ (2026-12-17, Diagnose: Warte-Schritte fragen
GUI-Owl seit der Notlösung nie und standen im Verlauf als `(no valid reply)`):
- Für einen Verlaufsschritt, zu dem der Adapter NICHT gefragt wurde (Platzhalter) und dessen
  `history[i].action` ein `Wait(seconds=s)` ist:
  - Assistant-Nachricht im Bildfenster = `Action: Wait {s} seconds.` + `<tool_call>`-Block mit
    `{"name": "computer_use", "arguments": {"action": "wait", "time": s}}` (json.dumps,
    Standard-Trennzeichen); {s} = Python-Darstellung des float (1.5 → "1.5", 2.0 → "2.0").
  - Zeile unter „Previous actions“ (außerhalb des Fensters) = `Step {n}: Wait {s} seconds.`, plus
    Note wie bisher.
  - Der Bild-Platzhalter `(screenshot not kept)` bleibt.
- Andere Platzhalter (Aktion None oder andere Art) unverändert `Action: (no valid reply)` bzw.
  `(no valid action)`; Schritte mit eigener Antwort unverändert (auch wenn die Antwort `wait` war).
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Final

import pytest
from gui_owl_fakes import answer, context, make_decider, messages_of, parts_of, shot, step
from gui_owl_fakes import step_lines as all_step_lines
from hypothesis import given, settings
from hypothesis import strategies as st
from openai.types.chat import ChatCompletion

from click_agent.core.protocols import StepOutcome, StepRecord
from click_agent.deciders.gui_owl import GuiOwlConfig
from click_agent.domain.actions import Action, Click, Key, Point, TypeText, Wait

NO_REPLY: Final = "Action: (no valid reply)"
NO_ACTION: Final = "(no valid action)"
NOT_KEPT: Final = "(screenshot not kept)"


class _Ask:
    """Marker: zu diesem Schritt wird der Adapter gefragt (eigene Antwort)."""


ASK: Final = _Ask()
Item = _Ask | Action | None


def mechanical(seconds: float) -> str:
    call = {"name": "computer_use", "arguments": {"action": "wait", "time": seconds}}
    return f"Action: Wait {seconds!r} seconds.\n<tool_call>\n{json.dumps(call)}\n</tool_call>"


def _click_reply(k: int) -> ChatCompletion:
    return answer(f"Click number {k}.", "left_click", coordinate=[10 * k, 10 * k])


def final_request(
    items: Sequence[Item],
    *,
    window: int = 5,
    outcomes: dict[int, tuple[StepOutcome, str]] | None = None,
    replies: Sequence[ChatCompletion] | None = None,
) -> dict[str, object]:
    """Baut den Verlauf aus `items` (ASK = Adapter fragen, sonst Platzhalter mit dieser Aktion).

    Danach ein letzter Aufruf; geliefert wird dessen Request. `outcomes` legt pro Schritt
    (1-basiert) Ergebnis und Detail fest, sonst EXECUTED.
    """
    asked = sum(1 for item in items if isinstance(item, _Ask))
    the_replies = list(replies) if replies is not None else []
    the_replies += [_click_reply(k) for k in range(len(the_replies) + 1, asked + 2)]
    decider, client, _ = make_decider(the_replies, GuiOwlConfig(image_window=window))
    history: list[StepRecord] = []
    for k, item in enumerate(items, start=1):
        action: Action | None
        if isinstance(item, _Ask):
            action = decider.decide(context(history, image=shot(k))).action
        else:
            action = item
        outcome, detail = (outcomes or {}).get(k, (StepOutcome.EXECUTED, ""))
        history.append(step(k, action, outcome, detail))
    decider.decide(context(history, image=shot(len(items) + 1)))
    return client.requests[-1]


def assistant_contents(request: dict[str, object]) -> list[object]:
    return [m["content"] for m in messages_of(request) if m["role"] == "assistant"]


def history_user_messages(request: dict[str, object]) -> list[dict[str, object]]:
    """User-Nachrichten der Verlaufsschritte im Bildfenster (ohne die letzte, aktuelle)."""
    return [m for m in messages_of(request) if m["role"] == "user"][:-1]


def step_lines(request: dict[str, object]) -> list[str]:
    return all_step_lines(request)


# --- Im Bildfenster ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("seconds", "expected_text"),
    [(1.5, "Action: Wait 1.5 seconds."), (2.0, "Action: Wait 2.0 seconds.")],
)
def test_unasked_wait_in_window_has_mechanical_assistant_text(
    seconds: float, expected_text: str
) -> None:
    request = final_request([ASK, Wait(seconds=seconds)])

    contents = assistant_contents(request)
    assert contents[1] == mechanical(seconds)
    assert isinstance(contents[1], str)
    assert contents[1].startswith(expected_text + "\n<tool_call>\n")


def test_mechanical_wait_text_has_exact_tool_call_json() -> None:
    request = final_request([ASK, Wait(seconds=1.5)])

    assert assistant_contents(request)[1] == (
        "Action: Wait 1.5 seconds.\n<tool_call>\n"
        '{"name": "computer_use", "arguments": {"action": "wait", "time": 1.5}}\n'
        "</tool_call>"
    )


def test_unasked_wait_as_first_step_has_mechanical_assistant_text() -> None:
    request = final_request([Wait(seconds=3.0), ASK])

    assert assistant_contents(request)[0] == mechanical(3.0)
    assert NO_REPLY not in assistant_contents(request)


def test_unasked_wait_keeps_screenshot_not_kept_placeholder() -> None:
    request = final_request([ASK, Wait(seconds=1.5)])

    wait_message = history_user_messages(request)[1]
    texts = [p.get("text") for p in parts_of(wait_message) if p.get("type") == "text"]
    assert NOT_KEPT in texts
    assert not any(p.get("type") == "image_url" for p in parts_of(wait_message))


def test_wait_in_window_does_not_add_step_line() -> None:
    request = final_request([ASK, Wait(seconds=1.5)])

    assert not any("Wait 1.5 seconds" in line for line in step_lines(request))


# --- Außerhalb des Bildfensters ------------------------------------------------------------------


def test_unasked_wait_outside_window_has_wait_step_line() -> None:
    # image_window=2 → nur der letzte Verlaufsschritt im Fenster; Schritt 2 (Wait) fällt heraus.
    request = final_request([ASK, Wait(seconds=1.5), ASK], window=2)

    assert "Step 2: Wait 1.5 seconds." in step_lines(request)
    assert f"Step 2: {NO_ACTION}" not in step_lines(request)


def test_unasked_wait_outside_window_keeps_note() -> None:
    outcome = {2: (StepOutcome.EXECUTION_ERROR, "xdotool fehlgeschlagen")}
    with_none = final_request([ASK, None, ASK], window=2, outcomes=outcome)
    with_wait = final_request([ASK, Wait(seconds=2.0), ASK], window=2, outcomes=outcome)

    none_line = next(line for line in step_lines(with_none) if line.startswith("Step 2:"))
    note = none_line.removeprefix(f"Step 2: {NO_ACTION}").strip()
    assert note  # Vorbedingung: dieses Ergebnis erzeugt eine Note
    assert f"Step 2: Wait 2.0 seconds. {note}" in step_lines(with_wait)


def test_window_of_one_puts_wait_into_previous_actions() -> None:
    request = final_request([Wait(seconds=0.5), ASK], window=1)

    assert "Step 1: Wait 0.5 seconds." in step_lines(request)


# --- Unverändert ---------------------------------------------------------------------------------


def test_placeholder_without_action_keeps_no_reply_and_no_action() -> None:
    in_window = final_request([ASK, None])
    outside = final_request([ASK, None, ASK], window=2)

    assert assistant_contents(in_window)[1] == NO_REPLY
    assert f"Step 2: {NO_ACTION}" in step_lines(outside)


@pytest.mark.parametrize(
    "action",
    [Click(point=Point(x=10, y=20)), TypeText(text="abc"), Key(keys=("enter",))],
)
def test_placeholder_with_other_action_keeps_no_reply_and_no_action(action: Action) -> None:
    in_window = final_request([ASK, action])
    outside = final_request([ASK, action, ASK], window=2)

    assert assistant_contents(in_window)[1] == NO_REPLY
    assert f"Step 2: {NO_ACTION}" in step_lines(outside)


def test_asked_step_with_wait_reply_keeps_own_reply() -> None:
    own = answer("Wait for the dialog.", "wait", time=2)
    request = final_request([ASK, ASK], replies=[own])

    assert assistant_contents(request)[0] == own.choices[0].message.content
    assert assistant_contents(request)[0] != mechanical(2.0)


def test_asked_step_with_wait_reply_keeps_own_action_text_outside_window() -> None:
    own = answer("Wait for the dialog.", "wait", time=2)
    request = final_request([ASK, ASK, ASK], window=2, replies=[own])

    assert "Step 1: Wait for the dialog." in step_lines(request)


# --- Property-based ------------------------------------------------------------------------------

SECONDS = st.floats(min_value=0.001, max_value=1e6, allow_nan=False, allow_infinity=False)


@settings(max_examples=60, deadline=None)
@given(
    seconds=SECONDS,
    before=st.integers(min_value=0, max_value=4),
    after=st.integers(min_value=0, max_value=4),
    window=st.integers(min_value=1, max_value=6),
)
def test_wait_is_mechanical_in_window_and_a_step_line_outside(
    seconds: float, before: int, after: int, window: int
) -> None:
    items: list[Item] = [ASK] * before
    items.append(Wait(seconds=seconds))
    items += [ASK] * after
    request = final_request(items, window=window)

    total = len(items)
    in_window_count = max(window - 1, 0)
    start = max(total - in_window_count, 0) if in_window_count > 0 else total
    wait_index = before  # 0-basiert
    contents = assistant_contents(request)
    lines = step_lines(request)
    if wait_index >= start:
        assert contents[wait_index - start] == mechanical(seconds)
        assert not any(line.startswith(f"Step {wait_index + 1}:") for line in lines)
    else:
        assert f"Step {wait_index + 1}: Wait {seconds!r} seconds." in lines
        assert mechanical(seconds) not in contents
    assert NO_REPLY not in contents
    assert not any(NO_ACTION in line for line in lines)


@settings(max_examples=40, deadline=None)
@given(seconds=st.lists(SECONDS, min_size=1, max_size=4), window=st.integers(1, 6))
def test_each_unasked_wait_shows_its_own_seconds(seconds: list[float], window: int) -> None:
    items: list[Item] = [ASK]
    for s in seconds:
        items += [Wait(seconds=s), ASK]
    request = final_request(items, window=window)

    contents = assistant_contents(request)
    lines = step_lines(request)
    for s in seconds:
        assert mechanical(s) in contents or f"Wait {s!r} seconds." in " ".join(lines)
    assert NO_REPLY not in contents
