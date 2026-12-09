"""Echter GUI-Owl-Client ohne Netz (docs/SPEC-GUI-OWL-ADAPTER.md, Abschnitte 2, 7 und 8).

- `GuiOwlSettings`: Key (sichtbares ASCII, nie in Meldungen) und Basis-URL nach festem Muster.
- `build_openai`: Key und URL nur aus den Einstellungen, `max_retries=2`, Timeout aus der Config.
- `OpenAIChatClient` + `GuiOwlDecider` gegen einen `httpx2.MockTransport` (das `openai`-SDK 3.66.0
  nutzt `httpx2`). `time.sleep` ist durch einen Rekorder ersetzt: kein echtes Warten.
"""

from __future__ import annotations

import base64
import copy
import json
import time
from collections.abc import Callable
from pathlib import Path

import httpx2
import openai
import pytest
from claude_fakes import as_dict, as_list
from gui_owl_fakes import TaggingScaler, answer, completion_json, context
from openai.types.chat import ChatCompletion
from pydantic import SecretStr, ValidationError

from click_agent.core.protocols import DecisionError
from click_agent.deciders.gui_owl import ChatClient, GuiOwlConfig, GuiOwlDecider, GuiOwlFatalError
from click_agent.deciders.gui_owl_client import GuiOwlSettings, OpenAIChatClient, build_openai
from click_agent.domain.actions import Click, Point

KEY = "sk-test-GUIOWL-GEHEIM-1234567890"  # gitleaks:allow (Test-Dummy, kein echter Key)
ENV_KEY = "sk-test-UMGEBUNG-5555555555"
DEFAULT_URL = "http://host.docker.internal:8000/v1"
LOCAL_URL = "http://127.0.0.1:8000/v1"
ENV_NAMES = (
    "GUI_OWL_API_KEY",
    "GUI_OWL_BASE_URL",
    "OPENAI_API_KEY",
    "OPENAI_BASE_URL",
    "OPENAI_ORG_ID",
    "OPENAI_PROJECT_ID",
)

type Handler = Callable[[httpx2.Request], httpx2.Response]


@pytest.fixture(autouse=True)
def _isolated(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for name in ENV_NAMES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)


@pytest.fixture(autouse=True)
def sdk_sleeps(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    calls: list[float] = []
    monkeypatch.setattr(time, "sleep", calls.append)
    return calls


def _settings(key: str = KEY, url: str = LOCAL_URL) -> GuiOwlSettings:
    return GuiOwlSettings(gui_owl_api_key=SecretStr(key), gui_owl_base_url=url, _env_file=None)


class Recorder:
    def __init__(self, respond: Handler) -> None:
        self.requests: list[httpx2.Request] = []
        self._respond = respond

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        return self._respond(request)


def _ok(request: httpx2.Request) -> httpx2.Response:
    body = completion_json(answer("Click on OK.", "left_click", coordinate=[500, 500]))
    return httpx2.Response(200, json=body)


def _status(code: int) -> Handler:
    def respond(request: httpx2.Request) -> httpx2.Response:
        # Manche Server spiegeln den Key in der Fehlermeldung; er darf trotzdem nie auftauchen.
        message = f"Incorrect API key provided: {KEY}"
        return httpx2.Response(code, json={"error": {"message": message, "code": code}})

    return respond


def _connect_error(request: httpx2.Request) -> httpx2.Response:
    raise httpx2.ConnectError("Verbindung abgelehnt", request=request)


def _no_request(request: httpx2.Request) -> httpx2.Response:
    raise AssertionError("In diesem Test darf kein Request gesendet werden")


def _sdk(
    respond: Handler, settings: GuiOwlSettings | None = None, config: GuiOwlConfig | None = None
) -> tuple[openai.OpenAI, Recorder]:
    recorder = Recorder(respond)
    http_client = openai.DefaultHttpx2Client(transport=httpx2.MockTransport(recorder))
    client = build_openai(
        settings or _settings(), config or GuiOwlConfig(), http_client=http_client
    )
    return client, recorder


def _decider(respond: Handler) -> tuple[GuiOwlDecider, Recorder]:
    sdk, recorder = _sdk(respond)
    return GuiOwlDecider(GuiOwlConfig(), OpenAIChatClient(sdk), TaggingScaler()), recorder


def _params() -> dict[str, object]:
    return {
        "model": "gui-owl-1.5-8b",
        "messages": [{"role": "user", "content": "Hallo"}],
        "temperature": 0,
        "max_tokens": 512,
    }


# --- GuiOwlSettings --------------------------------------------------------------------------


def test_key_and_default_url_are_read_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GUI_OWL_API_KEY", KEY)
    settings = GuiOwlSettings(_env_file=None)
    assert settings.gui_owl_api_key.get_secret_value() == KEY
    assert settings.gui_owl_base_url == DEFAULT_URL


def test_url_is_read_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GUI_OWL_API_KEY", KEY)
    monkeypatch.setenv("GUI_OWL_BASE_URL", LOCAL_URL)
    assert GuiOwlSettings(_env_file=None).gui_owl_base_url == LOCAL_URL


def test_key_is_read_from_explicit_env_file(tmp_path: Path) -> None:
    path = tmp_path / "test.env"
    path.write_text(f"GUI_OWL_API_KEY={KEY}\nGUI_OWL_BASE_URL={LOCAL_URL}\n", encoding="utf-8")
    settings = GuiOwlSettings(_env_file=path)
    assert settings.gui_owl_api_key.get_secret_value() == KEY
    assert settings.gui_owl_base_url == LOCAL_URL


def test_missing_key_is_rejected() -> None:
    with pytest.raises(ValidationError):
        GuiOwlSettings(_env_file=None)


def test_openai_api_key_is_not_a_substitute(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", ENV_KEY)
    with pytest.raises(ValidationError):
        GuiOwlSettings(_env_file=None)


def test_key_is_secret_in_repr() -> None:
    settings = _settings()
    assert KEY not in repr(settings)
    assert KEY not in str(settings)


@pytest.mark.parametrize(
    "url",
    [
        DEFAULT_URL,
        LOCAL_URL,
        "http://localhost:8000/v1",
        "http://localhost:18000/v1",
        "http://127.0.0.1:80/v1",
        "http://127.0.0.1:65535/v1",
    ],
)
def test_allowed_urls(url: str) -> None:
    assert _settings(url=url).gui_owl_base_url == url


@pytest.mark.parametrize(
    "url",
    [
        pytest.param("https://127.0.0.1:8000/v1", id="https"),
        pytest.param("http://evil.example:8000/v1", id="fremder-host"),
        pytest.param("http://127.0.0.1.evil.example:8000/v1", id="host-praefix"),
        pytest.param("http://localhost.evil.example:8000/v1", id="localhost-praefix"),
        pytest.param("http://user@127.0.0.1:8000/v1", id="userinfo"),
        pytest.param("http://evil.example@127.0.0.1:8000/v1", id="userinfo-host"),
        pytest.param("http://127.0.0.1/v1", id="ohne-port"),
        pytest.param("http://127.0.0.1:8/v1", id="port-einstellig"),
        pytest.param("http://127.0.0.1:123456/v1", id="port-sechsstellig"),
        pytest.param("http://127.0.0.1:8000", id="ohne-v1"),
        pytest.param("http://127.0.0.1:8000/v1/", id="schraegstrich-hinten"),
        pytest.param("http://127.0.0.1:8000/v2", id="v2"),
        pytest.param("http://127.0.0.1:8000/v1?x=1", id="query"),
        pytest.param("http://127.0.0.1:8000/v1#x", id="fragment"),
        pytest.param("http://127.0.0.1:8000/v1\n", id="zeilenumbruch"),
        pytest.param(" http://127.0.0.1:8000/v1", id="leerzeichen-vorne"),
        pytest.param("HTTP://127.0.0.1:8000/v1", id="grossbuchstaben"),
        pytest.param("http://0.0.0.0:8000/v1", id="alle-adressen"),
        pytest.param("http://[::1]:8000/v1", id="ipv6"),
        pytest.param("", id="leer"),
    ],
)
def test_rejected_urls(url: str) -> None:
    with pytest.raises(ValidationError) as info:
        _settings(url=url)
    assert KEY not in str(info.value)
    assert KEY not in repr(info.value)


@pytest.mark.parametrize(
    "key",
    [
        pytest.param("", id="leer"),
        pytest.param(" ", id="leerzeichen"),
        pytest.param(f" {KEY}", id="leerzeichen-vorne"),
        pytest.param(f"{KEY}\n", id="zeilenumbruch-hinten"),
        pytest.param("sk-test-GUIOWL-GEHEIM 1234567890", id="leerzeichen-innen"),
        pytest.param("sk-test-GUIOWL-GEHEIM\u00a01234567890", id="nbsp"),
        pytest.param("sk-test-GUIOWL-GEHEIM-\u00e41234567890", id="umlaut"),
        pytest.param("sk-test-GUIOWL-GEHEIM\x7f1234567890", id="del"),
    ],
)
def test_invalid_key_is_rejected_without_leaking_it(key: str) -> None:
    with pytest.raises(ValidationError) as info:
        _settings(key=key)
    for text in (str(info.value), repr(info.value)):
        assert "GEHEIM" not in text
        assert "1234567890" not in text


def test_invalid_key_from_environment_is_not_leaked(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GUI_OWL_API_KEY", "sk-test-GUIOWL-GEHEIM 1234567890")
    with pytest.raises(ValidationError) as info:
        GuiOwlSettings(_env_file=None)
    assert "GEHEIM" not in str(info.value)


# --- build_openai ----------------------------------------------------------------------------


def test_factory_returns_openai_client_with_fixed_options() -> None:
    client = build_openai(_settings(), GuiOwlConfig())
    assert isinstance(client, openai.OpenAI)
    assert client.max_retries == 2
    assert client.timeout == 60.0
    assert client.api_key == KEY
    assert str(client.base_url).rstrip("/") == LOCAL_URL


@pytest.mark.parametrize("seconds", [0.5, 12.5, 90.0])
def test_timeout_comes_from_config(seconds: float) -> None:
    client = build_openai(_settings(), GuiOwlConfig(timeout_seconds=seconds))
    assert client.timeout == seconds


def test_environment_cannot_redirect_key_or_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_BASE_URL", "https://evil.example/v1")
    monkeypatch.setenv("OPENAI_API_KEY", ENV_KEY)
    client = build_openai(_settings(), GuiOwlConfig())
    assert client.api_key == KEY
    assert "evil" not in str(client.base_url)


def test_options_hold_with_test_http_client(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_BASE_URL", "https://evil.example/v1")
    client, _ = _sdk(_no_request, config=GuiOwlConfig(timeout_seconds=7.0))
    assert client.api_key == KEY
    assert str(client.base_url).rstrip("/") == LOCAL_URL
    assert client.max_retries == 2
    assert client.timeout == 7.0


# --- OpenAIChatClient ------------------------------------------------------------------------


def test_wrapper_satisfies_chat_client_protocol() -> None:
    sdk, _ = _sdk(_no_request)
    chat: ChatClient = OpenAIChatClient(sdk)
    assert callable(chat.create)


def test_create_sends_one_post_to_chat_completions_with_bearer_key() -> None:
    sdk, recorder = _sdk(_ok)
    result = OpenAIChatClient(sdk).create(_params())
    assert isinstance(result, ChatCompletion)
    assert len(recorder.requests) == 1
    request = recorder.requests[0]
    assert request.method == "POST"
    assert str(request.url) == f"{LOCAL_URL}/chat/completions"
    assert request.headers["authorization"] == f"Bearer {KEY}"
    assert as_dict(json.loads(request.content)) == _params()


def test_create_does_not_modify_params() -> None:
    sdk, _ = _sdk(_ok)
    params = _params()
    before = copy.deepcopy(params)
    OpenAIChatClient(sdk).create(params)
    assert params == before


@pytest.mark.parametrize("value", [True, False, None], ids=["true", "false", "none"])
def test_stream_in_params_is_rejected_without_request(value: object) -> None:
    sdk, recorder = _sdk(_ok)
    params = {**_params(), "stream": value}
    with pytest.raises(ValueError, match="stream"):
        OpenAIChatClient(sdk).create(params)
    assert recorder.requests == []


# --- Contract: Decider über HTTP -------------------------------------------------------------


def test_decider_over_http_sends_spec_request_and_maps_reply() -> None:
    decider, recorder = _decider(_ok)
    decision = decider.decide(context())
    assert decision.action == Click(point=Point(x=640, y=400))
    assert decision.rationale == "Click on OK."
    body = as_dict(json.loads(recorder.requests[0].content))
    assert body["model"] == "gui-owl-1.5-8b"
    assert body["temperature"] == 0
    assert body["max_tokens"] == 512
    messages = [as_dict(m) for m in as_list(body["messages"])]
    assert messages[0]["role"] == "system"
    urls = [
        as_dict(as_dict(part)["image_url"])["url"]
        for m in messages
        if m["role"] == "user" and isinstance(m["content"], list)
        for part in as_list(m["content"])
        if as_dict(part)["type"] == "image_url"
    ]
    assert len(urls) == 1
    url = urls[0]
    assert isinstance(url, str)
    assert url.startswith("data:image/png;base64,")
    base64.b64decode(url.split(",", 1)[1], validate=True)


def test_decider_maps_python_literal_reply_over_http_to_decision_error() -> None:
    bad = completion_json(answer("x", "wait"))
    choices = as_list(bad["choices"])
    as_dict(as_dict(choices[0])["message"])["content"] = (
        'Action: X.\n<tool_call>\n{"name": "computer_use", "arguments": '
        '{"action": "wait", "time": None}}\n</tool_call>'
    )
    decider, recorder = _decider(lambda _r: httpx2.Response(200, json=bad))
    with pytest.raises(DecisionError):
        decider.decide(context())
    assert len(recorder.requests) == 3  # 1 + 2 Nachfragen


@pytest.mark.parametrize("code", [408, 409, 429, 500, 502, 503, 504])
def test_transient_status_is_retried_twice_then_decision_error(code: int) -> None:
    decider, recorder = _decider(_status(code))
    with pytest.raises(DecisionError) as info:
        decider.decide(context())
    assert len(recorder.requests) == 3
    assert KEY not in str(info.value)
    assert KEY not in repr(info.value)


@pytest.mark.parametrize("code", [400, 401, 403, 404])
def test_permanent_status_is_fatal_after_one_request(code: int) -> None:
    decider, recorder = _decider(_status(code))
    with pytest.raises(GuiOwlFatalError) as info:
        decider.decide(context())
    assert len(recorder.requests) == 1
    assert KEY not in str(info.value)
    assert KEY not in repr(info.value)


def test_connection_error_is_retried_then_decision_error() -> None:
    decider, recorder = _decider(_connect_error)
    with pytest.raises(DecisionError) as info:
        decider.decide(context())
    assert len(recorder.requests) == 3
    assert KEY not in str(info.value)


def test_transient_error_then_success_gives_decision() -> None:
    answers = iter([_status(503), _status(429), _ok])

    def respond(request: httpx2.Request) -> httpx2.Response:
        return next(answers)(request)

    decider, recorder = _decider(respond)
    assert decider.decide(context()).action == Click(point=Point(x=640, y=400))
    assert len(recorder.requests) == 3
