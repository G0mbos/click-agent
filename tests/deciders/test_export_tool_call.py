"""Tasten und Umlaute im `<tool_call>` des Exports (docs/SPEC-TRAININGSDATEN.md, 6, 2026-12-22).

- Tasten: Modifier zuerst (`ctrl`, `alt`, `shift`, `super`), danach die übrigen Tasten in der
  Reihenfolge der aufgezeichneten Aktion.
- Nicht-ASCII-Zeichen stehen als echte Zeichen, nicht als `\\uXXXX`; das JSON bleibt gültig.
- Beides gilt für Ziel- und Verlaufsantworten; die Antwort ergibt exakt die aufgezeichnete Aktion.

Alles über `export_runs`, gemessen an `train.jsonl` nach dem JSON-Parsen der Zeile.
"""

from __future__ import annotations

import json
import tempfile
from collections.abc import Sequence
from pathlib import Path

import pytest
from export_fixtures import (
    TraceStep,
    assert_reply_matches,
    content,
    make_dirs,
    messages,
    png,
    read_train,
    target,
    write_plan,
    write_run,
    write_task,
)
from hypothesis import example, given, settings
from hypothesis import strategies as st

from click_agent.deciders.gui_owl import parse_reply
from click_agent.domain.actions import KNOWN_KEYS, Action, Finish, Key, TypeText
from click_agent.domain.task import ScreenSize

_MODIFIERS = ("ctrl", "alt", "shift", "super")
_LABEL = "Do it."


def _screen() -> ScreenSize:
    return ScreenSize(width=64, height=40)


def _export(actions: Sequence[Key | TypeText]) -> list[dict[str, object]]:
    """Exportiert einen Lauf mit diesen Aktionen + Ende; liefert die Zeilen der train.jsonl."""
    count = len(actions)
    recorded: list[tuple[Action, str]] = [
        (action, f"Plan bb, Schritt {n}/{count}: {_LABEL}") for n, action in enumerate(actions, 1)
    ]
    recorded.append((Finish(claimed="success", reason="fertig"), f"Plan bb, Ende: {_LABEL}"))
    plan: list[dict[str, object]] = [
        {"kind": "key", "keys": list(action.keys)}
        if isinstance(action, Key)
        else {"kind": "type_text", "text": "Text"}
        for action in actions
    ]
    with tempfile.TemporaryDirectory() as folder:
        dirs = make_dirs(Path(folder))
        write_plan(dirs.plaene, plan)
        write_task(dirs.aufgaben, "p", screen=_screen())
        steps = [
            TraceStep(number=n, action=action, rationale=rationale, image=png(64, 40, (n, 0, 0)))
            for n, (action, rationale) in enumerate(recorded, 1)
        ]
        write_run(dirs.laeufe, "p", steps)
        report = dirs.export()
        assert report.verwendet == ["p"], report.verworfen
        lines = read_train(dirs.out)
    assert len(lines) == count + 1
    return lines


def _first_reply(action: Key | TypeText) -> str:
    return target(_export([action])[0])


def _key_reply(keys_json: str) -> str:
    call = f'{{"name": "computer_use", "arguments": {{"action": "key", "keys": {keys_json}}}}}'
    return f"Action: {_LABEL}\n<tool_call>\n{call}\n</tool_call>"


def _type_reply(text_json: str) -> str:
    call = f'{{"name": "computer_use", "arguments": {{"action": "type", "text": {text_json}}}}}'
    return f"Action: {_LABEL}\n<tool_call>\n{call}\n</tool_call>"


# --- Tastenreihenfolge -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("recorded", "expected"),
    [
        pytest.param(("ctrl", "a"), '["ctrl", "a"]', id="ctrl-a"),
        pytest.param(("ctrl", "s"), '["ctrl", "s"]', id="ctrl-s"),
        pytest.param(("alt", "f4"), '["alt", "f4"]', id="alt-f4"),
        pytest.param(("shift", "end"), '["shift", "end"]', id="shift-end"),
        pytest.param(("super", "d"), '["super", "d"]', id="super-d"),
        pytest.param(("ctrl", "alt", "t"), '["ctrl", "alt", "t"]', id="ctrl-vor-alt"),
        pytest.param(("ctrl", "shift", "a"), '["ctrl", "shift", "a"]', id="ctrl-shift-a"),
        pytest.param(
            ("super", "shift", "alt", "ctrl", "delete"),
            '["ctrl", "alt", "shift", "super", "delete"]',
            id="alle-modifier",
        ),
        pytest.param(("alt", "ctrl"), '["ctrl", "alt"]', id="nur-modifier"),
        pytest.param(("ctrl", "a", "b"), '["ctrl", "a", "b"]', id="zwei-uebrige-tasten"),
        pytest.param(("enter",), '["enter"]', id="einzeltaste"),
        pytest.param(("shift",), '["shift"]', id="einzelner-modifier"),
    ],
)
def test_key_reply_lists_modifiers_first(recorded: tuple[str, ...], expected: str) -> None:
    assert _first_reply(Key(keys=recorded)) == _key_reply(expected)


def test_key_itself_stays_sorted_alphabetically() -> None:
    """Geändert wird nur die Ausgabe im Export, nicht die Normalisierung der Aktion."""
    assert Key(keys=("ctrl", "a")).keys == ("a", "ctrl")
    assert Key(keys=("super", "d", "ctrl")).keys == ("ctrl", "d", "super")


_CHORDS = st.lists(st.sampled_from(sorted(KNOWN_KEYS)), min_size=1, max_size=4, unique=True)
_MODIFIER_CHORDS = st.builds(
    lambda modifiers, others: [*others, *modifiers],
    st.lists(st.sampled_from(_MODIFIERS), min_size=1, unique=True),
    st.lists(
        st.sampled_from(sorted(KNOWN_KEYS.difference(_MODIFIERS))),
        min_size=1,
        max_size=2,
        unique=True,
    ),
)


@settings(max_examples=60, deadline=None)
@given(chord=st.one_of(_CHORDS, _MODIFIER_CHORDS))
def test_any_chord_has_modifiers_first_and_roundtrips(chord: list[str]) -> None:
    action = Key(keys=tuple(chord))
    reply = _first_reply(action)
    expected = [m for m in _MODIFIERS if m in chord]
    expected += [key for key in action.keys if key not in _MODIFIERS]
    assert parse_reply(reply).arguments["keys"] == expected
    assert_reply_matches(reply, _LABEL, action, _screen())


# --- Umlaute und Sonderzeichen ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("typed", "text_json"),
    [
        pytest.param("Büroäöüß ÄÖÜ", '"Büroäöüß ÄÖÜ"', id="umlaute"),
        pytest.param("12,50 € „Café“", '"12,50 € „Café“"', id="euro-typografische-anfuehrung"),
        pytest.param("Beleg \U0001f4c4", '"Beleg \U0001f4c4"', id="ausserhalb-der-bmp"),
        pytest.param("a\u0308", '"a\u0308"', id="zerlegt-bleibt-zerlegt"),
        pytest.param('Firma "Müller"', r'"Firma \"Müller\""', id="anfuehrungszeichen"),
        pytest.param("C:\\Büro\\neu", r'"C:\\Büro\\neu"', id="backslash"),
        pytest.param("Käse\tÖl\nEnde\x01", r'"Käse\tÖl\nEnde\u0001"', id="steuerzeichen"),
        pytest.param(r"\u00e4 und ä", r'"\\u00e4 und ä"', id="escape-als-woertlicher-text"),
        pytest.param("Porto", '"Porto"', id="nur-ascii"),
    ],
)
def test_type_reply_keeps_real_characters_and_valid_json(typed: str, text_json: str) -> None:
    assert json.loads(text_json) == typed
    reply = _first_reply(TypeText(text=typed))
    assert reply == _type_reply(text_json)
    assert_reply_matches(reply, _LABEL, TypeText(text=typed), _screen())


@pytest.mark.parametrize("separator", ["\x85", "\u2028", "\u2029"])
def test_line_separators_are_real_characters_and_keep_one_line_per_example(separator: str) -> None:
    """`_export` liest mit `splitlines` und prüft die Zeilenzahl: jsonl darf nicht zerfallen."""
    typed = f"vor{separator}nach"
    assert _first_reply(TypeText(text=typed)) == _type_reply(f'"{typed}"')


# "<" fehlt: ein getipptes `<tool_call>` verwirft den Lauf (eigene Regel, nicht Thema hier).
_TYPED = st.text(
    alphabet=st.one_of(
        st.sampled_from('äöüÄÖÜß€„"\\/\n\t\x01\x7f\x85\u2028'),
        st.characters(codec="utf-8", exclude_characters="<"),
    ),
    min_size=1,
    max_size=40,
)


@settings(max_examples=60, deadline=None)
@given(typed=_TYPED)
@example(typed="Büromöbel")
def test_any_text_has_real_characters_and_roundtrips(typed: str) -> None:
    action = TypeText(text=typed)
    reply = _first_reply(action)
    for char in typed:
        if ord(char) > 0x9F:
            assert char in reply
    assert_reply_matches(reply, _LABEL, action, _screen())


# --- Verlaufsantworten -----------------------------------------------------------------------


def test_history_replies_use_the_same_form_as_targets() -> None:
    lines = _export([Key(keys=("ctrl", "a")), TypeText(text="Büro Müller")])
    history = [content(m) for m in messages(lines[-1])[:-1] if m["role"] == "assistant"]
    assert history == [_key_reply('["ctrl", "a"]'), _type_reply('"Büro Müller"')]
