"""Tests für `click_agent.domain.actions` (Spezifikation: docs/SPEC-LAUFKERN.md, 2 und 3).

Geprüft wird nur beobachtbares Verhalten der öffentlichen Namen: Werte der Enums, Validierung,
Normalisierung der Tasten, Unterscheidung über `kind`, Unveränderlichkeit.
"""

from __future__ import annotations

import math
import string
from collections.abc import Callable

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import TypeAdapter, ValidationError

from click_agent.domain.actions import (
    KNOWN_KEYS,
    Action,
    ActionKind,
    Click,
    Drag,
    ExecutableAction,
    Finish,
    Key,
    Point,
    RequestInput,
    Scroll,
    TypeText,
    Wait,
    normalize_key,
)

ACTION_ADAPTER: TypeAdapter[Action] = TypeAdapter(Action)
EXECUTABLE_ADAPTER: TypeAdapter[ExecutableAction] = TypeAdapter(ExecutableAction)

P = Point(x=1, y=2)

EXPECTED_KNOWN_KEYS = frozenset(
    {
        *string.ascii_lowercase,
        *string.digits,
        *(f"f{i}" for i in range(1, 25)),
        "enter",
        "tab",
        "space",
        "backspace",
        "delete",
        "escape",
        "insert",
        "home",
        "end",
        "pageup",
        "pagedown",
        "up",
        "down",
        "left",
        "right",
        "ctrl",
        "alt",
        "shift",
        "super",
        "capslock",
        "printscreen",
        "menu",
        "plus",
        "minus",
        "comma",
        "period",
        "slash",
    }
)


# --- ActionKind --------------------------------------------------------------------------------


def test_action_kind_has_exactly_the_specified_values() -> None:
    # docs/SPEC-BROWSER-TOOLSET.md, Abschnitt 2: `click_ref` und `fill_ref` kommen dazu.
    assert {kind.value for kind in ActionKind} == {
        "click",
        "drag",
        "scroll",
        "type_text",
        "key",
        "wait",
        "request_input",
        "finish",
        "click_ref",
        "fill_ref",
    }


def test_action_kind_values_are_lowercase_member_names() -> None:
    for kind in ActionKind:
        assert kind.value == kind.name.lower()
        assert kind == kind.value  # StrEnum


@pytest.mark.parametrize(
    ("make_action", "kind"),
    [
        (lambda: Click(point=P), ActionKind.CLICK),
        (lambda: Drag(start=P, end=P), ActionKind.DRAG),
        (lambda: Scroll(point=P, dx=0, dy=1), ActionKind.SCROLL),
        (lambda: TypeText(text="a"), ActionKind.TYPE_TEXT),
        (lambda: Key(keys=("enter",)), ActionKind.KEY),
        (lambda: Wait(seconds=1.0), ActionKind.WAIT),
        (lambda: RequestInput(question="?"), ActionKind.REQUEST_INPUT),
        (lambda: Finish(claimed="success", reason="x"), ActionKind.FINISH),
    ],
    ids=["click", "drag", "scroll", "type_text", "key", "wait", "request_input", "finish"],
)
def test_each_action_carries_its_kind(make_action: Callable[[], Action], kind: ActionKind) -> None:
    action = make_action()
    assert action.kind == kind


# --- Diskriminierte Union ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("data", "expected_type"),
    [
        ({"kind": "click", "point": {"x": 1, "y": 2}}, Click),
        ({"kind": "drag", "start": {"x": 1, "y": 2}, "end": {"x": 3, "y": 4}}, Drag),
        ({"kind": "scroll", "point": {"x": 1, "y": 2}, "dx": 0, "dy": -3}, Scroll),
        ({"kind": "type_text", "text": "hallo"}, TypeText),
        ({"kind": "key", "keys": ["ctrl", "s"]}, Key),
        ({"kind": "wait", "seconds": 0.5}, Wait),
        ({"kind": "request_input", "question": "Welches Konto?"}, RequestInput),
        ({"kind": "finish", "claimed": "failure", "reason": "geht nicht"}, Finish),
    ],
)
def test_action_union_selects_type_by_kind(data: dict[str, object], expected_type: type) -> None:
    assert isinstance(ACTION_ADAPTER.validate_python(data), expected_type)


def test_action_union_rejects_unknown_kind() -> None:
    with pytest.raises(ValidationError):
        ACTION_ADAPTER.validate_python({"kind": "shell", "command": "rm -rf /"})


def test_action_union_rejects_missing_kind() -> None:
    with pytest.raises(ValidationError):
        ACTION_ADAPTER.validate_python({"point": {"x": 1, "y": 2}})


@pytest.mark.parametrize(
    "data",
    [
        {"kind": "request_input", "question": "?"},
        {"kind": "finish", "claimed": "success", "reason": "x"},
    ],
)
def test_executable_action_excludes_request_input_and_finish(data: dict[str, object]) -> None:
    assert ACTION_ADAPTER.validate_python(data)  # als Action gültig
    with pytest.raises(ValidationError):
        EXECUTABLE_ADAPTER.validate_python(data)


def test_executable_action_accepts_click() -> None:
    parsed = EXECUTABLE_ADAPTER.validate_python({"kind": "click", "point": {"x": 0, "y": 0}})
    assert isinstance(parsed, Click)


# --- Gemeinsame Eigenschaften ------------------------------------------------------------------


def test_actions_are_frozen() -> None:
    action = Click(point=P)
    with pytest.raises(ValidationError):
        action.count = 2  # type: ignore[misc]


def test_actions_reject_extra_fields() -> None:
    with pytest.raises(ValidationError):
        Click.model_validate({"point": {"x": 1, "y": 2}, "shell": "rm -rf /"})


@pytest.mark.parametrize(
    "make_action",
    [
        lambda: Click(point=P),
        lambda: Drag(start=P, end=P),
        lambda: Scroll(point=P, dx=1, dy=0),
        lambda: TypeText(text="a"),
        lambda: Key(keys=("a",)),
        lambda: Wait(seconds=1.0),
    ],
    ids=["click", "drag", "scroll", "type_text", "key", "wait"],
)
def test_executable_actions_have_optional_expectation(
    make_action: Callable[[], ExecutableAction],
) -> None:
    action = make_action()
    assert action.expectation is None
    data = {**action.model_dump(), "expectation": "Dialog geht auf"}
    assert type(action).model_validate(data).expectation == "Dialog geht auf"


def test_click_accepts_expectation_at_creation() -> None:
    assert Click(point=P, expectation="Menü offen").expectation == "Menü offen"


@pytest.mark.parametrize("action_type", [RequestInput, Finish])
def test_non_executable_actions_have_no_expectation(
    action_type: type[RequestInput] | type[Finish],
) -> None:
    assert "expectation" not in action_type.model_fields


# --- Point ---------------------------------------------------------------------------------------


def test_point_accepts_origin() -> None:
    assert Point(x=0, y=0) == Point(x=0, y=0)


@pytest.mark.parametrize(("x", "y"), [(-1, 0), (0, -1), (-5, -5)])
def test_point_rejects_negative_coordinates(x: int, y: int) -> None:
    with pytest.raises(ValidationError):
        Point(x=x, y=y)


# --- Click -------------------------------------------------------------------------------------


def test_click_defaults_to_single_left_click() -> None:
    action = Click(point=P)
    assert action.button == "left"
    assert action.count == 1


@pytest.mark.parametrize("count", [1, 2, 3])
def test_click_accepts_count_one_to_three(count: int) -> None:
    assert Click(point=P, count=count).count == count


@pytest.mark.parametrize("count", [0, 4, -1])
def test_click_rejects_count_outside_one_to_three(count: int) -> None:
    with pytest.raises(ValidationError):
        Click(point=P, count=count)


@pytest.mark.parametrize("button", ["left", "right", "middle"])
def test_click_accepts_known_buttons(button: str) -> None:
    parsed = Click.model_validate({"point": {"x": 1, "y": 1}, "button": button})
    assert parsed.button == button


def test_click_rejects_unknown_button() -> None:
    with pytest.raises(ValidationError):
        Click.model_validate({"point": {"x": 1, "y": 1}, "button": "back"})


# --- Scroll, TypeText, Wait, RequestInput, Finish ---------------------------------------------


def test_scroll_rejects_zero_movement() -> None:
    with pytest.raises(ValidationError):
        Scroll(point=P, dx=0, dy=0)


@pytest.mark.parametrize(("dx", "dy"), [(1, 0), (0, -1), (-3, 4)])
def test_scroll_accepts_nonzero_movement(dx: int, dy: int) -> None:
    action = Scroll(point=P, dx=dx, dy=dy)
    assert (action.dx, action.dy) == (dx, dy)


def test_type_text_rejects_empty_text() -> None:
    with pytest.raises(ValidationError):
        TypeText(text="")


def test_type_text_keeps_text_unchanged() -> None:
    assert TypeText(text="Hallo\nWelt\t!").text == "Hallo\nWelt\t!"


@pytest.mark.parametrize("seconds", [0.0, -1.0, math.inf, -math.inf, math.nan])
def test_wait_rejects_non_positive_or_non_finite_seconds(seconds: float) -> None:
    with pytest.raises(ValidationError):
        Wait(seconds=seconds)


@pytest.mark.parametrize("seconds", [0.001, 1.0, 10.0, 1000.0])
def test_wait_accepts_positive_finite_seconds(seconds: float) -> None:
    assert Wait(seconds=seconds).seconds == seconds


def test_request_input_rejects_empty_question() -> None:
    with pytest.raises(ValidationError):
        RequestInput(question="")


@pytest.mark.parametrize("claimed", ["success", "failure"])
def test_finish_accepts_success_and_failure(claimed: str) -> None:
    parsed = Finish.model_validate({"claimed": claimed, "reason": "x"})
    assert parsed.claimed == claimed


def test_finish_rejects_other_claims() -> None:
    with pytest.raises(ValidationError):
        Finish.model_validate({"claimed": "maybe", "reason": "x"})


# --- KNOWN_KEYS und normalize_key -----------------------------------------------------------


def test_known_keys_is_exactly_the_specified_set() -> None:
    assert isinstance(KNOWN_KEYS, frozenset)
    assert KNOWN_KEYS == EXPECTED_KNOWN_KEYS


@pytest.mark.parametrize(
    ("alias", "target"),
    [
        ("return", "enter"),
        ("kp_enter", "enter"),
        ("linefeed", "enter"),
        ("control", "ctrl"),
        ("esc", "escape"),
        ("del", "delete"),
        ("cmd", "super"),
        ("win", "super"),
        ("meta", "super"),
        ("option", "alt"),
        ("pgup", "pageup"),
        ("pgdn", "pagedown"),
    ],
)
def test_normalize_key_resolves_aliases(alias: str, target: str) -> None:
    assert normalize_key(alias) == target
    assert normalize_key(alias.upper()) == target
    assert normalize_key(f"  {alias}\t") == target


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("ENTER", "enter"), ("  Ctrl ", "ctrl"), ("F5", "f5"), ("A", "a"), ("Foo", "foo")],
)
def test_normalize_key_strips_and_lowercases(raw: str, expected: str) -> None:
    assert normalize_key(raw) == expected


@pytest.mark.parametrize("name", sorted(EXPECTED_KNOWN_KEYS))
def test_normalize_key_keeps_known_keys(name: str) -> None:
    assert normalize_key(name) == name


@given(st.text(alphabet=string.printable))
def test_normalize_key_is_idempotent(raw: str) -> None:
    once = normalize_key(raw)
    assert normalize_key(once) == once


# --- Key -----------------------------------------------------------------------------------------


def test_key_normalizes_and_sorts_keys() -> None:
    assert Key(keys=("s", "Control")).keys == ("ctrl", "s")


def test_key_equality_ignores_order_and_spelling() -> None:
    assert Key(keys=("s", "ctrl")) == Key(keys=("CTRL", "s"))
    assert Key(keys=("Return",)) == Key(keys=("enter",))


@pytest.mark.parametrize(
    "keys",
    [
        (),
        ("",),
        ("   ",),
        ("ctrl+s",),
        ("+",),
        ("ctrl", "alt+delete"),
        ("page up",),
        ("a\tb",),
        ("ctrl", "Control"),
        ("enter", "return"),
        ("a", "A"),
    ],
    ids=[
        "leer",
        "leerer-name",
        "nur-leerraum",
        "plus-akkord",
        "nur-plus",
        "plus-in-zweiter-taste",
        "leerraum-innen",
        "tab-innen",
        "doppelt-alias",
        "doppelt-enter-return",
        "doppelt-gross-klein",
    ],
)
def test_key_rejects_invalid_key_lists(keys: tuple[str, ...]) -> None:
    with pytest.raises(ValidationError):
        Key(keys=keys)


def test_key_allows_unknown_names_at_creation() -> None:
    # Unbekannte Namen lehnt erst die Policy ab (Abschnitt 3 und 5).
    assert Key(keys=("Hyper",)).keys == ("hyper",)


KNOWN_KEY_LIST = sorted(EXPECTED_KNOWN_KEYS)


@given(st.data())
def test_key_is_independent_of_order_and_case(data: st.DataObject) -> None:
    names = data.draw(
        st.lists(st.sampled_from(KNOWN_KEY_LIST), min_size=1, max_size=4, unique=True)
    )
    shuffled = data.draw(st.permutations(names))
    upper = data.draw(st.lists(st.booleans(), min_size=len(names), max_size=len(names)))
    variant = tuple(
        name.upper() if flag else name for name, flag in zip(shuffled, upper, strict=True)
    )
    canonical = Key(keys=tuple(names))
    assert Key(keys=variant) == canonical
    assert canonical.keys == tuple(sorted(names))
