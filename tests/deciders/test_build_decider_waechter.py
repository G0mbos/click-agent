"""Verdrahtung des Treffer-Wächters in CLI und Decider-Bau (Auftrag „Treffer-Wächter“, Teil 3).

Festgelegt:
- `run --waechter` (store_true). `build_decider(..., waechter=False)` und
  `decider_for_task(..., waechter=False)` (keyword-only): mit `waechter` → `PlanDecider` mit
  `versuche=WAECHTER_VERSUCHE`, bei GUI-Owl zusätzlich `temperature=WAECHTER_TEMPERATURE`;
  ohne → wie bisher (temperature 0.0, kein Wiederholen).
- `--waechter` bei einer Aufgabe ohne Plan → Fehlermeldung auf stderr, Exit 2, kein Lauf.
- Mit `--trace` und `--waechter` bleibt `TraceDecider` die äußerste Hülle: Verworfene Versuche
  erscheinen nicht in `trace.jsonl` und erzeugen keine Bilder.
Ohne Netz: Die echten Client-Fabriken bekommen einen `httpx2.MockTransport`; der Programmstart
(`cli._run_task`) wird durch einen Fake ersetzt.
"""

from __future__ import annotations

import json
import socket
import subprocess
import time
from collections.abc import Sequence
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
from click_agent.deciders.claude import ClaudeConfig
from click_agent.deciders.claude_client import ClaudeSettings
from click_agent.deciders.gui_owl import GuiOwlConfig, GuiOwlDecider
from click_agent.deciders.gui_owl_client import GuiOwlSettings
from click_agent.deciders.plan import WAECHTER_TEMPERATURE, WAECHTER_VERSUCHE, PlanDecider
from click_agent.domain.actions import Click, Point
from click_agent.model_choice import ModelChoice
from click_agent.planfile import GroundStep, ResolvedPlan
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
ALL_MODELS: list[ModelChoice] = ["gui-owl", "claude-haiku-5-5", "claude-sonnet-5-5"]

# GUI-Owl-Koordinaten (0..1000) auf 1280x800: [500, 500] → (640, 400), [100, 100] → (128, 80).
HIT = [500, 500]
MISS = [100, 100]
BOX = (600, 380, 680, 420)


class Wire:
    """GUI-Owl antwortet der Reihe nach mit Klicks auf `coordinates` (danach immer den letzten);
    Claude antwortet mit einem Linksklick links oben (immer außerhalb von `BOX`)."""

    def __init__(self, coordinates: Sequence[list[int]] = (HIT,)) -> None:
        self.coordinates = list(coordinates)
        self.requests: list[httpx2.Request] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        if request.url.path.endswith("/chat/completions"):
            owl_calls = sum(1 for r in self.requests if r.url.path.endswith("/chat/completions"))
            coordinate = self.coordinates[min(owl_calls, len(self.coordinates)) - 1]
            body = completion_json(answer("Click.", "left_click", coordinate=coordinate))
            return httpx2.Response(200, json=body)
        click = tool_use("left_click", {"coordinate": [5, 5]}, block_id="toolu_C")
        return httpx2.Response(200, json=message_json(message([click])))

    def body(self, index: int) -> dict[str, object]:
        loaded: dict[str, object] = json.loads(self.requests[index].content)
        return loaded


@pytest.fixture(autouse=True)
def _isolated(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for name in ENV_NAMES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(time, "sleep", lambda _seconds: None)


def _install(monkeypatch: pytest.MonkeyPatch, recorder: Wire) -> Wire:
    def fake_openai(settings: GuiOwlSettings, config: GuiOwlConfig) -> openai.OpenAI:
        http_client = openai.DefaultHttpx2Client(transport=httpx2.MockTransport(recorder))
        return gui_owl_client.build_openai(settings, config, http_client=http_client)

    def fake_anthropic(settings: ClaudeSettings, config: ClaudeConfig) -> anthropic.Anthropic:
        http_client = anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(recorder))
        return claude_client.build_anthropic(settings, config, http_client=http_client)

    monkeypatch.setattr(cli, "build_openai", fake_openai)
    monkeypatch.setattr(cli, "build_anthropic", fake_anthropic)
    return recorder


@pytest.fixture
def wire(monkeypatch: pytest.MonkeyPatch) -> Wire:
    return _install(monkeypatch, Wire())


def _claude() -> ClaudeSettings:
    return ClaudeSettings(anthropic_api_key=SecretStr(ANTHROPIC_KEY), _env_file=None)


def _gui_owl() -> GuiOwlSettings:
    return GuiOwlSettings(
        gui_owl_api_key=SecretStr(GUI_OWL_KEY), gui_owl_base_url=GUI_OWL_URL, _env_file=None
    )


def _plan(bereich: tuple[int, int, int, int] | None = BOX) -> ResolvedPlan:
    return ResolvedPlan(
        name="probe", steps=(GroundStep(target="ziel-a", count=1, bereich=bereich),)
    )


def _ctx(done: int = 0) -> DecisionContext:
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


def _owl_bodies(recorder: Wire) -> list[dict[str, object]]:
    return [
        recorder.body(k)
        for k, r in enumerate(recorder.requests)
        if r.url.path.endswith("/chat/completions")
    ]


# --- build_decider(waechter=...) -----------------------------------------------------------------


def test_waechter_constants_are_five_attempts_and_temperature_half() -> None:
    assert WAECHTER_VERSUCHE == 5
    assert WAECHTER_TEMPERATURE == 0.5


@pytest.mark.parametrize("model", ALL_MODELS)
def test_build_decider_with_waechter_and_plan_is_plan_decider(
    wire: Wire, model: ModelChoice
) -> None:
    decider = cli.build_decider(
        model, "computer", _claude(), _gui_owl(), plan=_plan(), waechter=True
    )
    assert isinstance(decider, PlanDecider)
    assert wire.requests == []


def test_gui_owl_with_waechter_sends_temperature_half(wire: Wire) -> None:
    decider = cli.build_decider(
        "gui-owl", "computer", None, _gui_owl(), plan=_plan(), waechter=True
    )

    decision = decider.decide(_ctx())

    assert decision.action == Click(point=Point(x=640, y=400), count=1, button="left")
    bodies = _owl_bodies(wire)
    assert len(bodies) == 1
    assert bodies[0]["temperature"] == WAECHTER_TEMPERATURE


@pytest.mark.parametrize("explicit", [False, True])
def test_gui_owl_without_waechter_keeps_temperature_zero(wire: Wire, explicit: bool) -> None:
    if explicit:
        decider = cli.build_decider(
            "gui-owl", "computer", None, _gui_owl(), plan=_plan(), waechter=False
        )
    else:
        decider = cli.build_decider("gui-owl", "computer", None, _gui_owl(), plan=_plan())

    decider.decide(_ctx())

    assert [b["temperature"] for b in _owl_bodies(wire)] == [0.0]


def test_gui_owl_with_waechter_retries_until_hit(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _install(monkeypatch, Wire([MISS, MISS, HIT]))
    decider = cli.build_decider(
        "gui-owl", "computer", None, _gui_owl(), plan=_plan(), waechter=True
    )

    decision = decider.decide(_ctx())

    assert decision.action == Click(point=Point(x=640, y=400), count=1, button="left")
    assert len(_owl_bodies(recorder)) == 3
    assert all(b["temperature"] == WAECHTER_TEMPERATURE for b in _owl_bodies(recorder))


def test_gui_owl_with_waechter_gives_up_after_five_misses(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _install(monkeypatch, Wire([MISS]))
    decider = cli.build_decider(
        "gui-owl", "computer", None, _gui_owl(), plan=_plan(), waechter=True
    )

    with pytest.raises(DecisionError) as caught:
        decider.decide(_ctx())

    assert "Trefferbereich" in str(caught.value)
    assert len(_owl_bodies(recorder)) == WAECHTER_VERSUCHE


def test_gui_owl_without_waechter_accepts_miss_after_one_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorder = _install(monkeypatch, Wire([MISS, HIT]))
    decider = cli.build_decider("gui-owl", "computer", None, _gui_owl(), plan=_plan())

    decision = decider.decide(_ctx())

    assert decision.action == Click(point=Point(x=128, y=80), count=1, button="left")
    assert len(_owl_bodies(recorder)) == 1


def test_claude_with_waechter_retries_five_times(wire: Wire) -> None:
    decider = cli.build_decider(
        "claude-haiku-5-5", "computer", _claude(), None, plan=_plan(), waechter=True
    )

    with pytest.raises(DecisionError) as caught:
        decider.decide(_ctx())

    assert "Trefferbereich" in str(caught.value)
    assert len(wire.requests) == WAECHTER_VERSUCHE
    assert all(r.url.host == "api.anthropic.com" for r in wire.requests)


def test_waechter_without_bereich_in_plan_asks_once(wire: Wire) -> None:
    decider = cli.build_decider(
        "gui-owl", "computer", None, _gui_owl(), plan=_plan(None), waechter=True
    )

    decider.decide(_ctx())

    assert len(_owl_bodies(wire)) == 1


# --- decider_for_task(waechter=..., trace=...) ---------------------------------------------------

PLAN_YAML = """\
plans:
  probe:
    description: Probe
    placeholders: {}
    steps:
      - kind: click
        target: "ziel-a"
        bereich: [600, 380, 680, 420]
"""


PLAN_YAML_OHNE_BEREICH = """\
plans:
  probe:
    description: Probe
    placeholders: {}
    steps:
      - kind: click
        target: "ziel-a"
      - kind: double_click
        target: "ziel-b"
"""


def _write_task(root: Path, *, with_plan: bool, plan_yaml: str = PLAN_YAML) -> Path:
    (root / "tasks").mkdir(parents=True)
    (root / "plans").mkdir()
    (root / "plans" / "probe.yaml").write_text(plan_yaml, encoding="utf-8")
    data: dict[str, object] = {
        "task": {
            "id": "probe",
            "goal": "Probe.",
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


def test_decider_for_task_with_waechter_retries_with_bereich_from_plan_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    recorder = _install(monkeypatch, Wire([MISS, HIT]))
    path = _write_task(tmp_path / "sandbox", with_plan=True)

    decider = cli.decider_for_task(
        "gui-owl", load_task_file(path), path, None, _gui_owl(), waechter=True
    )
    decision = decider.decide(_ctx())

    assert isinstance(decider, PlanDecider)
    assert decision.action == Click(point=Point(x=640, y=400), count=1, button="left")
    assert len(_owl_bodies(recorder)) == 2


def test_decider_for_task_without_waechter_is_unchanged(wire: Wire, tmp_path: Path) -> None:
    path = _write_task(tmp_path / "sandbox", with_plan=True)

    decider = cli.decider_for_task("gui-owl", load_task_file(path), path, None, _gui_owl())

    assert isinstance(decider, PlanDecider)
    decider.decide(_ctx())
    assert [b["temperature"] for b in _owl_bodies(wire)] == [0.0]


def test_trace_stays_outermost_and_records_only_the_accepted_attempt(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    recorder = _install(monkeypatch, Wire([MISS, MISS, HIT]))
    path = _write_task(tmp_path / "sandbox", with_plan=True)
    trace_dir = tmp_path / "trace"

    decider = cli.decider_for_task(
        "gui-owl", load_task_file(path), path, None, _gui_owl(), trace=trace_dir, waechter=True
    )
    decision = decider.decide(_ctx())

    assert isinstance(decider, TraceDecider)
    assert isinstance(decider.inner, PlanDecider)
    assert len(_owl_bodies(recorder)) == 3
    assert sorted(p.name for p in trace_dir.iterdir()) == ["001.png", "trace.jsonl"]
    lines = (trace_dir / "trace.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    assert json.loads(lines[0])["action"] == decision.action.model_dump(mode="json")
    assert decision.action == Click(point=Point(x=640, y=400), count=1, button="left")


def test_trace_with_waechter_writes_nothing_when_all_attempts_miss(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _install(monkeypatch, Wire([MISS]))
    path = _write_task(tmp_path / "sandbox", with_plan=True)
    trace_dir = tmp_path / "trace"
    decider = cli.decider_for_task(
        "gui-owl", load_task_file(path), path, None, _gui_owl(), trace=trace_dir, waechter=True
    )

    with pytest.raises(DecisionError):
        decider.decide(_ctx())

    assert list(trace_dir.iterdir()) == []


# --- CLI: run --waechter -------------------------------------------------------------------------


def test_run_accepts_waechter_flag() -> None:
    args = cli._parse(["run", "aufgabe.json", "--out", "out", "--waechter"])
    assert args.waechter is True


def test_run_without_waechter_flag_is_false() -> None:
    args = cli._parse(["run", "aufgabe.json", "--out", "out"])
    assert args.waechter is False


def test_waechter_flag_takes_no_value() -> None:
    with pytest.raises(SystemExit):
        cli._parse(["run", "aufgabe.json", "--out", "out", "--waechter=1"])


class RunTaskSpy:
    """Ersetzt `cli._run_task`: kein Programmstart; merkt sich die Aufrufe."""

    def __init__(self) -> None:
        self.calls: list[tuple[tuple[object, ...], dict[str, object]]] = []

    def __call__(self, *args: object, **kwargs: object) -> int:
        self.calls.append((args, kwargs))
        return 0


@pytest.fixture
def spy(monkeypatch: pytest.MonkeyPatch) -> RunTaskSpy:
    """Kein Programmstart, kein Netz, kein Warten; `_run_task` wird aufgezeichnet."""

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


def test_waechter_on_task_without_plan_exits_2_without_run(
    spy: RunTaskSpy, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = _write_task(tmp_path / "sandbox", with_plan=False)

    code = _main(path, tmp_path, "--waechter")

    captured = capsys.readouterr()
    assert code == 2
    assert spy.calls == []
    assert captured.err.strip()
    assert "usage:" not in captured.err
    assert "unrecognized" not in captured.err
    assert "Plan" in captured.err
    assert GUI_OWL_KEY not in captured.out + captured.err


def test_waechter_with_plan_without_any_bereich_exits_2_without_run(
    spy: RunTaskSpy, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Entscheidung 2026-12-16: Plan ohne einen einzigen Schritt mit `bereich` → Exit 2."""
    path = _write_task(tmp_path / "sandbox", with_plan=True, plan_yaml=PLAN_YAML_OHNE_BEREICH)

    code = _main(path, tmp_path, "--waechter")

    captured = capsys.readouterr()
    assert code == 2
    assert spy.calls == []
    assert "bereich" in captured.err
    assert "usage:" not in captured.err
    assert GUI_OWL_KEY not in captured.out + captured.err


def test_plan_without_bereich_runs_normally_without_waechter(
    spy: RunTaskSpy, tmp_path: Path
) -> None:
    path = _write_task(tmp_path / "sandbox", with_plan=True, plan_yaml=PLAN_YAML_OHNE_BEREICH)

    code = _main(path, tmp_path)

    assert code == 0
    assert len(spy.calls) == 1


def test_waechter_on_task_with_plan_runs_with_waechter(spy: RunTaskSpy, tmp_path: Path) -> None:
    """Annahme zur Schnittstelle: `main` reicht den Wächter als `_run_task(..., waechter=True)`."""
    path = _write_task(tmp_path / "sandbox", with_plan=True)

    code = _main(path, tmp_path, "--waechter")

    assert code == 0
    assert len(spy.calls) == 1
    assert spy.calls[0][1].get("waechter") is True


def test_run_without_waechter_runs_without_waechter(spy: RunTaskSpy, tmp_path: Path) -> None:
    path = _write_task(tmp_path / "sandbox", with_plan=False)

    code = _main(path, tmp_path)

    assert code == 0
    assert len(spy.calls) == 1
    assert spy.calls[0][1].get("waechter", False) is False


def test_plain_gui_owl_decider_without_plan_is_unchanged(wire: Wire) -> None:
    decider = cli.build_decider("gui-owl", "computer", None, _gui_owl())
    assert isinstance(decider, GuiOwlDecider)
