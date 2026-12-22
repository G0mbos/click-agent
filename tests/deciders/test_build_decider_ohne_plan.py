"""Aufgabe ohne ihren Plan ausführen (Auftrag „Nachtrainiertes Modell messen“, Teile 3 bis 5).

Festgelegt:
- `run --ohne-plan` (store_true, ohne Wert). `decider_for_task(..., ohne_plan: bool = False)`
  (keyword-only): mit `True` wird der Plan der Aufgabe ignoriert; es entsteht der reine Executor
  (kein `PlanDecider`), bei `trace` weiterhin `TraceDecider` darum. Das Modell bekommt das Ziel
  der Aufgabe (`task.goal`), keinen Plan-Schritt. Ohne den Schalter unverändert.
- `--ohne-plan` zusammen mit `--waechter` → Fehlermeldung auf stderr, Exit 2, kein Lauf.
- `--ohne-plan` bei einer Aufgabe ohne Plan → erlaubt, Verhalten wie ohne Schalter.
Ohne Netz: `cli.build_openai`/`cli.build_anthropic` bekommen einen `httpx2.MockTransport`;
`cli._run_task` wird durch einen Spion ersetzt (kein Programmstart).

Annahme zur Schnittstelle (wie beim Wächter): `main` reicht den Schalter als
`_run_task(..., ohne_plan=True)` weiter. Bis der Parameter existiert, ruft der Test
`decider_for_task` über ein `Callable[..., Decider]` auf, damit mypy ohne Produktionsgerüst
sauber bleibt.
"""

from __future__ import annotations

import json
import socket
import subprocess
import time
from collections.abc import Callable
from pathlib import Path

import anthropic
import httpx2
import openai
import pytest
from claude_fakes import context, make_task, message, message_json, observation, tool_use
from gui_owl_fakes import all_text, answer, completion_json, screen_1280
from png_tools import solid_png
from pydantic import SecretStr

from click_agent import cli
from click_agent.core.protocols import Decider
from click_agent.deciders import claude_client, gui_owl_client
from click_agent.deciders.claude import ClaudeConfig, ClaudeDecider
from click_agent.deciders.claude_client import ClaudeSettings
from click_agent.deciders.gui_owl import GuiOwlConfig, GuiOwlDecider
from click_agent.deciders.gui_owl_client import GuiOwlSettings
from click_agent.deciders.plan import PlanDecider
from click_agent.model_choice import ModelChoice
from click_agent.taskfile import load_task_file
from click_agent.trace import TraceDecider

GUI_OWL_KEY = "sk-test-GUIOWL-GEHEIM-1234567890"  # gitleaks:allow (Test-Dummy)
ANTHROPIC_KEY = "sk-test-ANTHROPIC-GEHEIM-0987654321"  # gitleaks:allow (Test-Dummy)
GUI_OWL_URL = "http://127.0.0.1:8123/v1"
TASK_GOAL = "Buche 12,50 Euro Porto vom Konto Bank."
PLAN_TARGET = "ziel-aus-dem-plan"
ENV_NAMES = (
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_BASE_URL",
    "ANTHROPIC_AUTH_TOKEN",
    "GUI_OWL_API_KEY",
    "GUI_OWL_BASE_URL",
    "GUI_OWL_MODEL",
    "OPENAI_API_KEY",
    "OPENAI_BASE_URL",
)
ALL_MODELS: list[ModelChoice] = ["gui-owl", "claude-haiku-5-5", "claude-sonnet-5-5"]

# Noch ohne `ohne_plan` in der Signatur: über Callable[..., Decider] aufrufen (siehe oben).
decider_for_task: Callable[..., Decider] = cli.decider_for_task

PLAN_YAML = f"""\
plans:
  probe:
    description: Probe
    placeholders: {{}}
    steps:
      - kind: click
        target: "{PLAN_TARGET}"
        bereich: [600, 380, 680, 420]
"""


class Wire:
    """GUI-Owl und Claude antworten immer mit einem Klick; alle Anfragen werden aufgezeichnet."""

    def __init__(self) -> None:
        self.requests: list[httpx2.Request] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        if request.url.path.endswith("/chat/completions"):
            body = completion_json(answer("Click.", "left_click", coordinate=[500, 500]))
            return httpx2.Response(200, json=body)
        click = tool_use("left_click", {"coordinate": [5, 5]}, block_id="toolu_C")
        return httpx2.Response(200, json=message_json(message([click])))

    def owl_bodies(self) -> list[dict[str, object]]:
        result: list[dict[str, object]] = []
        for request in self.requests:
            if request.url.path.endswith("/chat/completions"):
                loaded: dict[str, object] = json.loads(request.content)
                result.append(loaded)
        return result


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


def _write_task(root: Path, *, with_plan: bool) -> Path:
    (root / "tasks").mkdir(parents=True)
    (root / "plans").mkdir()
    (root / "plans" / "probe.yaml").write_text(PLAN_YAML, encoding="utf-8")
    data: dict[str, object] = {
        "task": {
            "id": "probe",
            "goal": TASK_GOAL,
            "screen": {"width": 1280, "height": 800},
            "allowed_kinds": ["click", "type_text", "key", "wait"],
        },
        "goal": {"kind": "file", "path": "/out/x.txt", "contains": ["x"]},
        "launch": ["/bin/true"],
    }
    if with_plan:
        data["plan"] = {"file": "probe.yaml", "name": "probe", "values": {}}
    path = root / "tasks" / "probe.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def _for_task(path: Path, model: ModelChoice = "gui-owl", **kwargs: object) -> Decider:
    return decider_for_task(model, load_task_file(path), path, _claude(), _gui_owl(), **kwargs)


def _decide_with_task_goal(decider: Decider) -> None:
    """Der Runner gibt dem Decider die Aufgabe der Datei; hier mit demselben Ziel nachgestellt."""
    screen = screen_1280()
    image = solid_png(screen.width, screen.height)
    decider.decide(
        context(task=make_task(screen, goal=TASK_GOAL), obs=observation(screen, image=image))
    )


# --- decider_for_task(ohne_plan=...) ---


@pytest.mark.parametrize(
    ("model", "expected"),
    [
        ("gui-owl", GuiOwlDecider),
        ("claude-haiku-5-5", ClaudeDecider),
        ("claude-sonnet-5-5", ClaudeDecider),
    ],
)
def test_ohne_plan_ignores_plan_and_returns_plain_executor(
    wire: Wire, tmp_path: Path, model: ModelChoice, expected: type
) -> None:
    path = _write_task(tmp_path / "sandbox", with_plan=True)

    decider = _for_task(path, model, ohne_plan=True)

    assert not isinstance(decider, PlanDecider)
    assert isinstance(decider, expected)
    assert wire.requests == []


@pytest.mark.parametrize("model", ALL_MODELS)
def test_without_ohne_plan_task_with_plan_still_gets_plan_decider(
    wire: Wire, tmp_path: Path, model: ModelChoice
) -> None:
    path = _write_task(tmp_path / "sandbox", with_plan=True)

    assert isinstance(_for_task(path, model), PlanDecider)
    assert isinstance(_for_task(path, model, ohne_plan=False), PlanDecider)


def test_ohne_plan_sends_task_goal_and_no_plan_step(wire: Wire, tmp_path: Path) -> None:
    path = _write_task(tmp_path / "sandbox", with_plan=True)

    _decide_with_task_goal(_for_task(path, ohne_plan=True))

    bodies = wire.owl_bodies()
    assert len(bodies) == 1
    text = all_text(bodies[0])
    assert TASK_GOAL in text
    assert PLAN_TARGET not in text


def test_with_plan_the_model_gets_the_plan_step_instead(wire: Wire, tmp_path: Path) -> None:
    """Gegenprobe: Ohne den Schalter steht der Plan-Schritt in der Anfrage."""
    path = _write_task(tmp_path / "sandbox", with_plan=True)

    _decide_with_task_goal(_for_task(path))

    bodies = wire.owl_bodies()
    assert len(bodies) == 1
    assert PLAN_TARGET in all_text(bodies[0])


def test_ohne_plan_with_trace_wraps_plain_executor(wire: Wire, tmp_path: Path) -> None:
    path = _write_task(tmp_path / "sandbox", with_plan=True)

    decider = _for_task(path, trace=tmp_path / "trace", ohne_plan=True)

    assert isinstance(decider, TraceDecider)
    assert isinstance(decider.inner, GuiOwlDecider)


def test_ohne_plan_on_task_without_plan_is_same_as_without_flag(wire: Wire, tmp_path: Path) -> None:
    path = _write_task(tmp_path / "sandbox", with_plan=False)

    with_flag = _for_task(path, ohne_plan=True)
    without_flag = _for_task(path)

    assert type(with_flag) is type(without_flag) is GuiOwlDecider


def test_ohne_plan_still_needs_settings(wire: Wire, tmp_path: Path) -> None:
    path = _write_task(tmp_path / "sandbox", with_plan=True)

    with pytest.raises(ValueError, match="GUI_OWL_API_KEY"):
        decider_for_task("gui-owl", load_task_file(path), path, _claude(), None, ohne_plan=True)


# --- CLI: run --ohne-plan ---


def test_run_accepts_ohne_plan_flag() -> None:
    args = cli._parse(["run", "aufgabe.json", "--out", "out", "--ohne-plan"])
    assert args.ohne_plan is True


def test_run_without_ohne_plan_flag_is_false() -> None:
    args = cli._parse(["run", "aufgabe.json", "--out", "out"])
    assert args.ohne_plan is False


def test_ohne_plan_flag_takes_no_value() -> None:
    with pytest.raises(SystemExit):
        cli._parse(["run", "aufgabe.json", "--out", "out", "--ohne-plan=1"])


class RunTaskSpy:
    """Ersetzt `cli._run_task`: kein Programmstart; merkt sich die Aufrufe."""

    def __init__(self) -> None:
        self.calls: list[tuple[tuple[object, ...], dict[str, object]]] = []

    def __call__(self, *args: object, **kwargs: object) -> int:
        self.calls.append((args, kwargs))
        return 0


@pytest.fixture
def spy(monkeypatch: pytest.MonkeyPatch) -> RunTaskSpy:
    def forbidden(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("Programmstart oder Netzwerk im Test")

    monkeypatch.setattr(subprocess, "Popen", forbidden)
    monkeypatch.setattr(socket.socket, "connect", forbidden)
    recorder = RunTaskSpy()
    monkeypatch.setattr(cli, "_run_task", recorder)
    monkeypatch.setenv("GUI_OWL_API_KEY", GUI_OWL_KEY)
    return recorder


def _main(path: Path, tmp_path: Path, *extra: str) -> int:
    return cli.main(
        ["run", str(path), "--out", str(tmp_path / "out"), "--model", "gui-owl", *extra]
    )


def test_ohne_plan_on_task_with_plan_runs_with_ohne_plan(spy: RunTaskSpy, tmp_path: Path) -> None:
    path = _write_task(tmp_path / "sandbox", with_plan=True)

    code = _main(path, tmp_path, "--ohne-plan")

    assert code == 0
    assert len(spy.calls) == 1
    assert spy.calls[0][1].get("ohne_plan") is True


def test_run_without_ohne_plan_passes_false(spy: RunTaskSpy, tmp_path: Path) -> None:
    path = _write_task(tmp_path / "sandbox", with_plan=True)

    code = _main(path, tmp_path)

    assert code == 0
    assert len(spy.calls) == 1
    assert spy.calls[0][1].get("ohne_plan", False) is False


def test_ohne_plan_on_task_without_plan_runs_normally(spy: RunTaskSpy, tmp_path: Path) -> None:
    path = _write_task(tmp_path / "sandbox", with_plan=False)

    code = _main(path, tmp_path, "--ohne-plan")

    assert code == 0
    assert len(spy.calls) == 1


@pytest.mark.parametrize("with_plan", [True, False])
@pytest.mark.parametrize("order", [("--ohne-plan", "--waechter"), ("--waechter", "--ohne-plan")])
def test_ohne_plan_with_waechter_exits_2_without_run(
    spy: RunTaskSpy,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    with_plan: bool,
    order: tuple[str, str],
) -> None:
    path = _write_task(tmp_path / "sandbox", with_plan=with_plan)

    code = _main(path, tmp_path, *order)

    captured = capsys.readouterr()
    assert code == 2
    assert spy.calls == []
    assert "--ohne-plan" in captured.err
    assert "--waechter" in captured.err
    assert "usage:" not in captured.err
    assert GUI_OWL_KEY not in captured.out + captured.err
