"""Begründung pro Schritt im Claude-Adapter (docs/SPEC-DEMO-UI.md, Abschnitte 3 und 11.2).

- System-Prompt endet mit dem Satz zur Begründung.
- Quelle: alle `text`-Blöcke der Antwort, die die Aktion liefert; nur wenn sie leer sind, die nicht
  leeren `thinking`-Blöcke; sonst `""`. Bei zwei Requests in einem `decide` zählt die zweite.
- Nachbearbeitung (Version 1.1, Abschnitt 13.11): Blöcke mit einem Leerzeichen verbinden,
  Zeilenumbrüche und Tabs in Leerzeichen, dann `Cc`-Zeichen entfernen, dann Leerraum zusammenfassen
  und trimmen, dann auf 300 Zeichen kürzen (`…`, also höchstens 301).
- Der Verlauf an die API bleibt unverändert.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Mapping, Sequence

from claude_fakes import (
    as_dict,
    as_list,
    blocks_of,
    context,
    make_decider,
    message,
    messages_of,
    plain,
    redacted,
    step,
    text,
    thinking,
    tool_use,
)
from hypothesis import given, settings
from hypothesis import strategies as st

from click_agent.core.protocols import StepOutcome

PROMPT_SENTENCE = (
    "Schreibe vor jeder Aktion genau einen kurzen Satz auf Deutsch: was du auf dem Bildschirm "
    "siehst und was du als Nächstes tust."
)


def _click_block(block_id: str = "toolu_01") -> dict[str, object]:
    return tool_use("left_click", {"coordinate": [10, 20]}, block_id=block_id)


def rationale_of(content: Sequence[Mapping[str, object]]) -> str:
    decider, _, _ = make_decider([message(content)])
    return decider.decide(context()).rationale


# --- System-Prompt --------------------------------------------------------------------------------


def test_system_prompt_ends_with_rationale_sentence() -> None:
    decider, client, _ = make_decider([message([_click_block()])])
    decider.decide(context())
    system = [as_dict(b) for b in as_list(client.requests[0]["system"])]
    texts = [str(b["text"]) for b in system if isinstance(b.get("text"), str)]
    assert texts
    assert texts[-1].rstrip().endswith(PROMPT_SENTENCE)


# --- Quelle der Begründung ------------------------------------------------------------------------


def test_text_block_is_the_rationale() -> None:
    assert rationale_of([text("Ich sehe das Formular."), _click_block()]) == (
        "Ich sehe das Formular."
    )


def test_text_wins_over_thinking() -> None:
    content = [thinking("Gedanke im Stillen."), text("Ich klicke auf OK."), _click_block()]
    assert rationale_of(content) == "Ich klicke auf OK."


def test_all_text_blocks_in_order() -> None:
    content = [text("Erster Satz. "), _click_block(), text(" Zweiter Satz.")]
    assert rationale_of(content) == "Erster Satz. Zweiter Satz."


def test_blocks_are_joined_with_one_space() -> None:
    assert rationale_of([text("A"), text("B"), _click_block()]) == "A B"


def test_thinking_is_used_when_text_is_only_whitespace() -> None:
    content = [text("  \n\t "), thinking("Ich sehe den Dialog."), _click_block()]
    assert rationale_of(content) == "Ich sehe den Dialog."


def test_all_non_empty_thinking_blocks_in_order_without_text() -> None:
    content = [
        thinking("Erst das Feld. "),
        thinking("   "),
        thinking(" Dann der Knopf."),
        _click_block(),
    ]
    assert rationale_of(content) == "Erst das Feld. Dann der Knopf."


def test_redacted_thinking_is_never_the_rationale() -> None:
    assert rationale_of([redacted("geheimer-blob"), _click_block()]) == ""


def test_rationale_is_empty_without_text_and_thinking() -> None:
    assert rationale_of([_click_block()]) == ""


def test_rationale_is_empty_when_everything_is_whitespace() -> None:
    assert rationale_of([text(" \n "), thinking(" \t "), _click_block()]) == ""


def test_rationale_also_for_custom_tools() -> None:
    content = [
        text("Alles ist gespeichert."),
        tool_use("finish", {"status": "success", "reason": "gespeichert"}),
    ]
    assert rationale_of(content) == "Alles ist gespeichert."


def test_second_response_counts_after_screenshot() -> None:
    decider, client, _ = make_decider(
        [
            message([text("Ich brauche ein Bild."), tool_use("screenshot", {}, block_id="t_s")]),
            message([text("Jetzt klicke ich."), _click_block("t_c")]),
        ]
    )
    decision = decider.decide(context())
    assert len(client.requests) == 2
    assert decision.rationale == "Jetzt klicke ich."


def test_second_response_without_text_gives_empty_rationale() -> None:
    decider, _, _ = make_decider(
        [
            message([text("Ich brauche ein Bild."), tool_use("screenshot", {}, block_id="t_s")]),
            message([_click_block("t_c")]),
        ]
    )
    assert decider.decide(context()).rationale == ""


# --- Nachbearbeitung ------------------------------------------------------------------------------


def test_whitespace_is_collapsed_and_trimmed() -> None:
    content = [text("  Ich  sehe\n\tdas\r\nFenster.  \n"), _click_block()]
    assert rationale_of(content) == "Ich sehe das Fenster."


def test_control_characters_are_removed() -> None:
    content = [text("Ich\x00sehe\x1b[31m das\x7f Fenster\x07."), _click_block()]
    assert rationale_of(content) == "Ichsehe[31m das Fenster."


def test_line_breaks_and_tabs_become_spaces_before_control_chars_are_removed() -> None:
    # \n, \r und \t sind selbst `Cc`; sie werden zu Leerzeichen, nicht entfernt.
    assert rationale_of([text("Ich\nsehe\tdas\r\nFenster."), _click_block()]) == (
        "Ich sehe das Fenster."
    )


def test_spaces_left_by_removed_control_chars_are_collapsed() -> None:
    assert rationale_of([text("Ich \x00 sehe"), _click_block()]) == "Ich sehe"


def test_shortening_happens_after_collapsing() -> None:
    # 299 Zeichen nach dem Zusammenfassen, davor deutlich mehr als 300: keine Kürzung.
    raw = "  " + "a    " * 150 + "  "
    assert rationale_of([text(raw), _click_block()]) == ("a " * 150).strip()


def test_exactly_300_characters_are_not_shortened() -> None:
    assert rationale_of([text("a" * 300), _click_block()]) == "a" * 300


def test_301_characters_are_shortened_with_ellipsis() -> None:
    assert rationale_of([text("a" * 301), _click_block()]) == "a" * 300 + "…"


def test_long_rationale_is_at_most_301_characters() -> None:
    result = rationale_of([text("Wort " * 200), _click_block()])
    assert len(result) <= 301
    assert result.endswith("…")


@settings(max_examples=150, deadline=None)
@given(
    texts=st.lists(st.text(max_size=400), max_size=3),
    thoughts=st.lists(st.text(max_size=400), max_size=3),
)
def test_rationale_property_length_and_no_control_chars(
    texts: list[str], thoughts: list[str]
) -> None:
    content: list[Mapping[str, object]] = [thinking(t) for t in thoughts]
    content += [text(t) for t in texts]
    content.append(_click_block())
    result = rationale_of(content)
    assert len(result) <= 301
    assert not any(unicodedata.category(c) == "Cc" for c in result)
    assert result == result.strip()
    assert "  " not in result


# --- Verlauf bleibt unverändert -------------------------------------------------------------------


def test_history_keeps_original_blocks() -> None:
    raw_text = "  Ich\x00 sehe\n\n das Fenster.  " + "x" * 400
    reply = message(
        [thinking("Roher\nGedanke\x01", signature="sig-xyz"), text(raw_text), _click_block("t_1")]
    )
    decider, client, _ = make_decider([reply, message([_click_block("t_2")])])
    first = decider.decide(context())
    assert first.rationale != raw_text
    decider.decide(context([step(1, first.action, StepOutcome.EXECUTED)]))
    assistant = [m for m in messages_of(client.requests[1]) if m["role"] == "assistant"]
    assert len(assistant) == 1
    assert blocks_of(assistant[0]) == plain(list(reply.content))
