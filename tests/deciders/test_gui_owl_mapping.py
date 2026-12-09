"""Aktionsabbildung GUI-Owl → Laufkern (docs/SPEC-GUI-OWL-ADAPTER.md, Abschnitt 6, Tabelle).

Bildschirm 1280x800 (keine Verkleinerung): normalisiert 500 → 640 (x) bzw. 400 (y).
Abbildungsfehler sind `DecisionError` ohne Nachfrage (Nachfragen gibt es nur bei Formatfehlern).
"""

from __future__ import annotations

import pytest
from gui_owl_fakes import answer, call, completion, context, make_decider, reply, screen_1280, step

from click_agent.core.protocols import DecisionError, StepOutcome
from click_agent.deciders.gui_owl import GuiOwlConfig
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

CENTER = [500, 500]


def _decide(action: str, **arguments: object) -> Action:
    decider, _, _ = make_decider([completion(reply("Do it.", call(action, **arguments)))])
    return decider.decide(context()).action


def _rejects(action: str, **arguments: object) -> int:
    """Erwartet `DecisionError` und gibt die Zahl der Requests zurück."""
    decider, client, _ = make_decider([completion(reply("Do it.", call(action, **arguments)))] * 3)
    with pytest.raises(DecisionError):
        decider.decide(context())
    return len(client.requests)


# --- Klicks ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("action", "button", "count"),
    [
        ("left_click", "left", 1),
        ("right_click", "right", 1),
        ("middle_click", "middle", 1),
        ("double_click", "left", 2),
        ("triple_click", "left", 3),
    ],
)
def test_clicks_map_to_click(action: str, button: str, count: int) -> None:
    result = _decide(action, coordinate=CENTER)
    assert result == Click.model_validate(
        {"point": {"x": 640, "y": 400}, "button": button, "count": count}
    )


@pytest.mark.parametrize(
    "coordinate",
    [
        pytest.param(None, id="fehlt"),
        pytest.param([1001, 0], id="zu-gross"),
        pytest.param([-1, 5], id="negativ"),
        pytest.param([1.5, 5], id="kommazahl"),
        pytest.param([5], id="ein-wert"),
        pytest.param("5, 5", id="text"),
    ],
)
def test_click_with_bad_coordinate_is_decision_error(coordinate: object) -> None:
    arguments: dict[str, object] = {} if coordinate is None else {"coordinate": coordinate}
    assert _rejects("left_click", **arguments) == 1


def test_mouse_move_is_not_supported() -> None:
    assert _rejects("mouse_move", coordinate=CENTER) == 1


# --- Ziehen ----------------------------------------------------------------------------------


def test_drag_without_previous_mouse_position_is_decision_error() -> None:
    assert _rejects("left_click_drag", coordinate=[750, 250]) == 1


def test_drag_starts_at_last_click() -> None:
    decider, _, _ = make_decider(
        [
            answer("Click.", "left_click", coordinate=CENTER),
            answer("Drag.", "left_click_drag", coordinate=[750, 250]),
        ]
    )
    first = decider.decide(context())
    second = decider.decide(context([step(1, first.action, StepOutcome.EXECUTED)]))
    assert second.action == Drag(start=Point(x=640, y=400), end=Point(x=960, y=200))


def test_drag_starts_at_end_of_previous_drag() -> None:
    decider, _, _ = make_decider(
        [
            answer("Click.", "left_click", coordinate=[100, 100]),
            answer("Drag.", "left_click_drag", coordinate=[500, 500]),
            answer("Drag again.", "left_click_drag", coordinate=[750, 750]),
        ]
    )
    first = decider.decide(context())
    history = [step(1, first.action, StepOutcome.EXECUTED)]
    second = decider.decide(context(history))
    history.append(step(2, second.action, StepOutcome.EXECUTED))
    third = decider.decide(context(history))
    assert third.action == Drag(start=Point(x=640, y=400), end=Point(x=960, y=600))


def test_drag_starts_at_last_scroll_point() -> None:
    decider, _, _ = make_decider(
        [
            answer("Scroll.", "scroll", coordinate=[250, 250], pixels=-3),
            answer("Drag.", "left_click_drag", coordinate=[500, 500]),
        ]
    )
    first = decider.decide(context())
    second = decider.decide(context([step(1, first.action, StepOutcome.EXECUTED)]))
    assert second.action == Drag(start=Point(x=320, y=200), end=Point(x=640, y=400))


def test_drag_without_coordinate_is_decision_error() -> None:
    decider, _, _ = make_decider(
        [answer("Click.", "left_click", coordinate=CENTER), answer("Drag.", "left_click_drag")]
    )
    first = decider.decide(context())
    with pytest.raises(DecisionError):
        decider.decide(context([step(1, first.action, StepOutcome.EXECUTED)]))


def test_mouse_position_does_not_survive_a_new_run() -> None:
    """Leere Historie = neuer Lauf: Die Mausposition des alten Laufs gilt nicht mehr."""
    decider, _, _ = make_decider(
        [
            answer("Click.", "left_click", coordinate=CENTER),
            answer("Drag.", "left_click_drag", coordinate=[750, 250]),
        ]
    )
    decider.decide(context())
    with pytest.raises(DecisionError):
        decider.decide(context())


# --- Scrollen --------------------------------------------------------------------------------


def test_scroll_positive_pixels_scrolls_up() -> None:
    assert _decide("scroll", coordinate=CENTER, pixels=5) == Scroll(
        point=Point(x=640, y=400), dx=0, dy=-5
    )


def test_scroll_negative_pixels_scrolls_down() -> None:
    assert _decide("scroll", coordinate=[250, 750], pixels=-3) == Scroll(
        point=Point(x=320, y=600), dx=0, dy=3
    )


def test_scroll_without_coordinate_and_mouse_position_uses_screen_center() -> None:
    assert _decide("scroll", pixels=-2) == Scroll(point=Point(x=640, y=400), dx=0, dy=2)


def test_scroll_without_coordinate_uses_last_mouse_position() -> None:
    decider, _, _ = make_decider(
        [
            answer("Click.", "left_click", coordinate=[100, 200]),
            answer("Scroll.", "scroll", pixels=4),
        ]
    )
    first = decider.decide(context())
    second = decider.decide(context([step(1, first.action, StepOutcome.EXECUTED)]))
    assert second.action == Scroll(point=Point(x=128, y=160), dx=0, dy=-4)


@pytest.mark.parametrize(
    "arguments",
    [
        pytest.param({"pixels": 0}, id="null"),
        pytest.param({}, id="fehlt"),
        pytest.param({"pixels": 1.5}, id="kommazahl"),
        pytest.param({"pixels": "3"}, id="text"),
        pytest.param({"pixels": True}, id="bool"),
        pytest.param({"pixels": 3, "coordinate": [2000, 1]}, id="punkt-ausserhalb"),
    ],
)
def test_bad_scroll_is_decision_error(arguments: dict[str, object]) -> None:
    assert _rejects("scroll", **arguments) == 1


def test_hscroll_positive_pixels_scrolls_right() -> None:
    assert _decide("hscroll", coordinate=CENTER, pixels=3) == Scroll(
        point=Point(x=640, y=400), dx=3, dy=0
    )


def test_hscroll_negative_pixels_scrolls_left_at_center() -> None:
    assert _decide("hscroll", pixels=-2) == Scroll(point=Point(x=640, y=400), dx=-2, dy=0)


def test_hscroll_zero_is_decision_error() -> None:
    assert _rejects("hscroll", pixels=0) == 1


# --- Text, Tasten, Warten --------------------------------------------------------------------


def test_type_maps_to_type_text() -> None:
    assert _decide("type", text="Hallo Welt") == TypeText(text="Hallo Welt")


@pytest.mark.parametrize("arguments", [{}, {"text": ""}, {"text": 5}])
def test_bad_type_is_decision_error(arguments: dict[str, object]) -> None:
    assert _rejects("type", **arguments) == 1


@pytest.mark.parametrize(
    ("keys", "expected"),
    [
        (["ctrl+c"], ("ctrl", "c")),
        (["ctrl", "c"], ("ctrl", "c")),
        (["Return"], ("enter",)),
        (["ctrl+shift+t"], ("ctrl", "shift", "t")),
        (["escape"], ("escape",)),
    ],
)
def test_key_maps_to_key_chord(keys: list[str], expected: tuple[str, ...]) -> None:
    assert _decide("key", keys=keys) == Key(keys=expected)


@pytest.mark.parametrize(
    "arguments",
    [
        pytest.param({"keys": ["ctrl+foobar"]}, id="unbekannt-im-akkord"),
        pytest.param({"keys": ["hyperkey"]}, id="unbekannt"),
        pytest.param({"keys": []}, id="leer"),
        pytest.param({}, id="fehlt"),
        pytest.param({"keys": "ctrl+c"}, id="kein-array"),
        pytest.param({"keys": ["ctrl+ctrl"]}, id="doppelt"),
    ],
)
def test_bad_key_is_decision_error(arguments: dict[str, object]) -> None:
    assert _rejects("key", **arguments) == 1


def test_wait_uses_time() -> None:
    assert _decide("wait", time=2) == Wait(seconds=2)


def test_wait_without_time_waits_one_second() -> None:
    assert _decide("wait") == Wait(seconds=1)


@pytest.mark.parametrize("seconds", [0, -1, "zwei"])
def test_bad_wait_time_is_decision_error(seconds: object) -> None:
    assert _rejects("wait", time=seconds) == 1


# --- Ende und Rückfrage ----------------------------------------------------------------------


@pytest.mark.parametrize("status", ["success", "failure"])
def test_terminate_maps_to_finish_with_action_text(status: str) -> None:
    decider, _, _ = make_decider([answer("The task is done.", "terminate", status=status)])
    decision = decider.decide(context())
    assert decision.action == Finish.model_validate(
        {"claimed": status, "reason": "The task is done."}
    )


@pytest.mark.parametrize("arguments", [{}, {"status": "maybe"}])
def test_bad_terminate_status_is_decision_error(arguments: dict[str, object]) -> None:
    assert _rejects("terminate", **arguments) == 1


def test_answer_maps_to_successful_finish_with_text() -> None:
    assert _decide("answer", text="Das Ergebnis ist 42.") == Finish(
        claimed="success", reason="Das Ergebnis ist 42."
    )


def test_interact_maps_to_request_input() -> None:
    assert _decide("interact", text="Welches Konto?") == RequestInput(question="Welches Konto?")


@pytest.mark.parametrize("arguments", [{}, {"text": ""}])
def test_interact_without_question_is_decision_error(arguments: dict[str, object]) -> None:
    assert _rejects("interact", **arguments) == 1


def test_coordinates_use_screen_size_of_the_observation() -> None:
    decider, _, _ = make_decider(
        [answer("Click.", "left_click", coordinate=[1000, 1000])], GuiOwlConfig()
    )
    decision = decider.decide(context(screen=screen_1280()))
    assert decision.action == Click(point=Point(x=1279, y=799))


# --- Grenzwerte beim Scrollen und bei Tasten (Abschnitt 6, Tabelle) ----------------------------


@pytest.mark.parametrize(
    ("action", "pixels", "expected"),
    [
        pytest.param("scroll", 1, Scroll(point=Point(x=640, y=400), dx=0, dy=-1), id="scroll+1"),
        pytest.param("scroll", -1, Scroll(point=Point(x=640, y=400), dx=0, dy=1), id="scroll-1"),
        pytest.param("hscroll", 1, Scroll(point=Point(x=640, y=400), dx=1, dy=0), id="hscroll+1"),
        pytest.param("hscroll", -1, Scroll(point=Point(x=640, y=400), dx=-1, dy=0), id="hscroll-1"),
    ],
)
def test_smallest_scroll_amount_is_valid_with_correct_direction(
    action: str, pixels: int, expected: Scroll
) -> None:
    """Nur 0 ist verboten; ±1 Raste ist der kleinste gültige Wert."""
    assert _decide(action, coordinate=CENTER, pixels=pixels) == expected


@pytest.mark.parametrize("action", ["scroll", "hscroll"])
@pytest.mark.parametrize(
    "arguments",
    [
        pytest.param({"pixels": 0}, id="null"),
        pytest.param({"pixels": 0.0}, id="null-als-kommazahl"),
        pytest.param({}, id="fehlt"),
        pytest.param({"pixels": None}, id="none"),
        pytest.param({"amount": 3}, id="anderer-schluessel"),
        pytest.param({"clicks": -3}, id="pyautogui-schluessel"),
        pytest.param({"dy": 3}, id="dy-schluessel"),
    ],
)
def test_scroll_amount_must_come_from_nonzero_pixels(
    action: str, arguments: dict[str, object]
) -> None:
    """Die Menge steht nur in `pixels`; fehlt sie oder ist sie 0, ist das ein Abbildungsfehler."""
    assert _rejects(action, coordinate=CENTER, **arguments) == 1


def test_scroll_ignores_other_amount_keys_next_to_pixels() -> None:
    assert _decide("scroll", coordinate=CENTER, pixels=2, amount=9, clicks=7) == Scroll(
        point=Point(x=640, y=400), dx=0, dy=-2
    )


@pytest.mark.parametrize(
    "keys",
    [
        pytest.param("a", id="einzelner-buchstabe-als-text"),
        pytest.param("enter", id="tastenname-als-text"),
        pytest.param("ctrl+c", id="akkord-als-text"),
        pytest.param(5, id="zahl"),
        pytest.param(0, id="null"),
        pytest.param(None, id="none"),
        pytest.param(True, id="bool"),
        pytest.param({"ctrl": True}, id="objekt"),
        pytest.param({}, id="leeres-objekt"),
        pytest.param("", id="leerer-text"),
        pytest.param([], id="leere-liste"),
    ],
)
def test_keys_must_be_a_nonempty_list(keys: object) -> None:
    """`keys` ist laut Abschnitt 6 eine Liste; nur deren Einträge werden an `+` getrennt."""
    assert _rejects("key", keys=keys) == 1


@pytest.mark.parametrize(
    "keys",
    [
        pytest.param([5], id="zahl-in-liste"),
        pytest.param([None], id="none-in-liste"),
        pytest.param([["ctrl", "c"]], id="verschachtelt"),
        pytest.param(["ctrl", 1], id="gemischt"),
        pytest.param([""], id="leerer-eintrag"),
        pytest.param(["ctrl+"], id="plus-am-ende"),
    ],
)
def test_key_list_entries_must_be_known_key_names(keys: list[object]) -> None:
    assert _rejects("key", keys=keys) == 1
