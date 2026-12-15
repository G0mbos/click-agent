"""Rohe Eingabeereignisse und `events.jsonl` (click_agent.recording: RawEvent, parse_events_jsonl).

Unit, Randfälle, Property-based (Rundreise), Sicherheit (Meldungen ohne Zeileninhalt).
"""

from __future__ import annotations

import json

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError
from recording_helpers import key, press

from click_agent.recording import RawEvent, parse_events_jsonl

# --- RawEvent: Validierung ------------------------------------------------------------------------


def test_press_event_with_all_fields_is_valid() -> None:
    event = press(0.5, 412, 233, button=1, bild="s001.png")
    assert (event.kind, event.x, event.y, event.button, event.bild) == (
        "press",
        412,
        233,
        1,
        "s001.png",
    )


def test_key_event_with_modifiers_is_valid() -> None:
    event = key(1.0, "i", "ctrl")
    assert event.keysym == "i"
    assert event.modifiers == frozenset({"ctrl"})


@pytest.mark.parametrize("missing", ["x", "y", "button"])
def test_press_without_required_field_is_rejected(missing: str) -> None:
    data: dict[str, object] = {"t": 0.0, "kind": "press", "x": 1, "y": 2, "button": 1}
    del data[missing]
    with pytest.raises(ValidationError):
        RawEvent.model_validate(data)


@pytest.mark.parametrize("missing", ["keysym", "modifiers"])
def test_key_without_required_field_is_rejected(missing: str) -> None:
    data: dict[str, object] = {"t": 0.0, "kind": "key", "keysym": "a", "modifiers": []}
    del data[missing]
    with pytest.raises(ValidationError):
        RawEvent.model_validate(data)


@pytest.mark.parametrize(
    "extra",
    [{"keysym": "a"}, {"modifiers": []}, {"keysym": "a", "modifiers": ["ctrl"]}],
)
def test_press_with_key_fields_is_rejected(extra: dict[str, object]) -> None:
    data: dict[str, object] = {"t": 0.0, "kind": "press", "x": 1, "y": 2, "button": 1, **extra}
    with pytest.raises(ValidationError):
        RawEvent.model_validate(data)


@pytest.mark.parametrize("extra", [{"x": 1}, {"y": 1}, {"button": 1}, {"bild": "s001.png"}])
def test_key_with_press_fields_is_rejected(extra: dict[str, object]) -> None:
    data: dict[str, object] = {"t": 0.0, "kind": "key", "keysym": "a", "modifiers": [], **extra}
    with pytest.raises(ValidationError):
        RawEvent.model_validate(data)


def test_unknown_field_is_rejected() -> None:
    with pytest.raises(ValidationError):
        RawEvent.model_validate(
            {"t": 0.0, "kind": "key", "keysym": "a", "modifiers": [], "text": "a"}
        )


def test_unknown_kind_is_rejected() -> None:
    with pytest.raises(ValidationError):
        RawEvent.model_validate({"t": 0.0, "kind": "release", "x": 1, "y": 2, "button": 1})


def test_negative_time_is_rejected() -> None:
    with pytest.raises(ValidationError):
        RawEvent.model_validate({"t": -0.1, "kind": "key", "keysym": "a", "modifiers": []})


@pytest.mark.parametrize(("x", "y"), [(-1, 0), (0, -1)])
def test_negative_coordinates_are_rejected(x: int, y: int) -> None:
    with pytest.raises(ValidationError):
        RawEvent.model_validate({"t": 0.0, "kind": "press", "x": x, "y": y, "button": 1})


def test_zero_time_and_zero_coordinates_are_valid() -> None:
    event = RawEvent.model_validate({"t": 0.0, "kind": "press", "x": 0, "y": 0, "button": 1})
    assert (event.t, event.x, event.y) == (0.0, 0, 0)


def test_press_without_bild_is_valid() -> None:
    event = RawEvent.model_validate({"t": 0.0, "kind": "press", "x": 3, "y": 4, "button": 3})
    assert event.bild is None


@pytest.mark.parametrize("modifier", ["hyper", "meta", "Control_L", "CTRL", ""])
def test_unknown_modifier_is_rejected(modifier: str) -> None:
    with pytest.raises(ValidationError):
        RawEvent.model_validate(
            {"t": 0.0, "kind": "key", "keysym": "a", "modifiers": ["ctrl", modifier]}
        )


def test_all_known_modifiers_are_accepted() -> None:
    event = key(0.0, "x", "ctrl", "alt", "shift", "super")
    assert event.modifiers == frozenset({"ctrl", "alt", "shift", "super"})


def test_raw_event_is_frozen() -> None:
    event = key(0.0, "a")
    with pytest.raises(ValidationError):
        event.t = 1.0  # type: ignore[misc]  # Absicht: Zuweisung an eingefrorenes Modell


# --- parse_events_jsonl ---------------------------------------------------------------------------


def _line(data: dict[str, object]) -> str:
    return json.dumps(data, ensure_ascii=False)


def test_parse_reads_one_event_per_line_in_order() -> None:
    text = "\n".join(
        [
            _line({"t": 0.1, "kind": "press", "x": 5, "y": 6, "button": 1, "bild": "s001.png"}),
            _line({"t": 0.2, "kind": "key", "keysym": "a", "modifiers": []}),
            _line({"t": 0.3, "kind": "key", "keysym": "Tab", "modifiers": ["shift"]}),
        ]
    )
    assert parse_events_jsonl(text) == [
        press(0.1, 5, 6, bild="s001.png"),
        key(0.2, "a"),
        key(0.3, "Tab", "shift"),
    ]


def test_parse_ignores_empty_lines_and_trailing_newline() -> None:
    a = _line({"t": 0.1, "kind": "key", "keysym": "a", "modifiers": []})
    b = _line({"t": 0.2, "kind": "key", "keysym": "b", "modifiers": []})
    assert parse_events_jsonl(f"\n{a}\n\n{b}\n\n") == [key(0.1, "a"), key(0.2, "b")]


@pytest.mark.parametrize("text", ["", "\n", "\n\n\n"])
def test_parse_of_empty_text_is_empty_list(text: str) -> None:
    assert parse_events_jsonl(text) == []


@pytest.mark.parametrize(
    "bad",
    [
        '{"t": 0.1, "kind": "key", "keysym": "geheim4711"',  # kein gültiges JSON
        '{"t": 0.1, "kind": "key", "keysym": "geheim4711", "modifiers": [], "x": 3}',  # Feld falsch
        '["geheim4711"]',  # kein Objekt
        '"geheim4711"',
    ],
)
def test_parse_error_names_line_number_but_not_line_content(bad: str) -> None:
    good = _line({"t": 0.0, "kind": "key", "keysym": "a", "modifiers": []})
    text = f"{good}\n\n{bad}\n{good}\n"
    with pytest.raises(ValueError, match=r"\b3\b") as info:
        parse_events_jsonl(text)
    assert "geheim4711" not in str(info.value)


def test_parse_error_message_does_not_repeat_line_via_cause() -> None:
    """Auch eine angehängte Pydantic-Meldung (input_value) darf den Wert nicht zeigen."""
    text = '{"t": 0.1, "kind": "key", "keysym": "geheim4711", "modifiers": ["hyper"]}\n'
    with pytest.raises(ValueError, match=r"\b1\b") as info:
        parse_events_jsonl(text)
    assert "geheim4711" not in str(info.value)
    assert "hyper" not in str(info.value)


# --- Property: Rundreise --------------------------------------------------------------------------

_MODIFIERS = st.frozensets(st.sampled_from(["ctrl", "alt", "shift", "super"]))
_KEYSYMS = st.sampled_from(["a", "A", "Tab", "Return", "adiaeresis", "KP_1", "Control_L", "space"])


@st.composite
def _events(draw: st.DrawFn) -> RawEvent:
    t = draw(st.floats(min_value=0, max_value=10_000, allow_nan=False, allow_infinity=False))
    if draw(st.booleans()):
        return RawEvent(
            t=t,
            kind="press",
            x=draw(st.integers(0, 4000)),
            y=draw(st.integers(0, 4000)),
            button=draw(st.sampled_from([1, 2, 3, 4, 5])),
            bild=draw(st.one_of(st.none(), st.from_regex(r"s[0-9]{3}\.png", fullmatch=True))),
        )
    return RawEvent(t=t, kind="key", keysym=draw(_KEYSYMS), modifiers=draw(_MODIFIERS))


@given(st.lists(_events(), max_size=20))
def test_parse_roundtrip_of_serialized_events(events: list[RawEvent]) -> None:
    text = "".join(event.model_dump_json(exclude_none=True) + "\n" for event in events)
    assert parse_events_jsonl(text) == events
