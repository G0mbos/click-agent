"""Wiederholen bei vorübergehenden API-Fehlern über das SDK (SPEC-ROBUSTHEIT.md 1.0, Abschnitt 3).

Ändert SPEC-CLAUDE-CLIENT.md, Abschnitt 4 und Garantien 6.3 und 6.5: `build_anthropic` setzt
`max_retries=API_MAX_RETRIES`; ein dauerhafter vorübergehender Fehler ergibt genau
`1 + API_MAX_RETRIES` Requests, 400 und 401 genau einen.

Kein Netzwerk, kein echtes Warten: Der Transport ist ein `httpx2.MockTransport`, und `time.sleep`
wird per `monkeypatch` durch einen Rekorder ersetzt. Das SDK 2.17.0 schläft zwischen den Versuchen
über `time.sleep` (`anthropic/_base_client.py`, `_sleep_for_retry`).
"""

from __future__ import annotations

import time
from collections.abc import Callable
from pathlib import Path

import anthropic
import httpx2
import pytest
from anthropic.types import Message
from claude_fakes import (
    FakeImageScaler,
    context,
    message,
    message_json,
    sdk_usage,
    status_response,
    tool_use,
)
from pydantic import SecretStr

from click_agent.core.protocols import DecisionError
from click_agent.deciders.claude import ClaudeConfig, ClaudeDecider, ClaudeFatalError
from click_agent.deciders.claude_client import (
    API_MAX_RETRIES,
    AnthropicMessagesClient,
    ClaudeSettings,
    build_anthropic,
)
from click_agent.domain.actions import Click

KEY = "sk-test-GEHEIM-1234567890"  # gitleaks:allow (Test-Dummy, kein echter Key)

type Handler = Callable[[httpx2.Request], httpx2.Response]


@pytest.fixture(autouse=True)
def _isolated(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_BASE_URL", "ANTHROPIC_AUTH_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)


@pytest.fixture(autouse=True)
def sdk_sleeps(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """Ersetzt `time.sleep` (auch das des SDK) durch einen Rekorder: kein echtes Warten."""
    calls: list[float] = []
    monkeypatch.setattr(time, "sleep", calls.append)
    return calls


class Recorder:
    def __init__(self, respond: Handler) -> None:
        self.requests: list[httpx2.Request] = []
        self._respond = respond

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        return self._respond(request)


def _sdk_client(respond: Handler) -> tuple[anthropic.Anthropic, Recorder]:
    recorder = Recorder(respond)
    settings = ClaudeSettings(anthropic_api_key=SecretStr(KEY), _env_file=None)
    http_client = anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(recorder))
    return build_anthropic(settings, ClaudeConfig(), http_client=http_client), recorder


def _wrapper(respond: Handler) -> tuple[AnthropicMessagesClient, Recorder]:
    client, recorder = _sdk_client(respond)
    return AnthropicMessagesClient(client), recorder


def _params() -> dict[str, object]:
    return {
        "model": "claude-haiku-5-5",
        "max_tokens": 100,
        "messages": [{"role": "user", "content": [{"type": "text", "text": "Hallo"}]}],
    }


def _answer_json() -> object:
    answer = message(
        [tool_use("left_click", {"coordinate": [10, 20]}, block_id="toolu_R1")],
        usage=sdk_usage(100, 20),
        message_id="msg_R1",
    )
    return message_json(answer)


def _status(code: int, error_type: str, headers: dict[str, str] | None = None) -> Handler:
    def handler(request: httpx2.Request) -> httpx2.Response:
        response = status_response(code, error_type)
        for name, value in (headers or {}).items():
            response.headers[name] = value
        return response

    return handler


def _sequence(*handlers: Handler) -> Handler:
    """Antwortet der Reihe nach mit den Handlern; danach scheitert der Test."""
    queue = list(handlers)

    def handler(request: httpx2.Request) -> httpx2.Response:
        assert queue, "mehr Requests als erwartet"
        return queue.pop(0)(request)

    return handler


def _ok(request: httpx2.Request) -> httpx2.Response:
    return httpx2.Response(200, json=_answer_json())


def _raise(error: Callable[[httpx2.Request], Exception]) -> Handler:
    def handler(request: httpx2.Request) -> httpx2.Response:
        raise error(request)

    return handler


# --- Konstante und Fabrik (Abschnitt 4, Garantie 6.3) ---------------------------------------


def test_api_max_retries_is_three() -> None:
    assert API_MAX_RETRIES == 3


def test_factory_sets_max_retries_to_api_max_retries() -> None:
    client, _ = _sdk_client(_ok)
    assert client.max_retries == API_MAX_RETRIES


# --- Dauerhafte vorübergehende Fehler (Garantie 6.5) ----------------------------------------


@pytest.mark.parametrize(
    ("code", "error_type", "expected"),
    [
        (429, "rate_limit_error", anthropic.RateLimitError),
        (529, "overloaded_error", anthropic.OverloadedError),
        (500, "api_error", anthropic.InternalServerError),
        (502, "api_error", anthropic.InternalServerError),
        (503, "api_error", anthropic.InternalServerError),
        (504, "timeout_error", anthropic.InternalServerError),
    ],
)
def test_persistent_transient_status_gives_one_plus_max_retries_requests(
    code: int, error_type: str, expected: type[anthropic.APIStatusError]
) -> None:
    wrapper, recorder = _wrapper(_status(code, error_type))
    with pytest.raises(expected) as info:
        wrapper.create(_params())
    assert info.value.status_code == code
    assert len(recorder.requests) == 1 + API_MAX_RETRIES


@pytest.mark.parametrize(
    "error",
    [
        lambda r: httpx2.ConnectError("Verbindung abgelehnt", request=r),
        lambda r: httpx2.ReadTimeout("zu langsam", request=r),
    ],
    ids=["connect-error", "read-timeout"],
)
def test_persistent_connection_problem_gives_one_plus_max_retries_requests(
    error: Callable[[httpx2.Request], Exception], sdk_sleeps: list[float]
) -> None:
    wrapper, recorder = _wrapper(_raise(error))
    with pytest.raises(anthropic.APIConnectionError):
        wrapper.create(_params())
    assert len(recorder.requests) == 1 + API_MAX_RETRIES
    # Ohne Header: exponentielles Warten, laut SDK höchstens 8 s pro Pause.
    assert len(sdk_sleeps) == API_MAX_RETRIES
    assert all(0 < s <= 8.0 for s in sdk_sleeps)


@pytest.mark.parametrize(
    ("code", "error_type"),
    [(400, "invalid_request_error"), (401, "authentication_error"), (403, "permission_error")],
)
def test_permanent_status_is_not_retried(
    code: int, error_type: str, sdk_sleeps: list[float]
) -> None:
    wrapper, recorder = _wrapper(_status(code, error_type))
    with pytest.raises(anthropic.APIStatusError) as info:
        wrapper.create(_params())
    assert info.value.status_code == code
    assert len(recorder.requests) == 1
    assert sdk_sleeps == []


# --- Erholung und retry-after-ms ------------------------------------------------------------


def test_rate_limit_followed_by_success_returns_message() -> None:
    wrapper, recorder = _wrapper(_sequence(_status(429, "rate_limit_error"), _ok))
    result = wrapper.create(_params())
    assert isinstance(result, Message)
    assert result.id == "msg_R1"
    assert len(recorder.requests) == 2


def test_overload_then_server_error_then_success_returns_message() -> None:
    wrapper, recorder = _wrapper(
        _sequence(_status(529, "overloaded_error"), _status(503, "api_error"), _ok)
    )
    assert isinstance(wrapper.create(_params()), Message)
    assert len(recorder.requests) == 3


def test_retry_after_ms_header_sets_the_pause(sdk_sleeps: list[float]) -> None:
    rate_limited = _status(429, "rate_limit_error", headers={"retry-after-ms": "1234"})
    wrapper, _ = _wrapper(_sequence(rate_limited, _ok))
    wrapper.create(_params())
    assert sdk_sleeps == [pytest.approx(1.234)]


def test_retry_after_ms_is_used_for_every_retry(sdk_sleeps: list[float]) -> None:
    wrapper, recorder = _wrapper(
        _status(429, "rate_limit_error", headers={"retry-after-ms": "250"})
    )
    with pytest.raises(anthropic.RateLimitError):
        wrapper.create(_params())
    assert len(recorder.requests) == 1 + API_MAX_RETRIES
    assert sdk_sleeps == [pytest.approx(0.25)] * API_MAX_RETRIES


# --- Ganze Kette mit dem Adapter (Abschnitt 3: Einordnung unverändert) ----------------------


def _decider(respond: Handler) -> tuple[ClaudeDecider, Recorder]:
    wrapper, recorder = _wrapper(respond)
    return ClaudeDecider(ClaudeConfig(), wrapper, FakeImageScaler()), recorder


def test_adapter_gets_decision_after_transient_error_and_retry() -> None:
    decider, recorder = _decider(_sequence(_status(529, "overloaded_error"), _ok))
    decision = decider.decide(context())
    assert isinstance(decision.action, Click)
    assert len(recorder.requests) == 2


def test_adapter_turns_exhausted_retries_into_decision_error_without_usage() -> None:
    decider, recorder = _decider(_status(429, "rate_limit_error"))
    with pytest.raises(DecisionError) as info:
        decider.decide(context())
    assert info.value.usage is None
    assert "429" in str(info.value)
    assert len(recorder.requests) == 1 + API_MAX_RETRIES


def test_adapter_treats_401_as_fatal_after_exactly_one_request() -> None:
    decider, recorder = _decider(_status(401, "authentication_error"))
    with pytest.raises(ClaudeFatalError):
        decider.decide(context())
    assert len(recorder.requests) == 1
