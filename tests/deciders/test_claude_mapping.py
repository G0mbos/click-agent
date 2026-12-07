"""Antwort → Aktion (docs/SPEC-CLAUDE-ADAPTER.md, Abschnitt 5, Garantien 1, 2 und 7).

Bildschirm 2560x1600, Bild 1280x800: Bildpunkt (x, y) → Bildschirm (2x+1, 2y+1), also
(10, 20) → (21, 41) und (30, 40) → (61, 81).
"""

from __future__ import annotations

from collections.abc import Callable
from decimal import Decimal

import pytest
from claude_fakes import (
    DISABLED_MEMBERS,
    context,
    make_decider,
    message,
    redacted,
    sdk_usage,
    sonnet_cost,
    step,
    text,
    thinking,
    tool_use,
)

from click_agent.core.protocols import DecisionError, StepOutcome, Usage
from click_agent.deciders.claude import ClaudeFatalError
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


def _decide_single(
    name: str, tool_input: dict[str, object], *, stop_reason: str = "tool_use"
) -> Action:
    decider, client, _ = make_decider(
        [message([tool_use(name, tool_input)], stop_reason=stop_reason)]
    )
    action = decider.decide(context()).action
    assert len(client.requests) == 1
    return action


def _decision_error(name: str, tool_input: dict[str, object]) -> DecisionError:
    decider, _, _ = make_decider(
        [message([tool_use(name, tool_input)], usage=sdk_usage(1000, 500))]
    )
    with pytest.raises(DecisionError) as info:
        decider.decide(context())
    return info.value


def _p(x: int, y: int) -> Point:
    return Point(x=x, y=y)


# --- Abbildung der Tools (Abschnitt 5, Punkt 4) --------------------------------------------

MAPPING_CASES: list[tuple[str, dict[str, object], Callable[[], Action]]] = [
    ("left_click", {"coordinate": [10, 20]}, lambda: Click(point=_p(21, 41), button="left")),
    ("right_click", {"coordinate": [10, 20]}, lambda: Click(point=_p(21, 41), button="right")),
    ("middle_click", {"coordinate": [10, 20]}, lambda: Click(point=_p(21, 41), button="middle")),
    ("double_click", {"coordinate": [10, 20]}, lambda: Click(point=_p(21, 41), count=2)),
    ("triple_click", {"coordinate": [10, 20]}, lambda: Click(point=_p(21, 41), count=3)),
    (
        "left_click_drag",
        {"start_coordinate": [10, 20], "coordinate": [30, 40]},
        lambda: Drag(start=_p(21, 41), end=_p(61, 81)),
    ),
    (
        "scroll",
        {"coordinate": [10, 20], "scroll_direction": "up", "scroll_amount": 3},
        lambda: Scroll(point=_p(21, 41), dx=0, dy=-3),
    ),
    (
        "scroll",
        {"coordinate": [10, 20], "scroll_direction": "down", "scroll_amount": 3},
        lambda: Scroll(point=_p(21, 41), dx=0, dy=3),
    ),
    (
        "scroll",
        {"coordinate": [10, 20], "scroll_direction": "left", "scroll_amount": 2},
        lambda: Scroll(point=_p(21, 41), dx=-2, dy=0),
    ),
    (
        "scroll",
        {"coordinate": [10, 20], "scroll_direction": "right", "scroll_amount": 2},
        lambda: Scroll(point=_p(21, 41), dx=2, dy=0),
    ),
    ("type", {"text": "Hallo Welt"}, lambda: TypeText(text="Hallo Welt")),
    ("key", {"text": "ctrl+s"}, lambda: Key(keys=("ctrl", "s"))),
    ("key", {"text": "Return"}, lambda: Key(keys=("enter",))),
    ("key", {"text": "ctrl+s", "repeat": 1}, lambda: Key(keys=("ctrl", "s"))),
    ("wait", {"duration": 2}, lambda: Wait(seconds=2.0)),
    (
        "finish",
        {"status": "success", "reason": "Datei ist offen"},
        lambda: Finish(claimed="success", reason="Datei ist offen"),
    ),
    (
        "finish",
        {"status": "failure", "reason": "Datei fehlt"},
        lambda: Finish(claimed="failure", reason="Datei fehlt"),
    ),
    (
        "ask_human",
        {"question": "Welches Konto?"},
        lambda: RequestInput(question="Welches Konto?"),
    ),
    # Spezifikation 12.3: Kommazahl mit ganzem Wert gilt als ganze Zahl.
    ("left_click", {"coordinate": [10.0, 20.0]}, lambda: Click(point=_p(21, 41))),
    (
        "left_click_drag",
        {"start_coordinate": [10.0, 20], "coordinate": [30, 40.0]},
        lambda: Drag(start=_p(21, 41), end=_p(61, 81)),
    ),
    # Spezifikation 12.3: wait.duration darf eine Kommazahl sein.
    ("wait", {"duration": 2.5}, lambda: Wait(seconds=2.5)),
    # Leerer `text` ist keine gedrückte Taste und damit erlaubt.
    ("left_click", {"coordinate": [10, 20], "text": ""}, lambda: Click(point=_p(21, 41))),
]


@pytest.mark.parametrize(
    ("name", "tool_input", "expected"),
    MAPPING_CASES,
    ids=[f"{c[0]}-{i}" for i, c in enumerate(MAPPING_CASES)],
)
def test_tool_use_is_mapped_to_action(
    name: str, tool_input: dict[str, object], expected: Callable[[], Action]
) -> None:
    assert _decide_single(name, tool_input) == expected()


def test_tool_use_with_end_turn_is_still_mapped() -> None:
    action = _decide_single("left_click", {"coordinate": [10, 20]}, stop_reason="end_turn")
    assert action == Click(point=_p(21, 41))


def test_last_pixel_of_image_maps_into_screen() -> None:
    assert _decide_single("left_click", {"coordinate": [1279, 799]}) == Click(point=_p(2559, 1599))


def test_wait_above_policy_limit_is_passed_through() -> None:
    """Grenzen wie wait ≤ 10 s prüft die Policy, nicht der Adapter."""
    assert _decide_single("wait", {"duration": 30}) == Wait(seconds=30.0)


def test_large_scroll_amount_is_passed_through() -> None:
    action = _decide_single(
        "scroll", {"coordinate": [10, 20], "scroll_direction": "down", "scroll_amount": 50}
    )
    assert action == Scroll(point=_p(21, 41), dx=0, dy=50)


def test_first_tool_use_counts_when_answer_has_two() -> None:
    decider, _, _ = make_decider(
        [
            message(
                [
                    tool_use("left_click", {"coordinate": [10, 20]}, block_id="toolu_a"),
                    tool_use("type", {"text": "zweiter"}, block_id="toolu_b"),
                ]
            )
        ]
    )
    assert decider.decide(context()).action == Click(point=_p(21, 41))


def test_text_next_to_tool_use_is_ignored() -> None:
    decider, _, _ = make_decider(
        [message([thinking(), text("Ich klicke jetzt."), tool_use("type", {"text": "abc"})])]
    )
    assert decider.decide(context()).action == TypeText(text="abc")


# --- Fehler beim Abbilden (Abschnitt 5, „DecisionError gibt es bei“) -----------------------

ERROR_CASES: list[tuple[str, dict[str, object]]] = [
    # fehlende coordinate bei Klick oder Scroll
    ("left_click", {}),
    ("double_click", {}),
    ("scroll", {"scroll_direction": "down", "scroll_amount": 3}),
    ("left_click_drag", {"coordinate": [30, 40]}),
    ("left_click_drag", {"start_coordinate": [10, 20]}),
    # nicht leerer text (gedrückte Taste) bei Klick, Drag, Scroll
    ("left_click", {"coordinate": [10, 20], "text": "shift"}),
    ("right_click", {"coordinate": [10, 20], "text": "ctrl"}),
    ("left_click_drag", {"start_coordinate": [10, 20], "coordinate": [30, 40], "text": "alt"}),
    (
        "scroll",
        {"coordinate": [10, 20], "scroll_direction": "down", "scroll_amount": 3, "text": "ctrl"},
    ),
    # repeat ungleich 1 bei key
    ("key", {"text": "tab", "repeat": 2}),
    ("key", {"text": "tab", "repeat": 0}),
    # unbekanntes Tool
    ("teleport", {"coordinate": [10, 20]}),
    ("bash", {"command": "rm -rf /"}),
    # falscher Typ eines Feldes
    ("left_click", {"coordinate": "10,20"}),
    ("left_click", {"coordinate": [10]}),
    ("left_click", {"coordinate": [10, 20, 30]}),
    ("left_click", {"coordinate": ["a", "b"]}),
    ("left_click", {"coordinate": None}),
    # Spezifikation 12.3: Koordinaten nur ganzzahlig, kein bool
    ("left_click", {"coordinate": [10.5, 20]}),
    ("left_click", {"coordinate": [10, 20.5]}),
    ("left_click_drag", {"start_coordinate": [10.5, 20], "coordinate": [30, 40]}),
    ("left_click", {"coordinate": [True, 20]}),
    ("left_click", {"coordinate": [10, False]}),
    ("left_click", {"coordinate": True}),
    (
        "scroll",
        {"coordinate": [True, True], "scroll_direction": "down", "scroll_amount": 3},
    ),
    ("scroll", {"coordinate": [10, 20], "scroll_direction": "diagonal", "scroll_amount": 3}),
    ("scroll", {"coordinate": [10, 20], "scroll_direction": "down", "scroll_amount": "drei"}),
    ("scroll", {"coordinate": [10, 20], "scroll_amount": 3}),
    ("type", {"text": 5}),
    ("type", {}),
    ("key", {}),
    ("key", {"text": ["ctrl", "s"]}),
    ("wait", {"duration": "lang"}),
    ("wait", {}),
    # Spezifikation 12.3: bool ist auch bei wait.duration keine Zahl
    ("wait", {"duration": True}),
    ("wait", {"duration": False}),
    # Zahlen, die sich nicht als endliche float darstellen lassen: DecisionError, keine andere
    # Ausnahme (z. B. OverflowError aus float(10**400)). inf und nan erreichen den Adapter, weil
    # Pythons json `1e999` zu inf liest und `Message.model_validate` beides annimmt.
    ("wait", {"duration": 10**400}),
    ("wait", {"duration": float("inf")}),
    ("wait", {"duration": float("nan")}),
    ("left_click", {"coordinate": [10**400, 20]}),
    ("left_click", {"coordinate": [10, -(10**400)]}),
    ("left_click", {"coordinate": [float("inf"), 20]}),
    ("left_click", {"coordinate": [10, float("nan")]}),
    ("left_click", {"coordinate": [1e300, 20]}),
    ("left_click_drag", {"start_coordinate": [10, 20], "coordinate": [10**400, 40]}),
    (
        "scroll",
        {"coordinate": [float("-inf"), 20], "scroll_direction": "down", "scroll_amount": 3},
    ),
    ("finish", {"status": "maybe", "reason": "x"}),
    ("finish", {"status": "success"}),
    ("finish", {"reason": "x"}),
    ("ask_human", {}),
    ("ask_human", {"question": 42}),
    # Koordinate außerhalb des Bildes (OutOfImageError)
    ("left_click", {"coordinate": [1280, 20]}),
    ("left_click", {"coordinate": [10, 800]}),
    ("left_click", {"coordinate": [-1, 20]}),
    ("left_click_drag", {"start_coordinate": [10, 20], "coordinate": [1280, 40]}),
    ("left_click_drag", {"start_coordinate": [1280, 20], "coordinate": [30, 40]}),
    (
        "scroll",
        {"coordinate": [10, 800], "scroll_direction": "down", "scroll_amount": 3},
    ),
    # andere ValidationError beim Bau der Aktion
    ("key", {"text": "hyperkey"}),
    ("key", {"text": ""}),
    ("type", {"text": ""}),
    ("wait", {"duration": 0}),
    ("wait", {"duration": -1}),
    ("scroll", {"coordinate": [10, 20], "scroll_direction": "down", "scroll_amount": 0}),
    ("ask_human", {"question": ""}),
]


@pytest.mark.parametrize(
    ("name", "tool_input"),
    ERROR_CASES,
    ids=[f"{c[0]}-{i}" for i, c in enumerate(ERROR_CASES)],
)
def test_invalid_tool_use_is_decision_error_with_usage(
    name: str, tool_input: dict[str, object]
) -> None:
    error = _decision_error(name, tool_input)
    assert error.usage == Usage(
        input_tokens=1000, output_tokens=500, cost_usd=sonnet_cost(1000, 500)
    )


@pytest.mark.parametrize("member", DISABLED_MEMBERS)
def test_disabled_member_is_decision_error(member: str) -> None:
    error = _decision_error(member, {"coordinate": [10, 20]})
    assert error.usage is not None


def test_coordinate_exactly_image_width_is_rejected_not_clamped() -> None:
    """Koordinate direkt außerhalb (x = w): kein Klemmen auf den Rand."""
    decider, _, _ = make_decider([message([tool_use("left_click", {"coordinate": [1280, 0]})])])
    with pytest.raises(DecisionError):
        decider.decide(context())


# --- stop_reason (Abschnitt 5, Punkt 1) ----------------------------------------------------


def test_max_tokens_is_decision_error_with_usage() -> None:
    decider, _, _ = make_decider(
        [
            message(
                [thinking(), tool_use("left_click", {"coordinate": [10, 20]})],
                stop_reason="max_tokens",
                usage=sdk_usage(1000, 500),
            )
        ]
    )
    with pytest.raises(DecisionError) as info:
        decider.decide(context())
    assert info.value.usage == Usage(
        input_tokens=1000, output_tokens=500, cost_usd=Decimal("0.007")
    )
    lowered = str(info.value).lower()
    assert "max_tokens" in lowered or "abgeschnitten" in lowered


@pytest.mark.parametrize("stop_reason", ["stop_sequence", "pause_turn", None])
def test_other_stop_reason_is_decision_error(stop_reason: str | None) -> None:
    decider, _, _ = make_decider(
        [message([tool_use("left_click", {"coordinate": [10, 20]})], stop_reason=stop_reason)]
    )
    with pytest.raises(DecisionError):
        decider.decide(context())


def test_refusal_becomes_request_input_naming_category() -> None:
    decider, _, _ = make_decider(
        [
            message(
                [text("Dabei kann ich nicht helfen.")],
                stop_reason="refusal",
                stop_details={"type": "refusal", "category": "cyber"},
            )
        ]
    )
    action = decider.decide(context()).action
    assert isinstance(action, RequestInput)
    assert "abgelehnt" in action.question.lower()
    assert "cyber" in action.question


def test_refusal_without_stop_details_becomes_request_input() -> None:
    decider, _, _ = make_decider([message([], stop_reason="refusal")])
    action = decider.decide(context()).action
    assert isinstance(action, RequestInput)
    assert "abgelehnt" in action.question.lower()


def test_refusal_never_executes_contained_tool_use() -> None:
    decider, _, _ = make_decider(
        [
            message(
                [tool_use("left_click", {"coordinate": [10, 20]})],
                stop_reason="refusal",
                stop_details={"type": "refusal", "category": "bio"},
            )
        ]
    )
    assert isinstance(decider.decide(context()).action, RequestInput)


def test_context_window_exceeded_is_fatal() -> None:
    decider, _, _ = make_decider(
        [
            message(
                [tool_use("left_click", {"coordinate": [10, 20]})],
                stop_reason="model_context_window_exceeded",
            )
        ]
    )
    with pytest.raises(ClaudeFatalError):
        decider.decide(context())


# --- Antwort ohne tool_use (Abschnitt 5, Punkt 3; Garantie 7) -------------------------------


def test_text_only_answer_becomes_request_input() -> None:
    decider, _, _ = make_decider(
        [message([text("Soll ich wirklich löschen?")], stop_reason="end_turn")]
    )
    assert decider.decide(context()).action == RequestInput(question="Soll ich wirklich löschen?")


def test_text_blocks_are_joined_with_blank_line() -> None:
    decider, _, _ = make_decider(
        [message([text("Erster Teil."), thinking(), text("Zweiter Teil.")], stop_reason="end_turn")]
    )
    assert decider.decide(context()).action == RequestInput(
        question="Erster Teil.\n\nZweiter Teil."
    )


def test_text_claiming_success_never_becomes_finish() -> None:
    decider, _, _ = make_decider(
        [message([text("Fertig! Die Aufgabe ist erfolgreich erledigt.")], stop_reason="end_turn")]
    )
    action = decider.decide(context()).action
    assert not isinstance(action, Finish)
    assert isinstance(action, RequestInput)


@pytest.mark.parametrize(
    "content",
    [
        [],
        [thinking()],
        [redacted()],
        [thinking(), redacted()],
        [text("")],
        [text("   ")],
        [text("\n\t")],
        [text(" "), thinking(), text("\n")],
    ],
    ids=[
        "leer",
        "nur-thinking",
        "nur-redacted",
        "thinking-und-redacted",
        "leerer-text",
        "nur-leerzeichen",
        "nur-umbruch-tab",
        "mehrere-leerraum-texte",
    ],
)
def test_empty_answer_is_decision_error_with_usage(content: list[dict[str, object]]) -> None:
    decider, _, _ = make_decider(
        [message(content, stop_reason="end_turn", usage=sdk_usage(1000, 500))]
    )
    with pytest.raises(DecisionError) as info:
        decider.decide(context())
    assert info.value.usage == Usage(
        input_tokens=1000, output_tokens=500, cost_usd=sonnet_cost(1000, 500)
    )
    assert "leer" in str(info.value).lower()


@pytest.mark.parametrize("blank", ["   ", "\n\t", " \n \t "])
def test_whitespace_only_text_is_decision_error_not_request_input(blank: str) -> None:
    """Spezifikation 12.2: Text nur aus Leerraum gilt als leer."""
    decider, _, _ = make_decider([message([text(blank)], stop_reason="end_turn")])
    with pytest.raises(DecisionError):
        decider.decide(context())


# --- screenshot (Abschnitt 5, Punkt 5) -----------------------------------------------------


def test_screenshot_is_answered_and_claude_is_asked_again() -> None:
    decider, client, _ = make_decider(
        [
            message([tool_use("screenshot", {}, block_id="toolu_s")], usage=sdk_usage(1000, 100)),
            message(
                [tool_use("left_click", {"coordinate": [10, 20]}, block_id="toolu_c")],
                usage=sdk_usage(2000, 300),
            ),
        ]
    )
    decision = decider.decide(context())
    assert decision.action == Click(point=_p(21, 41))
    assert len(client.requests) == 2
    assert decision.usage == Usage(
        input_tokens=3000, output_tokens=400, cost_usd=sonnet_cost(3000, 400)
    )


def test_second_screenshot_in_one_decide_is_decision_error() -> None:
    decider, client, _ = make_decider(
        [
            message([tool_use("screenshot", {}, block_id="toolu_s1")], usage=sdk_usage(1000, 100)),
            message([tool_use("screenshot", {}, block_id="toolu_s2")], usage=sdk_usage(2000, 300)),
            message([tool_use("left_click", {"coordinate": [10, 20]})]),
        ]
    )
    with pytest.raises(DecisionError) as info:
        decider.decide(context())
    assert len(client.requests) == 2, "höchstens ein Nachfragen pro decide"
    # Garantie 6: bei screenshot zählt die Summe beider Requests.
    assert info.value.usage == Usage(
        input_tokens=3000, output_tokens=400, cost_usd=sonnet_cost(3000, 400)
    )


def test_screenshot_limit_is_per_decide_not_per_run() -> None:
    decider, client, _ = make_decider(
        [
            message([tool_use("screenshot", {}, block_id="toolu_s1")]),
            message([tool_use("left_click", {"coordinate": [10, 20]}, block_id="toolu_c1")]),
            message([tool_use("screenshot", {}, block_id="toolu_s2")]),
            message([tool_use("left_click", {"coordinate": [30, 40]}, block_id="toolu_c2")]),
        ]
    )
    first = decider.decide(context())
    second = decider.decide(context([step(1, first.action, StepOutcome.EXECUTED)]))
    assert second.action == Click(point=_p(61, 81))
    assert len(client.requests) == 4
