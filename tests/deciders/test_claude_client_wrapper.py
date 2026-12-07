"""`AnthropicMessagesClient` über `httpx2.MockTransport` (SPEC-CLAUDE-CLIENT.md, 5 und 6.4-6.6).

Kein Netzwerk: Der Transport beantwortet jeden Request im Prozess und zeichnet ihn auf. Der
SDK-Client kommt aus `build_anthropic`, also mit den festen Optionen der Fabrik.
"""

from __future__ import annotations

import copy
import json
import time
from collections.abc import Callable, Iterator, Mapping
from pathlib import Path

import anthropic
import httpx2
import pytest
from anthropic.types import Message
from claude_fakes import as_dict, message, message_json, sdk_usage, status_response, tool_use
from pydantic import SecretStr

from click_agent.deciders.claude import ClaudeConfig, MessagesClient
from click_agent.deciders.claude_client import (
    AnthropicMessagesClient,
    ClaudeSettings,
    build_anthropic,
)

KEY = "sk-test-GEHEIM-1234567890"  # gitleaks:allow (Test-Dummy, kein echter Key)

type Handler = Callable[[httpx2.Request], httpx2.Response]


@pytest.fixture(autouse=True)
def _isolated(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_BASE_URL", "ANTHROPIC_AUTH_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)


@pytest.fixture(autouse=True)
def _no_real_sleep(monkeypatch: pytest.MonkeyPatch) -> None:
    """Das SDK wiederholt seit SPEC-ROBUSTHEIT.md 1.0 und schläft dazwischen: nie echt warten."""
    monkeypatch.setattr(time, "sleep", lambda _seconds: None)


class Recorder:
    """Transport-Handler, der jeden Request speichert und an `respond` weitergibt."""

    def __init__(self, respond: Handler) -> None:
        self.requests: list[httpx2.Request] = []
        self._respond = respond

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        return self._respond(request)


def _wrapper(respond: Handler) -> tuple[AnthropicMessagesClient, Recorder]:
    recorder = Recorder(respond)
    settings = ClaudeSettings(anthropic_api_key=SecretStr(KEY), _env_file=None)
    http_client = anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(recorder))
    client = build_anthropic(settings, ClaudeConfig(), http_client=http_client)
    return AnthropicMessagesClient(client), recorder


def _answer() -> Message:
    return message(
        [tool_use("left_click", {"coordinate": [10, 20]}, block_id="toolu_W1")],
        usage=sdk_usage(321, 54),
        message_id="msg_W1",
    )


def _ok(request: httpx2.Request) -> httpx2.Response:
    return httpx2.Response(200, json=message_json(_answer()))


def _status(code: int, error_type: str) -> Handler:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return status_response(code, error_type)

    return handler


def _connect_error(request: httpx2.Request) -> httpx2.Response:
    raise httpx2.ConnectError("Verbindung abgelehnt", request=request)


def _params() -> dict[str, object]:
    """Ein Request wie vom Adapter: verschachtelt, mit Bild, Tools und Thinking-Optionen."""
    return {
        "model": "claude-haiku-5-5",
        "max_tokens": 1000,
        "system": [{"type": "text", "text": "Du bist ein Agent."}],
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "Klicke auf OK."},
                    {
                        "type": "image",
                        "source": {"type": "base64", "media_type": "image/png", "data": "iVBORw=="},
                    },
                ],
            }
        ],
        "tools": [{"type": "computer_toolset_20260801", "name": "computer"}],
        "thinking": {"type": "adaptive"},
    }


# --- Erfolgreicher Request (Garantie 4) -----------------------------------------------------


def test_wrapper_satisfies_messages_client_protocol() -> None:
    wrapper, _ = _wrapper(_ok)
    client: MessagesClient = wrapper
    assert isinstance(client.create(_params()), Message)


def test_create_sends_exactly_one_post_to_messages_endpoint() -> None:
    wrapper, recorder = _wrapper(_ok)
    wrapper.create(_params())
    assert len(recorder.requests) == 1
    request = recorder.requests[0]
    assert request.method == "POST"
    assert request.url.path == "/v1/messages"
    assert str(request.url).startswith("https://api.anthropic.com/")


def test_create_sends_params_unchanged_as_json_body() -> None:
    wrapper, recorder = _wrapper(_ok)
    wrapper.create(_params())
    assert as_dict(json.loads(recorder.requests[0].content)) == _params()


def test_create_sends_api_key_and_version_headers() -> None:
    wrapper, recorder = _wrapper(_ok)
    wrapper.create(_params())
    headers = recorder.requests[0].headers
    assert headers["x-api-key"] == KEY
    assert headers.get("anthropic-version")


def test_auth_token_from_environment_is_never_sent(monkeypatch: pytest.MonkeyPatch) -> None:
    """Klarstellung 1.1, Abschnitt 10.2: nur `x-api-key`, nie ein `Authorization`-Header."""
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "tok-test-FREMD-9999999999")
    wrapper, recorder = _wrapper(_ok)
    wrapper.create(_params())
    headers = recorder.requests[0].headers
    assert "authorization" not in headers
    assert headers["x-api-key"] == KEY
    assert all("FREMD" not in value for value in headers.values())


def test_create_returns_parsed_message() -> None:
    wrapper, _ = _wrapper(_ok)
    result = wrapper.create(_params())
    assert isinstance(result, Message)
    assert result == _answer()
    assert result.id == "msg_W1"
    assert result.stop_reason == "tool_use"
    assert result.usage.input_tokens == 321
    assert result.usage.output_tokens == 54
    assert [block.type for block in result.content] == ["tool_use"]


def test_create_does_not_modify_params() -> None:
    wrapper, _ = _wrapper(_ok)
    params = _params()
    before = copy.deepcopy(params)
    wrapper.create(params)
    assert params == before


def test_create_accepts_read_only_mapping() -> None:
    """`params` ist ein `Mapping`; auch ein Nicht-dict wird korrekt gesendet."""

    class ReadOnly(Mapping[str, object]):
        def __init__(self, data: dict[str, object]) -> None:
            self._data = data

        def __getitem__(self, key: str) -> object:
            return self._data[key]

        def __iter__(self) -> Iterator[str]:
            return iter(self._data)

        def __len__(self) -> int:
            return len(self._data)

    wrapper, recorder = _wrapper(_ok)
    wrapper.create(ReadOnly(_params()))
    assert as_dict(json.loads(recorder.requests[0].content)) == _params()


# --- Fehler gehen unverändert durch (Garantie 5) --------------------------------------------


@pytest.mark.parametrize(
    ("code", "error_type", "expected"),
    [
        (401, "authentication_error", anthropic.AuthenticationError),
        (429, "rate_limit_error", anthropic.RateLimitError),
        (529, "overloaded_error", anthropic.OverloadedError),
        (500, "api_error", anthropic.InternalServerError),
    ],
)
def test_http_error_status_raises_sdk_error_unchanged(
    code: int, error_type: str, expected: type[anthropic.APIStatusError]
) -> None:
    # Zahl der Requests (Retries) prüft test_claude_client_retries.py (SPEC-ROBUSTHEIT.md, 3).
    wrapper, _ = _wrapper(_status(code, error_type))
    with pytest.raises(expected) as info:
        wrapper.create(_params())
    assert info.value.status_code == code


def test_connection_error_raises_sdk_connection_error() -> None:
    wrapper, _ = _wrapper(_connect_error)
    with pytest.raises(anthropic.APIConnectionError):
        wrapper.create(_params())


# --- Schutzprüfung `stream` (Garantie 6) ----------------------------------------------------


@pytest.mark.parametrize("value", [True, False, None], ids=["true", "false", "none"])
def test_stream_in_params_is_rejected_without_request(value: object) -> None:
    wrapper, recorder = _wrapper(_ok)
    params = {**_params(), "stream": value}
    before = copy.deepcopy(params)
    with pytest.raises(ValueError, match="stream"):
        wrapper.create(params)
    assert recorder.requests == []
    assert params == before
