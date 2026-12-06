"""Request an die Messages API (docs/SPEC-CLAUDE-ADAPTER.md, Abschnitte 3, 4 und Garantie 8).

Geprüft wird nur, was spezifiziert ist: Felder, Toolset-Konfiguration, eigene Tools, Bilder in der
Bildgröße. Der Inhalt des Systemprompts ist frei.
"""

from __future__ import annotations

import pytest
from anthropic.types import Message
from claude_fakes import (
    DISABLED_MEMBERS,
    ENABLED_MEMBERS,
    FAKE_PNG,
    RAW_SCREENSHOT,
    TOOLSET_TYPE,
    all_images,
    as_dict,
    as_list,
    big_screen,
    blocks_of,
    context,
    images_in,
    make_decider,
    make_task,
    message,
    messages_of,
    observation,
    texts_in,
    tool_use,
)
from pydantic import ValidationError

from click_agent.core.protocols import DecisionError
from click_agent.deciders.claude import ClaudeConfig
from click_agent.domain.geometry import ImageSize
from click_agent.domain.task import ScreenSize


def _click_reply() -> list[Message]:
    return [message([tool_use("left_click", {"coordinate": [10, 20]})])]


def _first_request() -> dict[str, object]:
    decider, client, _ = make_decider([message([tool_use("left_click", {"coordinate": [1, 1]})])])
    decider.decide(context())
    assert len(client.requests) == 1
    return client.requests[0]


def _tools(request: dict[str, object]) -> list[dict[str, object]]:
    return [as_dict(t) for t in as_list(request["tools"])]


def _toolset(request: dict[str, object]) -> dict[str, object]:
    sets = [t for t in _tools(request) if t.get("type") == TOOLSET_TYPE]
    assert len(sets) == 1, "genau ein computer_toolset_20260801 erwartet"
    return sets[0]


def _custom_tool(request: dict[str, object], name: str) -> dict[str, object]:
    found = [t for t in _tools(request) if t.get("name") == name]
    assert len(found) == 1, f"eigenes Tool {name!r} fehlt oder ist doppelt"
    return found[0]


# --- ClaudeConfig (Abschnitt 3) -------------------------------------------------------------


def test_config_defaults_match_specification() -> None:
    config = ClaudeConfig()
    assert config.model == "claude-sonnet-5-5"
    assert config.max_tokens == 16000
    assert config.effort == "medium"
    assert config.timeout_seconds == 90.0


@pytest.mark.parametrize(
    "kwargs",
    [
        {"max_tokens": 0},
        {"max_tokens": -1},
        {"timeout_seconds": 0.0},
        {"timeout_seconds": -5.0},
        {"model": "claude-opus-5-5"},
        {"effort": "high"},
        {"unknown_field": 1},
    ],
)
def test_config_rejects_invalid_values(kwargs: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        ClaudeConfig.model_validate(kwargs)


def test_config_is_frozen() -> None:
    config = ClaudeConfig()
    with pytest.raises(ValidationError):
        config.max_tokens = 5  # type: ignore[misc]  # Absicht: frozen prüfen


# --- Felder des Requests (Abschnitt 4) --------------------------------------------------------


def test_request_uses_model_and_max_tokens_from_config() -> None:
    decider, client, _ = make_decider(
        [message([tool_use("left_click", {"coordinate": [1, 1]})])],
        model="claude-haiku-5-5",
        max_tokens=1234,
    )
    decider.decide(context())
    request = client.requests[0]
    assert request["model"] == "claude-haiku-5-5"
    assert request["max_tokens"] == 1234


def test_request_has_fixed_generation_settings() -> None:
    request = _first_request()
    assert request["tool_choice"] == {"type": "auto", "disable_parallel_tool_use": True}
    assert request["thinking"] == {"type": "adaptive", "display": "summarized"}
    assert request["output_config"] == {"effort": "medium"}
    assert request["cache_control"] == {"type": "ephemeral"}


def test_request_has_cached_system_prompt() -> None:
    request = _first_request()
    system = [as_dict(b) for b in as_list(request["system"])]
    assert system, "Systemprompt fehlt"
    assert any(isinstance(b.get("text"), str) and str(b["text"]).strip() for b in system)
    assert any(b.get("cache_control") == {"type": "ephemeral"} for b in system)


def test_request_has_exactly_toolset_and_two_custom_tools() -> None:
    request = _first_request()
    tools = _tools(request)
    assert len(tools) == 3
    _toolset(request)
    _custom_tool(request, "finish")
    _custom_tool(request, "ask_human")


@pytest.mark.parametrize("member", DISABLED_MEMBERS)
def test_toolset_disables_member(member: str) -> None:
    configs = as_dict(_toolset(_first_request())["configs"])
    assert as_dict(configs[member]).get("enabled") is False


@pytest.mark.parametrize("member", ENABLED_MEMBERS)
def test_toolset_keeps_member_enabled(member: str) -> None:
    configs = as_dict(_toolset(_first_request())["configs"])
    entry = as_dict(configs.get(member, {}))
    assert entry.get("enabled", True) is True


def test_finish_tool_requires_status_and_reason() -> None:
    tool = _custom_tool(_first_request(), "finish")
    schema = as_dict(tool["input_schema"])
    properties = as_dict(schema["properties"])
    status = as_dict(properties["status"])
    reason = as_dict(properties["reason"])
    assert set(as_list(status["enum"])) == {"success", "failure"}
    assert reason.get("type") == "string"
    assert set(as_list(schema["required"])) == {"status", "reason"}


def test_ask_human_tool_requires_question() -> None:
    tool = _custom_tool(_first_request(), "ask_human")
    schema = as_dict(tool["input_schema"])
    properties = as_dict(schema["properties"])
    assert as_dict(properties["question"]).get("type") == "string"
    assert as_list(schema["required"]) == ["question"]


# --- Erste Nutzer-Nachricht und Bild (Abschnitte 4 und 6) -------------------------------------


def test_first_request_is_single_user_message_with_goal_and_screenshot() -> None:
    decider, client, _ = make_decider(_click_reply())
    decider.decide(context(task=make_task(goal="Ziel-XYZ öffnen")))
    messages = messages_of(client.requests[0])
    assert len(messages) == 1
    assert messages[0]["role"] == "user"
    blocks = blocks_of(messages[0])
    assert any("Ziel-XYZ öffnen" in t for t in texts_in(blocks))
    assert images_in(blocks) == [FAKE_PNG]


def test_screenshot_is_scaled_to_geometry_image_size() -> None:
    decider, client, scaler = make_decider(_click_reply())
    decider.decide(context())
    assert scaler.calls, "Scaler wurde nicht aufgerufen"
    for png, size in scaler.calls:
        assert png == RAW_SCREENSHOT
        assert size == ImageSize(width=1280, height=800)
    assert all(img == FAKE_PNG for img in all_images(client.requests[0]))


def test_small_screen_is_sent_in_original_size() -> None:
    screen = ScreenSize(width=800, height=600)
    decider, _, scaler = make_decider(_click_reply())
    decider.decide(context(task=make_task(screen), obs=observation(screen)))
    assert {size for _, size in scaler.calls} == {ImageSize(width=800, height=600)}


def test_raw_screenshot_never_reaches_request() -> None:
    decider, client, _ = make_decider(_click_reply())
    decider.decide(context())
    assert RAW_SCREENSHOT not in all_images(client.requests[0])


def test_observation_size_differing_from_task_screen_is_decision_error() -> None:
    decider, _, _ = make_decider(_click_reply())
    ctx = context(
        task=make_task(big_screen()), obs=observation(ScreenSize(width=1920, height=1080))
    )
    with pytest.raises(DecisionError):
        decider.decide(ctx)
