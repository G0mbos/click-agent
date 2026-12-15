"""Schritte aus rohen Eingaben (click_agent.recording.to_steps).

Unit (Regeln 1 bis 8 des Auftrags), Randfälle, Property-based (Text-Zusammenfassung, BackSpace,
keine Zusammenfassung von Wiederholungen, Reihenfolge erhalten).
"""

from __future__ import annotations

from typing import Literal

import pytest
from hypothesis import given
from hypothesis import strategies as st
from recording_helpers import click, key, keys_at, keystep, press, typed

from click_agent.recording import Step, to_steps

# --- Regel 8: leere Eingabe -----------------------------------------------------------------------


def test_empty_input_gives_empty_list() -> None:
    assert to_steps([]) == []


# --- Regel 1: reine Modifier-Tasten ---------------------------------------------------------------

_MODIFIER_KEYSYMS = [
    "Control_L",
    "Control_R",
    "Shift_L",
    "Shift_R",
    "Alt_L",
    "Alt_R",
    "Super_L",
    "Super_R",
    "ISO_Level3_Shift",
    "Caps_Lock",
]


@pytest.mark.parametrize("keysym", _MODIFIER_KEYSYMS)
def test_pure_modifier_key_gives_no_step(keysym: str) -> None:
    assert to_steps([key(0.0, keysym)]) == []


@pytest.mark.parametrize("keysym", _MODIFIER_KEYSYMS)
def test_pure_modifier_key_with_modifiers_gives_no_step(keysym: str) -> None:
    assert to_steps([key(0.0, keysym, "ctrl", "shift")]) == []


def test_modifier_key_inside_typing_does_not_split_text() -> None:
    events = [key(0.0, "a"), key(0.1, "Shift_L"), key(0.2, "B", "shift"), key(0.3, "c")]
    assert to_steps(events) == [typed("aBc")]


# --- Regel 2: druckbare Zeichen werden ein type-Schritt -------------------------------------------

_PRINTABLE = [
    ("a", "a"),
    ("z", "z"),
    ("A", "A"),
    ("Z", "Z"),
    ("0", "0"),
    ("9", "9"),
    ("adiaeresis", "ä"),
    ("Adiaeresis", "Ä"),
    ("odiaeresis", "ö"),
    ("Odiaeresis", "Ö"),
    ("udiaeresis", "ü"),
    ("Udiaeresis", "Ü"),
    ("ssharp", "ß"),
    ("space", " "),
    ("KP_0", "0"),
    ("KP_1", "1"),
    ("KP_5", "5"),
    ("KP_9", "9"),
    ("KP_Decimal", "."),
    ("period", "."),
    ("comma", ","),
    ("minus", "-"),
    ("slash", "/"),
    ("EuroSign", "€"),
]


@pytest.mark.parametrize(("keysym", "char"), _PRINTABLE)
def test_printable_keysym_becomes_its_character(keysym: str, char: str) -> None:
    assert to_steps([key(0.0, keysym)]) == [typed(char)]


def test_consecutive_printable_keys_become_one_type_step() -> None:
    events = keys_at(0.0, "K", "a", "s", "s", "a")
    assert to_steps(events) == [typed("Kassa")]


def test_amount_with_comma_and_euro_is_one_text() -> None:
    events = keys_at(0.0, "8", "comma", "5", "0", "space", "EuroSign")
    assert to_steps(events) == [typed("8,50 €")]


def test_keypad_amount_uses_period_for_decimal() -> None:
    events = keys_at(0.0, "KP_1", "KP_2", "KP_Decimal", "KP_3", "KP_0")
    assert to_steps(events) == [typed("12.30")]


def test_shift_alone_keeps_printable_character_as_text() -> None:
    events = [key(0.0, "K", "shift"), key(0.1, "a"), key(0.2, "Adiaeresis", "shift")]
    assert to_steps(events) == [typed("KaÄ")]


def test_umlaut_word_is_text() -> None:
    events = keys_at(0.0, "G", "e", "b", "udiaeresis", "h", "r")
    assert to_steps(events) == [typed("Gebühr")]


# --- Regel 3: BackSpace ---------------------------------------------------------------------------


def test_backspace_inside_typing_removes_last_character() -> None:
    events = keys_at(0.0, "K", "a", "s", "x", "BackSpace", "s", "a")
    assert to_steps(events) == [typed("Kassa")]


def test_backspace_removing_all_text_drops_the_step() -> None:
    events = keys_at(0.0, "a", "b", "BackSpace", "BackSpace")
    assert to_steps(events) == []


def test_typing_after_text_was_deleted_starts_fresh() -> None:
    events = keys_at(0.0, "a", "BackSpace", "b")
    assert to_steps(events) == [typed("b")]


def test_backspace_without_running_text_is_key() -> None:
    assert to_steps([key(0.0, "BackSpace")]) == [keystep("BackSpace")]


def test_backspace_after_emptied_text_is_key() -> None:
    """Nach `a`, BackSpace ist der Schritt entfallen; ein weiteres BackSpace ist eine Taste."""
    events = keys_at(0.0, "a", "BackSpace", "BackSpace")
    assert to_steps(events) == [keystep("BackSpace")]


def test_backspace_after_tab_does_not_edit_earlier_text() -> None:
    events = keys_at(0.0, "a", "b", "Tab", "BackSpace")
    assert to_steps(events) == [typed("ab"), keystep("Tab"), keystep("BackSpace")]


def test_backspace_after_click_does_not_edit_earlier_text() -> None:
    events = [key(0.0, "a"), press(0.5, 10, 10, bild="s001.png"), key(1.0, "BackSpace")]
    assert to_steps(events) == [typed("a"), click(10, 10, "s001.png"), keystep("BackSpace")]


def test_ctrl_backspace_is_key_and_keeps_text() -> None:
    events = [key(0.0, "a"), key(0.1, "b"), key(0.2, "BackSpace", "ctrl")]
    assert to_steps(events) == [typed("ab"), keystep("ctrl+BackSpace")]


# --- Regel 4: andere Tasten und Tastenkombinationen -----------------------------------------------


@pytest.mark.parametrize(
    "keysym",
    [
        "Tab",
        "Return",
        "Escape",
        "Up",
        "Down",
        "Left",
        "Right",
        "F1",
        "F4",
        "F12",
        "Delete",
        "Home",
        "End",
        "Page_Down",
        "KP_Enter",
    ],
)
def test_non_printable_key_is_key_step_with_keysym(keysym: str) -> None:
    assert to_steps([key(0.0, keysym)]) == [keystep(keysym)]


@pytest.mark.parametrize(
    ("event", "expected"),
    [
        (("i", "ctrl"), "ctrl+i"),
        (("I", "ctrl", "shift"), "ctrl+shift+i"),
        (("S", "ctrl", "shift"), "ctrl+shift+s"),
        (("a", "alt"), "alt+a"),
        (("e", "super"), "super+e"),
        (("x", "super", "shift", "alt", "ctrl"), "ctrl+alt+shift+super+x"),
        (("F4", "alt"), "alt+F4"),
        (("Tab", "shift"), "shift+Tab"),
        (("ISO_Left_Tab", "shift"), "shift+Tab"),
        (("Return", "shift"), "shift+Return"),
        (("Tab", "ctrl"), "ctrl+Tab"),
        (("space", "ctrl"), "ctrl+space"),
        (("1", "alt"), "alt+1"),
        (("KP_1", "ctrl"), "ctrl+KP_1"),
    ],
)
def test_key_combination_format(event: tuple[str, ...], expected: str) -> None:
    keysym, *mods = event
    assert to_steps([key(0.0, keysym, *mods)]) == [keystep(expected)]


def test_ctrl_letter_ends_running_text() -> None:
    events = [key(0.0, "a"), key(0.1, "c", "ctrl"), key(0.2, "b")]
    assert to_steps(events) == [typed("a"), keystep("ctrl+c"), typed("b")]


def test_tab_between_texts_splits_them() -> None:
    events = keys_at(0.0, "K", "a", "Tab", "8", "comma", "5", "Return")
    assert to_steps(events) == [typed("Ka"), keystep("Tab"), typed("8,5"), keystep("Return")]


# --- Regel 5: Wiederholungen bleiben einzelne Schritte --------------------------------------------


def test_repeated_tab_is_not_merged() -> None:
    assert to_steps(keys_at(0.0, "Tab", "Tab", "Tab")) == [keystep("Tab")] * 3


def test_repeated_ctrl_combination_is_not_merged() -> None:
    events = [key(0.0, "z", "ctrl"), key(0.1, "z", "ctrl")]
    assert to_steps(events) == [keystep("ctrl+z")] * 2


# --- Regel 6: Mausklicks --------------------------------------------------------------------------


def test_left_click_is_click_with_coordinates_and_image() -> None:
    assert to_steps([press(0.0, 412, 233, 1, "s001.png")]) == [click(412, 233, "s001.png")]


def test_left_click_without_image() -> None:
    assert to_steps([press(0.0, 0, 0, 1, None)]) == [click(0, 0, None)]


def test_right_click_is_right_click() -> None:
    assert to_steps([press(0.0, 50, 60, 3, "s002.png")]) == [
        Step(kind="right_click", x=50, y=60, bild="s002.png")
    ]


def test_middle_click_is_ignored() -> None:
    assert to_steps([press(0.0, 50, 60, 2, "s003.png")]) == []


def test_two_fast_close_left_clicks_are_double_click_of_first() -> None:
    events = [press(1.0, 100, 200, 1, "s001.png"), press(1.25, 103, 200, 1, "s002.png")]
    assert to_steps(events) == [Step(kind="double_click", x=100, y=200, bild="s001.png")]


def test_double_click_tolerates_exactly_four_pixels() -> None:
    events = [press(1.0, 100, 200, 1, "s001.png"), press(1.1, 100, 204, 1, "s002.png")]
    assert to_steps(events) == [Step(kind="double_click", x=100, y=200, bild="s001.png")]


def test_left_clicks_too_far_apart_in_space_are_two_clicks() -> None:
    events = [press(1.0, 100, 200, 1, "s001.png"), press(1.1, 110, 200, 1, "s002.png")]
    assert to_steps(events) == [click(100, 200, "s001.png"), click(110, 200, "s002.png")]


def test_left_clicks_five_pixels_apart_are_two_clicks() -> None:
    events = [press(1.0, 100, 200, 1, "s001.png"), press(1.1, 105, 200, 1, "s002.png")]
    assert to_steps(events) == [click(100, 200, "s001.png"), click(105, 200, "s002.png")]


def test_left_clicks_too_far_apart_in_time_are_two_clicks() -> None:
    events = [press(1.0, 100, 200, 1, "s001.png"), press(1.6, 100, 200, 1, "s002.png")]
    assert to_steps(events) == [click(100, 200, "s001.png"), click(100, 200, "s002.png")]


def test_left_then_right_click_is_not_double_click() -> None:
    events = [press(1.0, 100, 200, 1, "s001.png"), press(1.1, 100, 200, 3, "s002.png")]
    assert to_steps(events) == [
        click(100, 200, "s001.png"),
        Step(kind="right_click", x=100, y=200, bild="s002.png"),
    ]


def test_two_fast_right_clicks_stay_two_right_clicks() -> None:
    events = [press(1.0, 10, 20, 3), press(1.1, 10, 20, 3)]
    assert to_steps(events) == [Step(kind="right_click", x=10, y=20)] * 2


def test_key_between_two_fast_clicks_prevents_double_click() -> None:
    events = [press(1.0, 10, 20, 1), key(1.05, "Tab"), press(1.1, 10, 20, 1)]
    assert to_steps(events) == [click(10, 20), keystep("Tab"), click(10, 20)]


@pytest.mark.parametrize(("button", "richtung"), [(4, "up"), (5, "down")])
def test_single_wheel_event_is_scroll(button: int, richtung: Literal["up", "down"]) -> None:
    assert to_steps([press(0.0, 300, 400, button)]) == [
        Step(kind="scroll", x=300, y=400, richtung=richtung, anzahl=1)
    ]


def test_consecutive_wheel_events_at_same_place_are_merged() -> None:
    events = [press(0.0, 300, 400, 5), press(0.05, 300, 400, 5), press(0.1, 300, 400, 5)]
    assert to_steps(events) == [Step(kind="scroll", x=300, y=400, richtung="down", anzahl=3)]


def test_wheel_events_within_twenty_pixels_are_merged_at_first_position() -> None:
    events = [press(0.0, 300, 400, 4), press(0.05, 310, 405, 4), press(0.1, 315, 410, 4)]
    assert to_steps(events) == [Step(kind="scroll", x=300, y=400, richtung="up", anzahl=3)]


def test_wheel_events_far_apart_are_separate_scrolls() -> None:
    events = [press(0.0, 300, 400, 5), press(0.05, 500, 400, 5)]
    assert to_steps(events) == [
        Step(kind="scroll", x=300, y=400, richtung="down", anzahl=1),
        Step(kind="scroll", x=500, y=400, richtung="down", anzahl=1),
    ]


def test_wheel_direction_change_starts_new_scroll() -> None:
    events = [press(0.0, 300, 400, 5), press(0.1, 300, 400, 5), press(0.2, 300, 400, 4)]
    assert to_steps(events) == [
        Step(kind="scroll", x=300, y=400, richtung="down", anzahl=2),
        Step(kind="scroll", x=300, y=400, richtung="up", anzahl=1),
    ]


def test_wheel_events_separated_by_key_are_not_merged() -> None:
    events = [press(0.0, 300, 400, 5), key(0.1, "Tab"), press(0.2, 300, 400, 5)]
    assert to_steps(events) == [
        Step(kind="scroll", x=300, y=400, richtung="down", anzahl=1),
        keystep("Tab"),
        Step(kind="scroll", x=300, y=400, richtung="down", anzahl=1),
    ]


def test_merged_scroll_keeps_image_of_first_event() -> None:
    events = [press(0.0, 300, 400, 5, "s004.png"), press(0.1, 300, 400, 5, "s005.png")]
    assert to_steps(events) == [
        Step(kind="scroll", x=300, y=400, bild="s004.png", richtung="down", anzahl=2)
    ]


# --- Regel 7: Klick beendet Text, Reihenfolge, Sortierung -----------------------------------------


def test_click_ends_running_text() -> None:
    events = [
        *keys_at(0.0, "a", "b"),
        press(1.0, 5, 5, 1, "s001.png"),
        *keys_at(2.0, "c", "d"),
    ]
    assert to_steps(events) == [typed("ab"), click(5, 5, "s001.png"), typed("cd")]


def test_scroll_ends_running_text() -> None:
    events = [key(0.0, "a"), press(1.0, 5, 5, 5), key(2.0, "b")]
    assert to_steps(events) == [
        typed("a"),
        Step(kind="scroll", x=5, y=5, richtung="down", anzahl=1),
        typed("b"),
    ]


def test_realistic_booking_sequence_keeps_order() -> None:
    events = [
        press(0.0, 412, 233, 1, "s001.png"),
        *keys_at(1.0, "0", "3", "period", "1", "1"),
        key(2.0, "Tab"),
        *keys_at(3.0, "K", "minus", "0", "8"),
        key(4.0, "Tab"),
        key(4.5, "Tab"),
        press(5.0, 600, 300, 3, "s002.png"),
        key(6.0, "Return"),
    ]
    assert to_steps(events) == [
        click(412, 233, "s001.png"),
        typed("03.11"),
        keystep("Tab"),
        typed("K-08"),
        keystep("Tab"),
        keystep("Tab"),
        Step(kind="right_click", x=600, y=300, bild="s002.png"),
        keystep("Return"),
    ]


def test_unsorted_times_are_rejected() -> None:
    with pytest.raises(ValueError, match=r"."):
        to_steps([key(1.0, "a"), key(0.5, "b")])


def test_unsorted_times_with_clicks_are_rejected() -> None:
    with pytest.raises(ValueError, match=r"."):
        to_steps([press(2.0, 1, 1), key(3.0, "a"), press(2.5, 1, 1)])


def test_equal_times_are_accepted() -> None:
    assert to_steps([key(1.0, "a"), key(1.0, "b")]) == [typed("ab")]


# --- Property-based -------------------------------------------------------------------------------

_PRINTABLE_ST = st.sampled_from(_PRINTABLE)
_NON_PRINTABLE_ST = st.sampled_from(["Tab", "Return", "Escape", "Up", "F5", "Delete", "End"])


@given(st.lists(_PRINTABLE_ST, min_size=1, max_size=40))
def test_printable_sequence_is_exactly_one_type_step(chars: list[tuple[str, str]]) -> None:
    events = keys_at(0.0, *(keysym for keysym, _ in chars))
    assert to_steps(events) == [typed("".join(char for _, char in chars))]


@given(st.lists(st.one_of(_PRINTABLE_ST, st.just(("BackSpace", ""))), max_size=40))
def test_backspace_semantics_match_model(ops: list[tuple[str, str]]) -> None:
    """Modell: BackSpace löscht im laufenden Text; leerer Text entfällt; sonst Taste BackSpace."""
    expected: list[Step] = []
    running: str | None = None
    for keysym, char in ops:
        if keysym != "BackSpace":
            running = (running or "") + char
            continue
        if running:
            running = running[:-1] or None
        else:
            expected.append(keystep("BackSpace"))
    if running:
        expected.append(typed(running))
    events = keys_at(0.0, *(keysym for keysym, _ in ops))
    assert to_steps(events) == expected


@given(_NON_PRINTABLE_ST, st.integers(min_value=1, max_value=30))
def test_repetitions_are_never_merged(keysym: str, count: int) -> None:
    events = keys_at(0.0, *([keysym] * count))
    assert to_steps(events) == [keystep(keysym)] * count


@given(st.lists(st.tuples(st.integers(0, 2000), st.integers(0, 2000)), max_size=15))
def test_slow_left_clicks_each_become_one_click_in_order(points: list[tuple[int, int]]) -> None:
    events = [press(1.0 * i, x, y, 1, f"s{i:03d}.png") for i, (x, y) in enumerate(points)]
    assert to_steps(events) == [click(x, y, f"s{i:03d}.png") for i, (x, y) in enumerate(points)]


@given(st.lists(st.sampled_from(_MODIFIER_KEYSYMS), max_size=20))
def test_only_modifier_keys_give_no_steps(keysyms: list[str]) -> None:
    assert to_steps(keys_at(0.0, *keysyms)) == []


@given(st.lists(st.one_of(_PRINTABLE_ST, st.tuples(_NON_PRINTABLE_ST, st.none())), max_size=30))
def test_text_and_keys_interleave_in_order(items: list[tuple[str, str | None]]) -> None:
    expected: list[Step] = []
    running = ""
    for keysym, char in items:
        if char is None:
            if running:
                expected.append(typed(running))
                running = ""
            expected.append(keystep(keysym))
        else:
            running += char
    if running:
        expected.append(typed(running))
    assert to_steps(keys_at(0.0, *(keysym for keysym, _ in items))) == expected
