"""Einbau der Angleichung in `cli.decider_for_task` (docs/SPEC-PLANER.md, Abschnitt 16).

Mit `ohne_plan=True` und Werten zum Angleichen wird der getippte Text angeglichen, bei allen
Modellen und innerhalb des `TraceDecider`; sonst bleibt alles wie bisher. Ohne Netz: GUI-Owl und
Claude antworten über einen `httpx2.MockTransport` immer mit demselben Tippen.
"""

from __future__ import annotations

import json
from pathlib import Path

import anthropic
import httpx2
import openai
import pytest
from claude_fakes import context, make_task, message, message_json, observation, tool_use
from gui_owl_fakes import answer, completion_json, screen_1280
from png_tools import solid_png
from pydantic import SecretStr

from click_agent import cli
from click_agent.core.protocols import Decider, Decision
from click_agent.deciders import claude_client, gui_owl_client
from click_agent.deciders.claude import ClaudeConfig
from click_agent.deciders.claude_client import ClaudeSettings
from click_agent.deciders.gui_owl import GuiOwlConfig, GuiOwlDecider
from click_agent.deciders.gui_owl_client import GuiOwlSettings
from click_agent.deciders.plan import PlanDecider
from click_agent.domain.actions import TypeText
from click_agent.model_choice import ModelChoice
from click_agent.taskfile import load_task_file
from click_agent.trace import TraceDecider

EXPECTED = "Betriebsausg. u. Porto"
TYPED = "Betriebsausgaben und Porto"
HINT = "(Text an Vorgabe angeglichen)"
ALL_MODELS: list[ModelChoice] = ["gui-owl", "claude-haiku-5-5", "claude-sonnet-5-5"]


@pytest.fixture(autouse=True)
def _no_network(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    def respond(request: httpx2.Request) -> httpx2.Response:
        if request.url.path.endswith("/chat/completions"):
            return httpx2.Response(200, json=completion_json(answer("Type.", "type", text=TYPED)))
        block = tool_use("type", {"text": TYPED}, block_id="toolu_T")
        return httpx2.Response(200, json=message_json(message([block])))

    def fake_openai(settings: GuiOwlSettings, config: GuiOwlConfig) -> openai.OpenAI:
        client = openai.DefaultHttpx2Client(transport=httpx2.MockTransport(respond))
        return gui_owl_client.build_openai(settings, config, http_client=client)

    def fake_anthropic(settings: ClaudeSettings, config: ClaudeConfig) -> anthropic.Anthropic:
        client = anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(respond))
        return claude_client.build_anthropic(settings, config, http_client=client)

    for name in ("ANTHROPIC_BASE_URL", "ANTHROPIC_AUTH_TOKEN", "GUI_OWL_MODEL", "OPENAI_BASE_URL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli, "build_openai", fake_openai)
    monkeypatch.setattr(cli, "build_anthropic", fake_anthropic)


def build(
    root: Path,
    model: ModelChoice = "gui-owl",
    *,
    angleichen: bool = True,
    ohne_plan: bool = True,
    trace: Path | None = None,
) -> Decider:
    """Aufgabe mit Plan unter `root` anlegen und ihren Decider bauen."""
    (root / "tasks").mkdir(parents=True)
    (root / "plans").mkdir()
    placeholder: dict[str, object] = {"beschreibung": "Buchungstext"}
    if angleichen:
        placeholder["angleichen"] = True
    plan = {
        "description": "Probe",
        "placeholders": {"text": placeholder},
        "steps": [{"kind": "type_text", "text": "{text}"}],
    }
    # JSON ist gültiges YAML.
    (root / "plans" / "probe.yaml").write_text(json.dumps({"plans": {"p": plan}}), encoding="utf-8")
    data = {
        "task": {
            "id": "probe",
            "goal": "Buche etwas.",
            "screen": {"width": 1280, "height": 800},
            "allowed_kinds": ["click", "type_text", "key", "wait"],
        },
        "goal": {"kind": "file", "path": "/out/x.txt", "contains": ["x"]},
        "launch": ["/bin/true"],
        "plan": {"file": "probe.yaml", "name": "p", "values": {"text": EXPECTED}},
    }
    path = root / "tasks" / "probe.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    claude = ClaudeSettings(anthropic_api_key=SecretStr("sk-test-dummy"), _env_file=None)
    gui_owl = GuiOwlSettings(
        gui_owl_api_key=SecretStr("sk-test-dummy"),
        gui_owl_base_url="http://127.0.0.1:8123/v1",
        _env_file=None,
    )
    return cli.decider_for_task(
        model, load_task_file(path), path, claude, gui_owl, trace=trace, ohne_plan=ohne_plan
    )


def decide(decider: Decider) -> Decision:
    screen = screen_1280()
    image = solid_png(screen.width, screen.height)
    return decider.decide(context(task=make_task(screen), obs=observation(screen, image=image)))


@pytest.mark.parametrize("model", ALL_MODELS)
def test_ohne_plan_aligns_the_typed_text_for_every_model(
    tmp_path: Path, model: ModelChoice
) -> None:
    decision = decide(build(tmp_path / "sandbox", model))
    assert decision.action == TypeText(text=EXPECTED)
    assert decision.rationale.endswith(HINT)


def test_trace_contains_the_aligned_text(tmp_path: Path) -> None:
    trace = tmp_path / "trace"
    decider = build(tmp_path / "sandbox", trace=trace)
    assert isinstance(decider, TraceDecider)
    decide(decider)
    (line,) = (trace / "trace.jsonl").read_text(encoding="utf-8").splitlines()
    entry = json.loads(line)
    assert entry["action"]["text"] == EXPECTED
    assert entry["rationale"].endswith(HINT)


def test_ohne_plan_without_marked_placeholder_types_what_the_model_said(tmp_path: Path) -> None:
    decider = build(tmp_path / "sandbox", angleichen=False)
    assert isinstance(decider, GuiOwlDecider)
    decision = decide(decider)
    assert decision.action == TypeText(text=TYPED)
    assert HINT not in decision.rationale


def test_with_plan_the_plan_decider_stays_outermost(tmp_path: Path) -> None:
    decider = build(tmp_path / "sandbox", ohne_plan=False)
    assert isinstance(decider, PlanDecider)
    decision = decide(decider)
    assert decision.action == TypeText(text=EXPECTED)
    assert HINT not in decision.rationale
