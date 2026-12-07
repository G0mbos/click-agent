"""Ganze Kette ohne Netz (docs/SPEC-CLAUDE-CLIENT.md, 6.7 und 6.5 „Vertrag“).

`ClaudeDecider` + `AnthropicMessagesClient(build_anthropic(...))` + `PillowImageScaler`, der
Transport ist ein `httpx2.MockTransport`. Der Screenshot ist ein echtes PNG in Bildschirmgröße
2560x1600; das Modell sieht 1280x800 (Faktor 1/2: Bildpunkt (x, y) → Bildschirm (2x+1, 2y+1)).
"""

from __future__ import annotations

import base64
import json
import time
from collections.abc import Callable
from pathlib import Path

import anthropic
import httpx2
import pytest
from claude_fakes import (
    all_images,
    as_dict,
    big_screen,
    context,
    message,
    message_json,
    observation,
    sdk_usage,
    sonnet_cost,
    status_response,
    tool_use,
)
from png_tools import PNG_SIGNATURE, header_of, solid_png
from pydantic import SecretStr

from click_agent.core.protocols import DecisionError, Usage
from click_agent.deciders import claude_client
from click_agent.deciders.claude import ClaudeConfig, ClaudeDecider, ClaudeFatalError
from click_agent.deciders.claude_client import (
    AnthropicMessagesClient,
    ClaudeSettings,
    build_anthropic,
)
from click_agent.deciders.image_scaler import PillowImageScaler
from click_agent.domain.actions import Click, Point

KEY = "sk-test-GEHEIM-1234567890"  # gitleaks:allow (Test-Dummy, kein echter Key)

type Handler = Callable[[httpx2.Request], httpx2.Response]


@pytest.fixture(autouse=True)
def _isolated(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_BASE_URL", "ANTHROPIC_AUTH_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)


class Recorder:
    def __init__(self, respond: Handler) -> None:
        self.requests: list[httpx2.Request] = []
        self._respond = respond

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        return self._respond(request)


def _decider(respond: Handler) -> tuple[ClaudeDecider, Recorder]:
    recorder = Recorder(respond)
    config = ClaudeConfig()
    settings = ClaudeSettings(anthropic_api_key=SecretStr(KEY), _env_file=None)
    http_client = anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(recorder))
    client = AnthropicMessagesClient(build_anthropic(settings, config, http_client=http_client))
    return ClaudeDecider(config, client, PillowImageScaler()), recorder


def _click_answer(request: httpx2.Request) -> httpx2.Response:
    answer = message(
        [tool_use("left_click", {"coordinate": [10, 20]}, block_id="toolu_I1")],
        usage=sdk_usage(1000, 500),
    )
    return httpx2.Response(200, json=message_json(answer))


def _status(code: int, error_type: str) -> Handler:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return status_response(code, error_type)

    return handler


def test_valid_tool_use_answer_becomes_one_click_with_screen_coordinates() -> None:
    decider, recorder = _decider(_click_answer)
    screen = big_screen()
    ctx = context(obs=observation(screen, image=solid_png(screen.width, screen.height)))

    decision = decider.decide(ctx)

    assert decision.action == Click(point=Point(x=21, y=41))
    assert decision.usage == Usage(
        input_tokens=1000, output_tokens=500, cost_usd=sonnet_cost(1000, 500)
    )
    assert len(recorder.requests) == 1


def test_request_carries_scaled_png_and_key_over_the_wire() -> None:
    decider, recorder = _decider(_click_answer)
    screen = big_screen()
    raw = solid_png(screen.width, screen.height)
    decider.decide(context(obs=observation(screen, image=raw)))

    request = recorder.requests[0]
    assert request.url.path == "/v1/messages"
    assert request.headers["x-api-key"] == KEY
    body = as_dict(json.loads(request.content))
    assert body["model"] == "claude-sonnet-5-5"
    assert "stream" not in body
    images = all_images(body)
    assert len(images) == 1
    sent = images[0]
    assert sent.startswith(PNG_SIGNATURE)
    header = header_of(sent)
    assert (header.width, header.height) == (1280, 800)
    assert base64.b64encode(raw).decode() not in request.content.decode()


def test_rate_limit_over_the_wire_is_decision_error_without_usage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(time, "sleep", lambda _seconds: None)  # SDK-Retries ohne echtes Warten
    decider, recorder = _decider(_status(429, "rate_limit_error"))
    screen = big_screen()
    ctx = context(obs=observation(screen, image=solid_png(screen.width, screen.height)))
    with pytest.raises(DecisionError) as info:
        decider.decide(ctx)
    assert info.value.usage is None
    # SPEC-ROBUSTHEIT.md 1.0, Abschnitt 3: das SDK wiederholt, danach kommt der Fehler an.
    assert len(recorder.requests) == 1 + claude_client.API_MAX_RETRIES


def test_authentication_error_over_the_wire_is_fatal_and_hides_key() -> None:
    decider, recorder = _decider(_status(401, "authentication_error"))
    screen = big_screen()
    ctx = context(obs=observation(screen, image=solid_png(screen.width, screen.height)))
    with pytest.raises(ClaudeFatalError) as info:
        decider.decide(ctx)
    assert KEY not in str(info.value)
    assert len(recorder.requests) == 1
