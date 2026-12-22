"""Prozentkodierte Umlaute (docs/SPEC-GUI-OWL-ADAPTER.md, Abschnitt 13).

`decode_percent_utf8` ersetzt zusammenhängende `%XX`-Folgen mit Bytes ab 0x80, die gültiges UTF-8
ergeben. Der Decider wendet das nur auf die Aktion `type` an; Rohantwort und Action-Text bleiben.
Regression: `owl-ft` tippte „abzugsf%C3%A4hige“.
"""

from __future__ import annotations

from urllib.parse import quote

import pytest
from gui_owl_fakes import GOAL, answer, context, make_decider, messages_of, step, text_of
from hypothesis import given
from hypothesis import strategies as st

from click_agent.core.protocols import StepOutcome
from click_agent.deciders.gui_owl import decode_percent_utf8
from click_agent.domain.actions import Finish, RequestInput, TypeText

BROKEN = "abzugsf%C3%A4hige Vorsteuer"
REPAIRED = "abzugsfähige Vorsteuer"

# --- Wird ersetzt ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        pytest.param(BROKEN, REPAIRED, id="regression"),
        pytest.param("%C3%A4", "ä", id="ae"),
        pytest.param("%C3%B6", "ö", id="oe"),
        pytest.param("%C3%BC", "ü", id="ue"),
        pytest.param("%C3%9F", "ß", id="sz"),
        pytest.param("5 %E2%82%AC", "5 €", id="euro-drei-bytes"),
        pytest.param("%F0%9F%98%80", "\U0001f600", id="vier-bytes"),
        pytest.param("%c3%a4", "ä", id="hex-klein"),
        pytest.param("%C3%a4", "ä", id="hex-gemischt"),
        pytest.param("%C3%A4%C3%B6%E2%82%AC", "äö€", id="mehrere-zeichen-eine-folge"),
        pytest.param("B%C3%BCrom%C3%B6bel", "Büromöbel", id="mehrere-folgen"),
        pytest.param("%C3%A441", "ä41", id="ziffern-danach"),
        pytest.param("100%%C3%A4", "100%ä", id="prozent-davor"),
        pytest.param("M%C3%BCller & Söhne", "Müller & Söhne", id="echter-umlaut-daneben"),
    ],
)
def test_encoded_non_ascii_is_decoded(text: str, expected: str) -> None:
    assert decode_percent_utf8(text, GOAL) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("%C3%A4%20", "ä%20"),
        ("%20%C3%A4", "%20ä"),
        ("%C3%A4%20%C3%B6", "ä%20ö"),
        ("%41%C3%A4%42", "%41ä%42"),
    ],
)
def test_in_mixed_runs_only_the_high_bytes_are_decoded(text: str, expected: str) -> None:
    assert decode_percent_utf8(text, GOAL) == expected


def test_invalid_run_does_not_prevent_repair_of_another_run() -> None:
    assert decode_percent_utf8("%C3 und %C3%A4", GOAL) == "%C3 und ä"


# --- Bleibt unverändert ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        pytest.param("", id="leer"),
        pytest.param("a%20b", id="leerzeichen"),
        pytest.param("%41", id="ascii-buchstabe"),
        pytest.param("%7F", id="letztes-ascii-byte"),
        pytest.param("100%", id="prozent-am-ende"),
        pytest.param("5 % Skonto", id="prozent-mit-leerzeichen"),
        pytest.param("%C3", id="abgeschnitten"),
        pytest.param("%E2%82", id="abgeschnitten-euro"),
        pytest.param("%C3%", id="abgeschnitten-prozent"),
        pytest.param("%C3%A", id="abgeschnitten-hex"),
        pytest.param("%C3 %A4", id="unterbrochen"),
        pytest.param("%80", id="folgebyte-allein"),
        pytest.param("%A4%C3", id="verdreht"),
        pytest.param("%FF%FE", id="kein-utf8"),
        pytest.param("%C0%AF", id="ueberlang"),
        pytest.param("%ED%A0%80", id="surrogat"),
        pytest.param("%E4", id="latin1-umlaut"),
        pytest.param("%G3%A4", id="kein-hex"),
        pytest.param("%25C3%25A4", id="doppelt-kodiert"),
        pytest.param("C3A4", id="ohne-prozent"),
    ],
)
def test_everything_else_stays_unchanged(text: str) -> None:
    assert decode_percent_utf8(text, GOAL) == text


# --- Ausnahme: Folge steht im Aufgabentext --------------------------------------------------------


def test_run_that_is_literally_in_the_goal_stays_unchanged() -> None:
    assert decode_percent_utf8("f%C3%A4hig", "Tippe f%C3%A4hig ein.") == "f%C3%A4hig"


def test_goal_exception_applies_per_run() -> None:
    goal = "Suche nach %C3%A4."
    assert decode_percent_utf8("%C3%A4 und %C3%B6", goal) == "%C3%A4 und ö"


def test_goal_with_only_a_part_of_the_run_is_no_exception() -> None:
    assert decode_percent_utf8("%C3%A4%C3%B6", "Suche nach %C3%A4.") == "äö"


def test_goal_with_the_decoded_character_is_no_exception() -> None:
    assert decode_percent_utf8("%C3%A4", "Tippe ä ein.") == "ä"


# --- Invarianten ----------------------------------------------------------------------------------


@given(text=st.text().filter(lambda t: "%" not in t), goal=st.text())
def test_text_without_percent_is_unchanged(text: str, goal: str) -> None:
    assert decode_percent_utf8(text, goal) == text


@given(text=st.text(st.characters(exclude_categories=["Cs"], exclude_characters="%")))
def test_encoding_only_non_ascii_characters_round_trips(text: str) -> None:
    encoded = "".join(c if c.isascii() else quote(c, safe="") for c in text)
    assert decode_percent_utf8(encoded, "") == text


@given(data=st.binary(max_size=12).map(lambda b: bytes(x & 0x7F for x in b)))
def test_encoded_ascii_bytes_are_never_decoded(data: bytes) -> None:
    encoded = "".join(f"%{byte:02X}" for byte in data)
    assert decode_percent_utf8(encoded, "") == encoded


@given(data=st.binary(min_size=1, max_size=8))
def test_encoded_text_that_is_in_the_goal_is_unchanged(data: bytes) -> None:
    encoded = "".join(f"%{byte:02X}" for byte in data)
    assert decode_percent_utf8(encoded, f"Tippe {encoded} ein.") == encoded


# --- Decider --------------------------------------------------------------------------------------


def test_type_action_is_repaired() -> None:
    decider, _, _ = make_decider([answer("Type the text.", "type", text=BROKEN)])
    assert decider.decide(context()).action == TypeText(text=REPAIRED)


def test_type_action_keeps_a_run_from_the_task_goal() -> None:
    decider, _, _ = make_decider([answer("Type the text.", "type", text=BROKEN)])
    ctx = context(goal=f"Tippe {BROKEN} ein.")
    assert decider.decide(ctx).action == TypeText(text=BROKEN)


def test_raw_reply_in_the_next_request_stays_unchanged() -> None:
    decider, client, _ = make_decider(
        [
            answer("Type the text.", "type", text=BROKEN),
            answer("Click.", "left_click", coordinate=[1, 1]),
        ]
    )
    first = decider.decide(context())
    assert first.action == TypeText(text=REPAIRED)
    decider.decide(context([step(1, first.action, StepOutcome.EXECUTED)]))
    replies = [text_of(m) for m in messages_of(client.requests[1]) if m["role"] == "assistant"]
    assert len(replies) == 1
    assert BROKEN in replies[0]
    assert REPAIRED not in replies[0]


def test_rationale_keeps_the_action_text_unchanged() -> None:
    action_text = f'Type "{BROKEN}" into the cell.'
    decider, _, _ = make_decider([answer(action_text, "type", text=BROKEN)])
    decision = decider.decide(context())
    assert decision.rationale == action_text
    assert decision.action == TypeText(text=REPAIRED)


def test_other_actions_with_text_are_not_repaired() -> None:
    decider, _, _ = make_decider(
        [answer("Done.", "answer", text=BROKEN), answer("Ask.", "interact", text=BROKEN)]
    )
    assert decider.decide(context()).action == Finish(claimed="success", reason=BROKEN)
    assert decider.decide(context()).action == RequestInput(question=BROKEN)
