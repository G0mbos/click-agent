"""Decider-Auswahl `cli.build_decider` (docs/SPEC-GUI-OWL-ADAPTER.md, Abschnitt 9).

`build_decider` baut die echten Clients (`build_openai`, `build_anthropic`); hier bekommen sie
einen `httpx2.MockTransport`, damit ohne Netz geprüft wird, was beim gewählten Modell ankommt:
Ziel-URL, Key im Header, `model` und Werkzeugsatz im Request.
Fehlen die Einstellungen des gewählten Modells, wirft `build_decider` `ValueError` mit dem Namen
der Variable, nie mit einem Wert.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from pathlib import Path

import anthropic
import httpx2
import openai
import pytest
from claude_fakes import (
    as_dict,
    as_list,
    context,
    make_task,
    message,
    message_json,
    observation,
    tool_use,
)
from gui_owl_fakes import answer, completion_json, screen_1280
from png_tools import solid_png
from pydantic import SecretStr

from click_agent import cli
from click_agent.core.protocols import DecisionContext
from click_agent.deciders import claude_client, gui_owl_client
from click_agent.deciders.claude import ClaudeConfig, ClaudeDecider
from click_agent.deciders.claude_client import ClaudeSettings
from click_agent.deciders.gui_owl import GuiOwlConfig, GuiOwlDecider
from click_agent.deciders.gui_owl_client import GuiOwlSettings
from click_agent.domain.actions import Click, Finish, Point
from click_agent.model_choice import ModelChoice

GUI_OWL_KEY = "sk-test-GUIOWL-GEHEIM-1234567890"  # gitleaks:allow (Test-Dummy)
ANTHROPIC_KEY = "sk-test-ANTHROPIC-GEHEIM-0987654321"  # gitleaks:allow (Test-Dummy)
GUI_OWL_URL = "http://127.0.0.1:8123/v1"
ENV_NAMES = (
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_BASE_URL",
    "ANTHROPIC_AUTH_TOKEN",
    "GUI_OWL_API_KEY",
    "GUI_OWL_BASE_URL",
    "OPENAI_API_KEY",
    "OPENAI_BASE_URL",
)

type Handler = Callable[[httpx2.Request], httpx2.Response]


class Wire:
    """Nimmt alle Requests beider SDKs auf und beantwortet sie je nach Ziel."""

    def __init__(self) -> None:
        self.requests: list[httpx2.Request] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        if request.url.path.endswith("/chat/completions"):
            body = completion_json(answer("Click.", "left_click", coordinate=[500, 500]))
            return httpx2.Response(200, json=body)
        finish = tool_use("finish", {"status": "success", "reason": "fertig"}, block_id="toolu_F")
        return httpx2.Response(200, json=message_json(message([finish])))

    def body(self, index: int = 0) -> dict[str, object]:
        return as_dict(json.loads(self.requests[index].content))


@pytest.fixture(autouse=True)
def _isolated(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for name in ENV_NAMES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(time, "sleep", lambda _seconds: None)


@pytest.fixture
def wire(monkeypatch: pytest.MonkeyPatch) -> Wire:
    """Hängt den Mock-Transport in die echten Client-Fabriken, die `cli` benutzt."""
    recorder = Wire()

    def fake_openai(settings: GuiOwlSettings, config: GuiOwlConfig) -> openai.OpenAI:
        http_client = openai.DefaultHttpx2Client(transport=httpx2.MockTransport(recorder))
        return gui_owl_client.build_openai(settings, config, http_client=http_client)

    def fake_anthropic(settings: ClaudeSettings, config: ClaudeConfig) -> anthropic.Anthropic:
        http_client = anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(recorder))
        return claude_client.build_anthropic(settings, config, http_client=http_client)

    monkeypatch.setattr(cli, "build_openai", fake_openai)
    monkeypatch.setattr(cli, "build_anthropic", fake_anthropic)
    return recorder


def _claude() -> ClaudeSettings:
    return ClaudeSettings(anthropic_api_key=SecretStr(ANTHROPIC_KEY), _env_file=None)


def _gui_owl() -> GuiOwlSettings:
    return GuiOwlSettings(
        gui_owl_api_key=SecretStr(GUI_OWL_KEY), gui_owl_base_url=GUI_OWL_URL, _env_file=None
    )


def _ctx() -> DecisionContext:
    """Echtes PNG in Bildschirmgröße 1280x800 (der echte `PillowImageScaler` muss es lesen)."""
    screen = screen_1280()
    image = solid_png(screen.width, screen.height)
    return context(task=make_task(screen), obs=observation(screen, image=image))


def _tool_types(body: dict[str, object]) -> list[object]:
    return [as_dict(tool).get("type") for tool in as_list(body["tools"])]


# --- GUI-Owl ---------------------------------------------------------------------------------


def test_gui_owl_builds_a_gui_owl_decider(wire: Wire) -> None:
    decider = cli.build_decider("gui-owl", "computer", _claude(), _gui_owl())
    assert isinstance(decider, GuiOwlDecider)


def test_gui_owl_decider_talks_to_the_configured_server_with_its_key(wire: Wire) -> None:
    decider = cli.build_decider("gui-owl", "computer", None, _gui_owl())
    ctx = _ctx()

    decision = decider.decide(ctx)

    assert decision.action == Click(point=Point(x=640, y=400))
    assert len(wire.requests) == 1
    request = wire.requests[0]
    assert str(request.url) == f"{GUI_OWL_URL}/chat/completions"
    assert request.headers["authorization"] == f"Bearer {GUI_OWL_KEY}"
    assert ANTHROPIC_KEY not in str(request.headers)
    assert wire.body()["model"] == GuiOwlConfig().model


def test_gui_owl_does_not_need_claude_settings(wire: Wire) -> None:
    assert isinstance(cli.build_decider("gui-owl", "computer", None, _gui_owl()), GuiOwlDecider)


def test_gui_owl_without_settings_is_rejected_with_variable_name(wire: Wire) -> None:
    with pytest.raises(ValueError, match="GUI_OWL_API_KEY") as info:
        cli.build_decider("gui-owl", "computer", _claude(), None)
    assert ANTHROPIC_KEY not in str(info.value)
    assert wire.requests == []


# --- Claude ----------------------------------------------------------------------------------

CLAUDE_MODELS: list[ModelChoice] = ["claude-haiku-5-5", "claude-sonnet-5-5"]


@pytest.mark.parametrize("model", CLAUDE_MODELS)
def test_claude_model_builds_a_claude_decider(wire: Wire, model: ModelChoice) -> None:
    decider = cli.build_decider(model, "computer", _claude(), _gui_owl())
    assert isinstance(decider, ClaudeDecider)


@pytest.mark.parametrize("model", CLAUDE_MODELS)
def test_claude_decider_sends_the_chosen_model_with_the_anthropic_key(
    wire: Wire, model: ModelChoice
) -> None:
    decider = cli.build_decider(model, "computer", _claude(), None)
    ctx = _ctx()

    decision = decider.decide(ctx)

    assert isinstance(decision.action, Finish)
    assert len(wire.requests) == 1
    request = wire.requests[0]
    assert request.url.host == "api.anthropic.com"
    assert request.headers["x-api-key"] == ANTHROPIC_KEY
    assert GUI_OWL_KEY not in str(request.headers)
    assert wire.body()["model"] == model


@pytest.mark.parametrize(
    ("toolset", "expected"),
    [("computer", "computer_toolset_20260801"), ("browser", "browser_toolset_20260801")],
)
def test_claude_decider_uses_the_chosen_toolset(
    wire: Wire, toolset: cli.Toolset, expected: str
) -> None:
    decider = cli.build_decider("claude-haiku-5-5", toolset, _claude(), None)
    ctx = _ctx()

    decider.decide(ctx)

    assert expected in _tool_types(wire.body())


@pytest.mark.parametrize("model", CLAUDE_MODELS)
def test_claude_without_settings_is_rejected_with_variable_name(
    wire: Wire, model: ModelChoice
) -> None:
    with pytest.raises(ValueError, match="ANTHROPIC_API_KEY") as info:
        cli.build_decider(model, "computer", None, _gui_owl())
    assert GUI_OWL_KEY not in str(info.value)
    assert wire.requests == []


@pytest.mark.parametrize("model", ["claude-haiku-5-5", "claude-sonnet-5-5", "gui-owl"])
def test_each_call_builds_a_fresh_decider(wire: Wire, model: ModelChoice) -> None:
    """Ein Decider pro Lauf: Verlauf und Mausposition dürfen nicht zwischen Läufen wandern."""
    first = cli.build_decider(model, "computer", _claude(), _gui_owl())
    second = cli.build_decider(model, "computer", _claude(), _gui_owl())
    assert first is not second


def test_building_a_decider_sends_no_request(wire: Wire) -> None:
    for model in ("claude-haiku-5-5", "claude-sonnet-5-5", "gui-owl"):
        cli.build_decider(model, "computer", _claude(), _gui_owl())
    assert wire.requests == []
