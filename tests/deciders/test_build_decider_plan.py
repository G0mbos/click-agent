"""Verdrahtung des Plans in `cli.build_decider` und den CLI-Lauf (docs/SPEC-PLANER.md 1.1, 9).

Festgelegt im Auftrag zu Baustein 17:
- `build_decider(..., plan=None)`: Mit Plan umhüllt ein `PlanDecider` den gebauten Decider
  (Claude oder GUI-Owl); ohne Plan bleibt alles wie bisher. Keine neuen Modellnamen.
- CLI-Lauf: `cli.decider_for_task(model, taskfile, task_path, claude, gui_owl)` baut den Decider
  mit dem Plan der Aufgabendatei (`plan_for`). Die Messreihe (`eval`) startet je Lauf den
  Container mit `click_agent run <aufgabe>.json`, nutzt also denselben Weg.
Ohne Netz: Die echten Client-Fabriken bekommen einen `httpx2.MockTransport`.
"""

from __future__ import annotations

import json
import time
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
from click_agent.core.protocols import DecisionContext, DecisionError, StepOutcome, StepRecord
from click_agent.deciders import claude_client, gui_owl_client
from click_agent.deciders.claude import ClaudeConfig, ClaudeDecider
from click_agent.deciders.claude_client import ClaudeSettings
from click_agent.deciders.gui_owl import GuiOwlConfig, GuiOwlDecider
from click_agent.deciders.gui_owl_client import GuiOwlSettings
from click_agent.deciders.plan import PlanDecider
from click_agent.domain.actions import Click, Point, TypeText
from click_agent.model_choice import ModelChoice
from click_agent.planfile import GroundStep, ResolvedPlan
from click_agent.taskfile import load_task_file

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
REPO = Path(__file__).resolve().parents[2]
TASKS = REPO / "sandbox" / "tasks"
ALL_MODELS: list[ModelChoice] = ["gui-owl", "claude-haiku-5-5", "claude-sonnet-5-5"]
ORIGINAL_GOAL_MARK = "bericht.txt"  # steht im Ziel von `claude_fakes.make_task`


class Wire:
    """Nimmt alle Requests beider SDKs auf: GUI-Owl antwortet mit Klick, Claude mit `finish`."""

    def __init__(self) -> None:
        self.requests: list[httpx2.Request] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        if request.url.path.endswith("/chat/completions"):
            body = completion_json(answer("Click.", "left_click", coordinate=[500, 500]))
            return httpx2.Response(200, json=body)
        finish = tool_use("finish", {"status": "success", "reason": "fertig"}, block_id="toolu_F")
        return httpx2.Response(200, json=message_json(message([finish])))

    def text(self, index: int = 0) -> str:
        return json.dumps(json.loads(self.requests[index].content), ensure_ascii=False)


@pytest.fixture(autouse=True)
def _isolated(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for name in ENV_NAMES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(time, "sleep", lambda _seconds: None)


@pytest.fixture
def wire(monkeypatch: pytest.MonkeyPatch) -> Wire:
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


def _plan() -> ResolvedPlan:
    return ResolvedPlan(
        name="probe",
        steps=(TypeText(text="8,50"), GroundStep(target="das Feld Betrag", count=2)),
    )


def _ctx(done: int = 0) -> DecisionContext:
    """Echtes PNG in 1280x800 (der echte `PillowImageScaler` muss es lesen)."""
    screen = screen_1280()
    history = tuple(
        StepRecord(step=n + 1, action=None, outcome=StepOutcome.EXECUTED, detail="")
        for n in range(done)
    )
    return context(
        history,
        task=make_task(screen),
        obs=observation(screen, image=solid_png(screen.width, screen.height)),
    )


# --- build_decider ------------------------------------------------------------------------------


@pytest.mark.parametrize("model", ALL_MODELS)
def test_build_decider_with_plan_wraps_in_plan_decider(wire: Wire, model: ModelChoice) -> None:
    decider = cli.build_decider(model, "computer", _claude(), _gui_owl(), plan=_plan())
    assert isinstance(decider, PlanDecider)


def test_build_decider_without_plan_is_unchanged(wire: Wire) -> None:
    assert isinstance(cli.build_decider("gui-owl", "computer", None, _gui_owl()), GuiOwlDecider)
    assert isinstance(
        cli.build_decider("claude-haiku-5-5", "computer", _claude(), None, plan=None),
        ClaudeDecider,
    )


@pytest.mark.parametrize("model", ALL_MODELS)
def test_direct_step_through_build_decider_needs_no_request(wire: Wire, model: ModelChoice) -> None:
    decider = cli.build_decider(model, "computer", _claude(), _gui_owl(), plan=_plan())

    decision = decider.decide(_ctx(0))

    assert decision.action == TypeText(text="8,50")
    assert wire.requests == []


def test_gui_owl_click_step_sends_only_step_text_and_gets_double_click(wire: Wire) -> None:
    decider = cli.build_decider("gui-owl", "computer", None, _gui_owl(), plan=_plan())

    decision = decider.decide(_ctx(1))

    assert decision.action == Click(point=Point(x=640, y=400), count=2, button="left")
    assert len(wire.requests) == 1
    assert str(wire.requests[0].url) == f"{GUI_OWL_URL}/chat/completions"
    sent = wire.text()
    assert "Double-click on das Feld Betrag." in sent
    assert ORIGINAL_GOAL_MARK not in sent


def test_claude_click_step_sends_only_step_text(wire: Wire) -> None:
    """Claude antwortet hier mit `finish`: Das wird beim Klick-Schritt zum Entscheidungsfehler."""
    decider = cli.build_decider("claude-haiku-5-5", "computer", _claude(), None, plan=_plan())

    with pytest.raises(DecisionError) as caught:
        decider.decide(_ctx(1))

    assert caught.value.usage is not None
    assert len(wire.requests) == 1
    assert wire.requests[0].url.host == "api.anthropic.com"
    sent = wire.text()
    assert "Double-click on das Feld Betrag." in sent
    assert ORIGINAL_GOAL_MARK not in sent


def test_build_decider_with_plan_still_needs_settings(wire: Wire) -> None:
    with pytest.raises(ValueError, match="GUI_OWL_API_KEY"):
        cli.build_decider("gui-owl", "computer", _claude(), None, plan=_plan())


# --- CLI-Lauf: decider_for_task ------------------------------------------------------------------

PLAN_YAML = """\
plans:
  probe:
    description: Probe
    placeholders: {betrag: Geldbetrag}
    steps:
      - kind: type_text
        text: "{betrag}"
      - kind: click
        target: "OK"
"""


def _write_task(root: Path, *, with_plan: bool) -> Path:
    (root / "tasks").mkdir(parents=True)
    (root / "plans").mkdir()
    (root / "plans" / "probe.yaml").write_text(PLAN_YAML, encoding="utf-8")
    data: dict[str, object] = {
        "task": {
            "id": "probe",
            "goal": "Tippe den Betrag.",
            "screen": {"width": 1280, "height": 800},
            "allowed_kinds": ["click", "type_text", "key", "wait"],
        },
        "goal": {"kind": "file", "path": "/out/x.txt", "contains": ["x"]},
        "launch": ["/bin/true"],
    }
    if with_plan:
        data["plan"] = {"file": "probe.yaml", "name": "probe", "values": {"betrag": "12,34"}}
    path = root / "tasks" / "probe.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


@pytest.mark.parametrize("model", ALL_MODELS)
def test_cli_task_with_plan_gets_plan_decider(
    wire: Wire, tmp_path: Path, model: ModelChoice
) -> None:
    path = _write_task(tmp_path / "sandbox", with_plan=True)

    decider = cli.decider_for_task(model, load_task_file(path), path, _claude(), _gui_owl())

    assert isinstance(decider, PlanDecider)
    assert decider.decide(_ctx(0)).action == TypeText(text="12,34")
    assert wire.requests == []


@pytest.mark.parametrize(
    ("model", "expected"),
    [
        ("gui-owl", GuiOwlDecider),
        ("claude-haiku-5-5", ClaudeDecider),
        ("claude-sonnet-5-5", ClaudeDecider),
    ],
)
def test_cli_task_without_plan_gets_plain_decider(
    wire: Wire, tmp_path: Path, model: ModelChoice, expected: type
) -> None:
    path = _write_task(tmp_path / "sandbox", with_plan=False)

    decider = cli.decider_for_task(model, load_task_file(path), path, _claude(), _gui_owl())

    assert not isinstance(decider, PlanDecider)
    assert isinstance(decider, expected)


def test_cli_repo_task_with_plan_gets_plan_decider(wire: Wire) -> None:
    path = TASKS / "gnucash-porto-plan.json"
    decider = cli.decider_for_task("gui-owl", load_task_file(path), path, None, _gui_owl())
    assert isinstance(decider, PlanDecider)


def test_cli_repo_task_without_plan_gets_plain_decider(wire: Wire) -> None:
    path = TASKS / "gnucash-porto.json"
    decider = cli.decider_for_task("gui-owl", load_task_file(path), path, None, _gui_owl())
    assert isinstance(decider, GuiOwlDecider)
