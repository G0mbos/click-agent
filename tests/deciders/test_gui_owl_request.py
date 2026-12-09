"""Anfrage, Antwortprüfung, Nachfragen und Usage (docs/SPEC-GUI-OWL-ADAPTER.md, 5 und 7).

Contract mit Fake-`ChatClient`: Parameter gehen immer mit, Bilder als PNG-`data:`-URI, Nachfragen
bei Formatfehlern mit Hinweistext, Tokens werden über alle Anfragen addiert, Kosten 0.
"""

from __future__ import annotations

from decimal import Decimal

import pytest
from gui_owl_fakes import (
    RETRY_HINT,
    SCALED_PREFIX,
    all_images,
    answer,
    call,
    completion,
    context,
    make_decider,
    messages_of,
    reply,
    screen_1280,
    screen_2560,
    shot,
    text_of,
    user_text,
)

from click_agent.core.protocols import DecisionError, Usage
from click_agent.deciders.gui_owl import SYSTEM_PROMPT, GuiOwlConfig
from click_agent.domain.actions import Click, Point
from click_agent.domain.geometry import ImageSize

# --- Parameter (Abschnitt 7) -----------------------------------------------------------------


def test_request_always_sets_model_messages_temperature_and_max_tokens() -> None:
    decider, client, _ = make_decider([answer("Click.", "left_click", coordinate=[1, 1])])
    decider.decide(context())
    request = client.requests[0]
    assert request["model"] == "gui-owl-1.5-8b"
    assert request["temperature"] == 0
    assert request["max_tokens"] == 512
    assert isinstance(request["messages"], list)


def test_request_uses_configured_values() -> None:
    config = GuiOwlConfig(model="gui-owl-test", temperature=0.3, max_tokens=256)
    decider, client, _ = make_decider([answer("Click.", "left_click", coordinate=[1, 1])], config)
    decider.decide(context())
    request = client.requests[0]
    assert request["model"] == "gui-owl-test"
    assert request["temperature"] == 0.3
    assert request["max_tokens"] == 256


def test_request_never_streams() -> None:
    decider, client, _ = make_decider([answer("Click.", "left_click", coordinate=[1, 1])])
    decider.decide(context())
    assert client.requests[0].get("stream") in (None, False)


def test_first_message_is_system_prompt() -> None:
    decider, client, _ = make_decider([answer("Click.", "left_click", coordinate=[1, 1])])
    decider.decide(context())
    first = messages_of(client.requests[0])[0]
    assert first["role"] == "system"
    assert text_of(first) == SYSTEM_PROMPT


def test_image_is_scaled_png_data_uri_in_user_message() -> None:
    decider, client, scaler = make_decider([answer("Click.", "left_click", coordinate=[1, 1])])
    decider.decide(context(screen=screen_2560(), image=shot(1)))
    assert scaler.calls == [(shot(1), ImageSize(width=1280, height=800))]
    assert all_images(client.requests[0]) == [SCALED_PREFIX + shot(1)]


def test_raw_screenshot_never_goes_out_unscaled_on_big_screen() -> None:
    decider, client, _ = make_decider([answer("Click.", "left_click", coordinate=[1, 1])])
    decider.decide(context(screen=screen_2560(), image=shot(1)))
    assert shot(1) not in all_images(client.requests[0])


def test_image_on_1280x800_keeps_its_size() -> None:
    decider, client, scaler = make_decider([answer("Click.", "left_click", coordinate=[1, 1])])
    decider.decide(context(screen=screen_1280(), image=shot(1)))
    images = all_images(client.requests[0])
    assert len(images) == 1
    assert images[0] in (shot(1), SCALED_PREFIX + shot(1))
    assert all(size == ImageSize(width=1280, height=800) for _, size in scaler.calls)


# --- Ergebnis --------------------------------------------------------------------------------


def test_decision_carries_action_rationale_and_usage_without_cost() -> None:
    decider, _, _ = make_decider(
        [
            answer(
                "Click on OK.",
                "left_click",
                coordinate=[500, 500],
                prompt_tokens=1234,
                completion_tokens=56,
            )
        ]
    )
    decision = decider.decide(context())
    assert decision.action == Click(point=Point(x=640, y=400))
    assert decision.rationale == "Click on OK."
    assert decision.usage == Usage(input_tokens=1234, output_tokens=56, cost_usd=Decimal(0))


def test_extra_calls_are_ignored_and_noted_in_rationale() -> None:
    text = reply(
        "Click and type.",
        call("left_click", coordinate=[500, 500]),
        call("type", text="geheim"),
    )
    decider, _, _ = make_decider([completion(text)])
    decision = decider.decide(context())
    assert decision.action == Click(point=Point(x=640, y=400))
    assert "Click and type." in decision.rationale
    assert "(weitere Aufrufe ignoriert)" in decision.rationale


def test_rationale_is_at_most_300_characters_of_action_text() -> None:
    decider, _, _ = make_decider([answer("y" * 800, "left_click", coordinate=[1, 1])])
    decision = decider.decide(context())
    assert len(decision.rationale) <= 300
    assert decision.rationale.startswith("y" * 290)


# --- Abschnitt 5, Punkt 1: Länge und leere Antwort -------------------------------------------


def test_finish_reason_length_is_decision_error_with_usage() -> None:
    text = reply("Click.", call("left_click", coordinate=[1, 1]))
    decider, client, _ = make_decider(
        [completion(text, finish_reason="length", prompt_tokens=700, completion_tokens=512)] * 3
    )
    with pytest.raises(DecisionError) as info:
        decider.decide(context())
    assert len(client.requests) == 1
    assert info.value.usage == Usage(input_tokens=700, output_tokens=512, cost_usd=Decimal(0))


@pytest.mark.parametrize("content", [None, ""], ids=["none", "leer"])
def test_empty_reply_is_decision_error(content: str | None) -> None:
    decider, client, _ = make_decider([completion(content)] * 3)
    with pytest.raises(DecisionError):
        decider.decide(context())
    assert len(client.requests) == 1


# --- Abschnitt 5, Punkt 5: Nachfragen bei Formatfehlern --------------------------------------


def test_format_error_is_retried_with_hint_and_usage_is_summed() -> None:
    decider, client, _ = make_decider(
        [
            completion("Action: I will click OK.", prompt_tokens=1000, completion_tokens=20),
            answer(
                "Click.",
                "left_click",
                coordinate=[500, 500],
                prompt_tokens=1100,
                completion_tokens=30,
            ),
        ]
    )
    decision = decider.decide(context())
    assert decision.action == Click(point=Point(x=640, y=400))
    assert len(client.requests) == 2
    assert RETRY_HINT not in user_text(client.requests[0])
    assert RETRY_HINT in user_text(client.requests[1])
    assert decision.usage == Usage(input_tokens=2100, output_tokens=50, cost_usd=Decimal(0))


def test_retry_keeps_the_image_window() -> None:
    config = GuiOwlConfig(image_window=2)
    decider, client, _ = make_decider(
        [completion("kaputt"), completion("kaputt"), answer("Ok.", "wait")], config
    )
    decider.decide(context())
    for request in client.requests:
        assert len(all_images(request)) <= 2
        assert messages_of(request)[0]["role"] == "system"
        assert request["temperature"] == 0
        assert request["max_tokens"] == 512


def test_format_errors_beyond_retries_raise_decision_error_with_summed_usage() -> None:
    decider, client, _ = make_decider(
        [completion("kaputt", prompt_tokens=100 * k, completion_tokens=k) for k in (1, 2, 3, 4)]
    )
    with pytest.raises(DecisionError) as info:
        decider.decide(context())
    assert len(client.requests) == 3
    assert info.value.usage == Usage(input_tokens=600, output_tokens=6, cost_usd=Decimal(0))


@pytest.mark.parametrize("retries", [0, 1, 4])
def test_number_of_retries_follows_config(retries: int) -> None:
    decider, client, _ = make_decider(
        [completion("kaputt")] * (retries + 3), GuiOwlConfig(max_parse_retries=retries)
    )
    with pytest.raises(DecisionError):
        decider.decide(context())
    assert len(client.requests) == retries + 1


@pytest.mark.parametrize(
    "bad",
    [
        pytest.param(reply("X.", call("open_app", text="Mail")), id="unbekannte-aktion"),
        pytest.param(reply("X.", {"name": "other", "arguments": {"action": "wait"}}), id="name"),
        pytest.param("Action: X.\n<tool_call>\n{kaputt}\n</tool_call>", id="json"),
    ],
)
def test_every_format_error_kind_is_retried(bad: str) -> None:
    decider, client, _ = make_decider([completion(bad), answer("Ok.", "wait")])
    decider.decide(context())
    assert len(client.requests) == 2
