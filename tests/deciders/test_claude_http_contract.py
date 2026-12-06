"""Contract über den echten SDK-Client mit `httpx2.MockTransport` (Spezifikation 1.1, 8 und 10).

Kein Netzwerk: Der Transport beantwortet jeden Request im Prozess. Der Wrapper `SdkClient` ist
Testcode und ruft `client.messages.create(**params)` auf; damit prüft das SDK auch, dass alle
Schlüssel des Requests echte Parameter von `messages.create` sind und der Body JSON-fähig ist.
"""

from __future__ import annotations

import base64
import json
from collections.abc import Callable, Mapping

import anthropic
import httpx2
import pytest
from anthropic.types import Message
from claude_fakes import (
    FAKE_PNG,
    FakeImageScaler,
    as_dict,
    as_list,
    blocks_of,
    context,
    message,
    message_json,
    sdk_usage,
    sonnet_cost,
    status_response,
    step,
    thinking,
    tool_results,
    tool_use,
)

from click_agent.core.protocols import DecisionError, StepOutcome, Usage
from click_agent.deciders.claude import ClaudeConfig, ClaudeDecider, ClaudeFatalError
from click_agent.domain.actions import Click, Point

API_KEY = "sk-ant-test-GEHEIM-0000"

type Handler = Callable[[httpx2.Request], httpx2.Response]


class SdkClient:
    """Dünner Wrapper: echter `anthropic.Anthropic`-Client als `MessagesClient`."""

    def __init__(self, handler: Handler) -> None:
        self.bodies: list[dict[str, object]] = []

        def recording(request: httpx2.Request) -> httpx2.Response:
            self.bodies.append(as_dict(json.loads(request.content)))
            return handler(request)

        self._client = anthropic.Anthropic(
            api_key=API_KEY,
            http_client=anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(recording)),
            max_retries=0,
        )

    def create(self, params: Mapping[str, object]) -> Message:
        create: Callable[..., object] = self._client.messages.create
        result = create(**params)
        assert isinstance(result, Message)
        return result


def _decider(handler: Handler) -> tuple[ClaudeDecider, SdkClient]:
    client = SdkClient(handler)
    return ClaudeDecider(ClaudeConfig(), client, FakeImageScaler()), client


def _status(code: int, error_type: str = "api_error") -> Handler:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return status_response(code, error_type)

    return handler


def _raise(error: Callable[[httpx2.Request], Exception]) -> Handler:
    def handler(request: httpx2.Request) -> httpx2.Response:
        raise error(request)

    return handler


def _replies(*answers: Message) -> Handler:
    queue = list(answers)

    def handler(request: httpx2.Request) -> httpx2.Response:
        assert request.method == "POST"
        assert request.url.path == "/v1/messages"
        assert queue, "keine Antwort mehr vorbereitet"
        return httpx2.Response(200, json=message_json(queue.pop(0)))

    return handler


# --- Fehlerabbildung mit echten Statuscodes (Abschnitt 8) -----------------------------------


@pytest.mark.parametrize(
    ("code", "error_type"),
    [
        (429, "rate_limit_error"),
        (529, "overloaded_error"),
        (500, "api_error"),
        (502, "api_error"),
        (503, "api_error"),
        (504, "timeout_error"),
        (408, "timeout_error"),
        (499, "api_error"),
    ],
)
def test_transient_http_status_is_decision_error_without_usage(code: int, error_type: str) -> None:
    decider, client = _decider(_status(code, error_type))
    with pytest.raises(DecisionError) as info:
        decider.decide(context())
    assert info.value.usage is None
    assert len(client.bodies) == 1, "der Adapter wiederholt nicht selbst"
    assert str(code) in str(info.value)


@pytest.mark.parametrize(
    ("code", "error_type"),
    [
        (400, "invalid_request_error"),
        (401, "authentication_error"),
        (403, "permission_error"),
        (413, "request_too_large"),
        (404, "not_found_error"),
        (422, "invalid_request_error"),
    ],
)
def test_permanent_http_status_is_fatal(code: int, error_type: str) -> None:
    decider, _ = _decider(_status(code, error_type))
    with pytest.raises(ClaudeFatalError) as info:
        decider.decide(context())
    assert str(code) in str(info.value)


@pytest.mark.parametrize(
    "error",
    [
        lambda r: httpx2.ConnectError("Verbindung abgelehnt", request=r),
        lambda r: httpx2.ReadTimeout("zu langsam", request=r),
        lambda r: httpx2.ConnectTimeout("zu langsam", request=r),
    ],
    ids=["connect-error", "read-timeout", "connect-timeout"],
)
def test_connection_problem_is_decision_error_without_usage(
    error: Callable[[httpx2.Request], Exception],
) -> None:
    decider, _ = _decider(_raise(error))
    with pytest.raises(DecisionError) as info:
        decider.decide(context())
    assert info.value.usage is None


@pytest.mark.parametrize("code", [401, 529, 400])
def test_error_message_never_contains_api_key_or_image(code: int) -> None:
    decider, _ = _decider(_status(code))
    with pytest.raises((DecisionError, ClaudeFatalError)) as info:
        decider.decide(context())
    text = str(info.value)
    assert API_KEY not in text
    assert "GEHEIM" not in text
    assert base64.b64encode(FAKE_PNG).decode() not in text


# --- Gesamter Weg einer erfolgreichen Antwort -----------------------------------------------


def test_successful_answer_travels_full_path() -> None:
    answer = message(
        [
            thinking("Ich sehe das Fenster.", signature="sig-HTTP-1"),
            tool_use("left_click", {"coordinate": [10, 20]}, block_id="toolu_H1"),
        ],
        usage=sdk_usage(1000, 500),
    )
    decider, client = _decider(_replies(answer))
    decision = decider.decide(context())
    assert decision.action == Click(point=Point(x=21, y=41))
    assert decision.usage == Usage(
        input_tokens=1000, output_tokens=500, cost_usd=sonnet_cost(1000, 500)
    )

    body = client.bodies[0]
    assert body["model"] == "claude-sonnet-5-5"
    tool_types = [as_dict(t).get("type") for t in as_list(body["tools"])]
    assert "computer_toolset_20260801" in tool_types
    first = as_dict(as_list(body["messages"])[0])
    images = [b for b in blocks_of(first) if b.get("type") == "image"]
    assert len(images) == 1
    data = as_dict(images[0]["source"])["data"]
    assert isinstance(data, str)
    assert base64.b64decode(data) == FAKE_PNG


def test_second_request_over_http_carries_assistant_turn_and_tool_result() -> None:
    first_answer = message(
        [
            thinking("Erst klicken.", signature="sig-HTTP-2"),
            tool_use("left_click", {"coordinate": [10, 20]}, block_id="toolu_H2"),
        ]
    )
    second_answer = message([tool_use("type", {"text": "hallo"}, block_id="toolu_H3")])
    decider, client = _decider(_replies(first_answer, second_answer))
    first = decider.decide(context())
    decider.decide(context([step(1, first.action, StepOutcome.EXECUTED)]))

    assert len(client.bodies) == 2
    messages = [as_dict(m) for m in as_list(client.bodies[1]["messages"])]
    assistant = messages[-2]
    assert assistant["role"] == "assistant"
    blocks = blocks_of(assistant)
    signatures = [b.get("signature") for b in blocks if b.get("type") == "thinking"]
    assert signatures == ["sig-HTTP-2"]
    results = tool_results(messages[-1])
    assert [r["tool_use_id"] for r in results] == ["toolu_H2"]
    assert results[0]["toolset_name"] == "computer"
