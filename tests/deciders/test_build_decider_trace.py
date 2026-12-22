"""Lauf-Aufzeichnung im CLI-Lauf (docs/SPEC-TRAININGSDATEN.md, Abschnitt 6).

Festgelegt im Auftrag „Lauf-Aufzeichnung“:
- `click_agent run` bekommt die optionale Option `--trace DIR` (Path).
- `cli.decider_for_task(..., trace: Path | None = None)`: Mit Pfad wird der fertige Decider (auch
  ein `PlanDecider`) in `TraceDecider(decider, trace)` gehüllt; `TraceDecider.inner` ist der
  bisherige Decider. Ohne Pfad bleibt alles wie bisher.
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
from claude_fakes import context, make_task, observation
from gui_owl_fakes import screen_1280
from png_tools import solid_png
from pydantic import SecretStr

from click_agent import cli
from click_agent.core.protocols import DecisionContext
from click_agent.deciders import claude_client, gui_owl_client
from click_agent.deciders.claude import ClaudeConfig, ClaudeDecider
from click_agent.deciders.claude_client import ClaudeSettings
from click_agent.deciders.gui_owl import GuiOwlConfig, GuiOwlDecider
from click_agent.deciders.gui_owl_client import GuiOwlSettings
from click_agent.deciders.plan import PlanDecider
from click_agent.domain.actions import TypeText
from click_agent.model_choice import ModelChoice
from click_agent.taskfile import load_task_file
from click_agent.trace import TraceDecider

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


class Wire:
    """Nimmt alle Requests auf; die Tests hier dürfen kein Modell aufrufen."""

    def __init__(self) -> None:
        self.requests: list[httpx2.Request] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        return httpx2.Response(500, json={"error": "kein Modellaufruf erwartet"})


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


def _ctx() -> DecisionContext:
    screen = screen_1280()
    return context(
        (), task=make_task(screen), obs=observation(screen, image=solid_png(screen.width, 800))
    )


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


# --- Option --trace ------------------------------------------------------------------------------


def test_run_accepts_trace_option() -> None:
    args = cli._parse(["run", "aufgabe.json", "--out", "out", "--trace", "out/trace"])
    assert args.trace == Path("out/trace")


def test_run_without_trace_option_has_none() -> None:
    args = cli._parse(["run", "aufgabe.json", "--out", "out"])
    assert args.trace is None


def test_trace_option_needs_a_value() -> None:
    with pytest.raises(SystemExit):
        cli._parse(["run", "aufgabe.json", "--out", "out", "--trace"])


# --- decider_for_task(trace=...) -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("model", "expected"),
    [
        ("gui-owl", GuiOwlDecider),
        ("claude-haiku-5-5", ClaudeDecider),
        ("claude-sonnet-5-5", ClaudeDecider),
    ],
)
def test_trace_wraps_plain_decider(
    wire: Wire, tmp_path: Path, model: ModelChoice, expected: type
) -> None:
    path = _write_task(tmp_path / "sandbox", with_plan=False)
    trace_dir = tmp_path / "out" / "trace"

    decider = cli.decider_for_task(
        model, load_task_file(path), path, _claude(), _gui_owl(), trace=trace_dir
    )

    assert isinstance(decider, TraceDecider)
    assert isinstance(decider.inner, expected)
    assert trace_dir.is_dir()
    assert wire.requests == []


@pytest.mark.parametrize("model", ALL_MODELS)
def test_trace_wraps_plan_decider(wire: Wire, tmp_path: Path, model: ModelChoice) -> None:
    path = _write_task(tmp_path / "sandbox", with_plan=True)
    trace_dir = tmp_path / "trace"

    decider = cli.decider_for_task(
        model, load_task_file(path), path, _claude(), _gui_owl(), trace=trace_dir
    )

    assert isinstance(decider, TraceDecider)
    assert isinstance(decider.inner, PlanDecider)


def test_traced_plan_step_is_recorded(wire: Wire, tmp_path: Path) -> None:
    path = _write_task(tmp_path / "sandbox", with_plan=True)
    trace_dir = tmp_path / "trace"
    decider = cli.decider_for_task(
        "gui-owl", load_task_file(path), path, None, _gui_owl(), trace=trace_dir
    )

    result = decider.decide(_ctx())

    assert result.action == TypeText(text="12,34")
    assert sorted(p.name for p in trace_dir.iterdir()) == ["001.png", "trace.jsonl"]
    line = json.loads((trace_dir / "trace.jsonl").read_text(encoding="utf-8"))
    assert line["action"] == TypeText(text="12,34").model_dump(mode="json")
    assert wire.requests == []


@pytest.mark.parametrize("with_plan", [False, True])
def test_without_trace_no_trace_decider(wire: Wire, tmp_path: Path, with_plan: bool) -> None:
    path = _write_task(tmp_path / "sandbox", with_plan=with_plan)

    decider = cli.decider_for_task("gui-owl", load_task_file(path), path, None, _gui_owl())
    explicit = cli.decider_for_task(
        "gui-owl", load_task_file(path), path, None, _gui_owl(), trace=None
    )

    expected = PlanDecider if with_plan else GuiOwlDecider
    assert isinstance(decider, expected)
    assert isinstance(explicit, expected)
    assert not (tmp_path / "trace").exists()


def test_repo_task_with_trace_is_wrapped(wire: Wire, tmp_path: Path) -> None:
    path = TASKS / "gnucash-porto-plan.json"
    decider = cli.decider_for_task(
        "gui-owl", load_task_file(path), path, None, _gui_owl(), trace=tmp_path / "t"
    )
    assert isinstance(decider, TraceDecider)
    assert isinstance(decider.inner, PlanDecider)
