"""Antwort lesen, System-Prompt und Konfiguration (docs/SPEC-GUI-OWL-ADAPTER.md, 3 und 5).

`parse_reply` ist pur: Action-Text, erster `<tool_call>`-Block, Pydantic-Prüfung von `name` und
`arguments.action`. Jeder Formatfehler ist ein `ValueError`.
"""

from __future__ import annotations

import json

import pytest
from gui_owl_fakes import call, reply
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from click_agent.deciders.gui_owl import SYSTEM_PROMPT, GuiOwlConfig, ParsedReply, parse_reply

ACTIONS = (
    "left_click",
    "right_click",
    "middle_click",
    "double_click",
    "triple_click",
    "left_click_drag",
    "scroll",
    "hscroll",
    "type",
    "key",
    "wait",
    "terminate",
    "answer",
    "interact",
    "mouse_move",
)
CLICK_JSON = '{"name": "computer_use", "arguments": {"action": "left_click", "coordinate": [1, 2]}}'


# --- Normalfall ------------------------------------------------------------------------------


def test_valid_reply_gives_action_text_action_and_arguments() -> None:
    parsed = parse_reply(reply("Click on OK.", call("left_click", coordinate=[500, 250])))
    assert isinstance(parsed, ParsedReply)
    assert parsed.action_text == "Click on OK."
    assert parsed.action == "left_click"
    assert parsed.arguments["coordinate"] == [500, 250]
    assert parsed.extra_calls == 0


@pytest.mark.parametrize("action", ACTIONS)
def test_every_action_from_the_table_is_accepted(action: str) -> None:
    assert parse_reply(reply("Do it.", call(action))).action == action


def test_tool_call_without_newlines_is_accepted() -> None:
    parsed = parse_reply(f"Action: Click.<tool_call>{CLICK_JSON}</tool_call>")
    assert parsed.action == "left_click"
    assert parsed.action_text == "Click."


def test_missing_end_tag_is_tolerated() -> None:
    parsed = parse_reply(f"Action: Click.\n<tool_call>\n{CLICK_JSON}")
    assert parsed.action == "left_click"
    assert parsed.arguments["coordinate"] == [1, 2]


def test_text_after_json_inside_block_is_ignored() -> None:
    parsed = parse_reply(f"Action: Click.\n<tool_call>\n{CLICK_JSON} trailing words\n</tool_call>")
    assert parsed.action == "left_click"


def test_text_after_end_tag_is_ignored() -> None:
    parsed = parse_reply(f"Action: Click.\n<tool_call>\n{CLICK_JSON}\n</tool_call>\nDone.")
    assert parsed.action == "left_click"


def test_first_of_several_blocks_wins_and_rest_is_counted() -> None:
    text = reply(
        "Click twice.",
        call("left_click", coordinate=[10, 20]),
        call("right_click", coordinate=[30, 40]),
        call("type", text="x"),
    )
    parsed = parse_reply(text)
    assert parsed.action == "left_click"
    assert parsed.arguments["coordinate"] == [10, 20]
    assert parsed.extra_calls == 2


def test_action_text_is_stripped() -> None:
    parsed = parse_reply(reply("   Click on OK.   \n", call("left_click", coordinate=[1, 1])))
    assert parsed.action_text == "Click on OK."


def test_long_action_text_is_shortened_to_300_characters() -> None:
    long_text = "x" * 500
    parsed = parse_reply(reply(long_text, call("left_click", coordinate=[1, 1])))
    assert len(parsed.action_text) <= 300
    assert parsed.action_text.startswith("x" * 290)


@given(st.text(alphabet=st.characters(blacklist_characters="<\r\n"), max_size=600))
def test_action_text_never_exceeds_300_characters(action_text: str) -> None:
    parsed = parse_reply(reply(action_text, call("wait")))
    assert len(parsed.action_text) <= 300


# --- Formatfehler ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        pytest.param("", id="leer"),
        pytest.param("   \n\t ", id="nur-leerraum"),
        pytest.param("Action: Click on OK.", id="kein-tool-call"),
        pytest.param(f"Action: Click.\n{CLICK_JSON}", id="json-ohne-tag"),
        pytest.param("Action: Click.\n<tool_call>\n</tool_call>", id="leerer-block"),
        pytest.param(
            "Action: Click.\n<tool_call>\n{name: computer_use}\n</tool_call>", id="kaputt"
        ),
        pytest.param('Action: X.\n<tool_call>\n{"name": "computer_use", ', id="abgeschnitten"),
        pytest.param("Action: X.\n<tool_call>\n[1, 2]\n</tool_call>", id="kein-objekt"),
        pytest.param(
            "Action: X.\n<tool_call>\n"
            '{"name": "computer_use", "arguments": {"action": "wait", "time": None}}'
            "\n</tool_call>",
            id="python-none",
        ),
        pytest.param(
            "Action: X.\n<tool_call>\n"
            '{"name": "computer_use", "arguments": {"action": "terminate", "ok": True}}'
            "\n</tool_call>",
            id="python-true",
        ),
        pytest.param(
            "Action: X.\n<tool_call>\n{'name': 'computer_use', 'arguments': {'action': 'wait'}}"
            "\n</tool_call>",
            id="einfache-anfuehrungszeichen",
        ),
        pytest.param(
            reply("X.", {"name": "computer_use"}),
            id="arguments-fehlt",
        ),
        pytest.param(
            reply("X.", {"name": "computer_use", "arguments": "left_click"}),
            id="arguments-kein-objekt",
        ),
        pytest.param(
            reply("X.", {"name": "computer_use", "arguments": {"coordinate": [1, 2]}}),
            id="action-fehlt",
        ),
        pytest.param(
            reply("X.", {"name": "computer_use", "arguments": {"action": 3}}),
            id="action-keine-zeichenkette",
        ),
        pytest.param(
            reply("X.", {"name": "browser_use", "arguments": {"action": "left_click"}}),
            id="falscher-name",
        ),
        pytest.param(
            reply("X.", {"arguments": {"action": "left_click"}}),
            id="name-fehlt",
        ),
        pytest.param(reply("X.", call("open_app", text="Mail")), id="unbekannte-aktion"),
        pytest.param(reply("X.", call("screenshot")), id="screenshot"),
        pytest.param(reply("X.", call("LEFT_CLICK", coordinate=[1, 1])), id="grossbuchstaben"),
    ],
)
def test_format_error_raises_value_error(text: str) -> None:
    with pytest.raises(ValueError):  # noqa: PT011  (Spezifikation: nur ValueError)
        parse_reply(text)


def test_first_block_decides_even_if_later_blocks_are_valid() -> None:
    text = (
        "Action: X.\n<tool_call>\n{kaputt}\n</tool_call>\n"
        f"<tool_call>\n{json.dumps(call('left_click', coordinate=[1, 1]))}\n</tool_call>"
    )
    with pytest.raises(ValueError):  # noqa: PT011
        parse_reply(text)


# --- System-Prompt (Abschnitt 3) -------------------------------------------------------------


@pytest.mark.parametrize(
    "fragment",
    ["<tool_call>", "</tool_call>", "computer_use", "The screen's resolution is 1000x1000."],
)
def test_system_prompt_contains_training_format(fragment: str) -> None:
    assert fragment in SYSTEM_PROMPT


@pytest.mark.parametrize("action", ACTIONS)
def test_system_prompt_names_every_action(action: str) -> None:
    assert f"`{action}`" in SYSTEM_PROMPT or f'"{action}"' in SYSTEM_PROMPT


# --- Konfiguration ---------------------------------------------------------------------------


def test_config_defaults_match_spec() -> None:
    config = GuiOwlConfig()
    assert config.model == "gui-owl-1.5-8b"
    assert config.image_window == 5
    assert config.temperature == 0.0
    assert config.max_tokens == 512
    assert config.max_parse_retries == 2
    assert config.timeout_seconds == 60.0


@pytest.mark.parametrize(
    "overrides",
    [
        {"image_window": 0},
        {"temperature": -0.1},
        {"max_tokens": 0},
        {"max_parse_retries": -1},
        {"timeout_seconds": 0},
        {"unbekannt": 1},
    ],
)
def test_invalid_config_is_rejected(overrides: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        GuiOwlConfig.model_validate(overrides)


def test_config_is_frozen() -> None:
    config = GuiOwlConfig()
    with pytest.raises(ValidationError):
        config.image_window = 3  # type: ignore[misc]  # absichtlich: frozen prüfen
