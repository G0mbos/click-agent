"""Modellname für GUI-Owl aus der Umgebung (Auftrag „Nachtrainiertes Modell messen“, Teile 1 und 2).

Festgelegt:
- `GuiOwlSettings.gui_owl_model: str`, Standard `"gui-owl-1.5-8b"`, aus `GUI_OWL_MODEL` (gleicher
  Mechanismus wie `gui_owl_base_url`). Erlaubt nur `[A-Za-z0-9][A-Za-z0-9._-]{0,63}` (ganzer Wert,
  auch kein Zeilenumbruch am Ende); sonst `ValidationError`, ohne den Key in der Meldung.
- Ungültiger Name → `cli._gui_owl_settings()` liefert `None`; `run --model gui-owl` → Exit 2.
- `build_decider`/`decider_for_task` für `gui-owl` schicken den Namen als `model` an den Server,
  auch im Wächter-Modus (dort weiter mit `WAECHTER_TEMPERATURE`).
Ohne Netz: `cli.build_openai` bekommt einen `httpx2.MockTransport`, der die Anfragen aufzeichnet.

Hinweis zur Typprüfung: Das Feld ist noch nicht Teil der Schnittstelle; die Tests setzen es über die
Umgebung bzw. lesen es über `model_dump()`, damit mypy ohne Produktionsgerüst sauber bleibt.
"""

from __future__ import annotations

import json
import re
import socket
import subprocess
import time
from collections.abc import Callable
from pathlib import Path

import httpx2
import openai
import pytest
from claude_fakes import context, make_task, observation
from gui_owl_fakes import answer, completion_json, screen_1280
from hypothesis import given
from hypothesis import strategies as st
from png_tools import solid_png
from pydantic import SecretStr, ValidationError

from click_agent import cli
from click_agent.core.protocols import Decider
from click_agent.deciders import gui_owl_client
from click_agent.deciders.gui_owl import GuiOwlConfig
from click_agent.deciders.gui_owl_client import GuiOwlSettings
from click_agent.deciders.plan import WAECHTER_TEMPERATURE
from click_agent.planfile import GroundStep, ResolvedPlan
from click_agent.taskfile import load_task_file

KEY = "sk-test-GUIOWL-GEHEIM-1234567890"  # gitleaks:allow (Test-Dummy, kein echter Key)
URL = "http://127.0.0.1:8123/v1"
DEFAULT_MODEL = "gui-owl-1.5-8b"
FT_MODEL = "owl-ft"
NAME_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
ENV_NAMES = (
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_BASE_URL",
    "GUI_OWL_API_KEY",
    "GUI_OWL_BASE_URL",
    "GUI_OWL_MODEL",
    "OPENAI_API_KEY",
    "OPENAI_BASE_URL",
)

# Noch ohne `gui_owl_model`-Parameter in der Signatur: über Callable[..., T] aufrufen (siehe oben).
make_settings: Callable[..., GuiOwlSettings] = GuiOwlSettings


@pytest.fixture(autouse=True)
def _isolated(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for name in ENV_NAMES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(time, "sleep", lambda _seconds: None)


def _model_of(settings: GuiOwlSettings) -> object:
    return settings.model_dump().get("gui_owl_model")


def _settings(model: str | None = None) -> GuiOwlSettings:
    if model is None:
        return GuiOwlSettings(gui_owl_api_key=SecretStr(KEY), gui_owl_base_url=URL, _env_file=None)
    return make_settings(
        gui_owl_api_key=SecretStr(KEY), gui_owl_base_url=URL, gui_owl_model=model, _env_file=None
    )


# --- GuiOwlSettings.gui_owl_model ---


def test_model_defaults_to_base_model(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GUI_OWL_API_KEY", KEY)
    assert _model_of(GuiOwlSettings(_env_file=None)) == DEFAULT_MODEL


def test_model_is_read_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GUI_OWL_API_KEY", KEY)
    monkeypatch.setenv("GUI_OWL_MODEL", FT_MODEL)
    assert _model_of(GuiOwlSettings(_env_file=None)) == FT_MODEL


def test_model_is_read_from_explicit_env_file(tmp_path: Path) -> None:
    path = tmp_path / "test.env"
    path.write_text(f"GUI_OWL_API_KEY={KEY}\nGUI_OWL_MODEL={FT_MODEL}\n", encoding="utf-8")
    assert _model_of(GuiOwlSettings(_env_file=path)) == FT_MODEL


def test_model_can_be_passed_explicitly() -> None:
    assert _model_of(_settings(FT_MODEL)) == FT_MODEL


@pytest.mark.parametrize(
    "name",
    [
        pytest.param(DEFAULT_MODEL, id="basis"),
        pytest.param(FT_MODEL, id="lora"),
        pytest.param("a", id="ein-zeichen"),
        pytest.param("7", id="ziffer"),
        pytest.param("Owl_FT.v2-final", id="gemischt"),
        pytest.param("a" * 64, id="64-zeichen"),
    ],
)
def test_allowed_model_names(name: str) -> None:
    assert _model_of(_settings(name)) == name


@pytest.mark.parametrize(
    "name",
    [
        pytest.param("", id="leer"),
        pytest.param("-owl", id="bindestrich-vorne"),
        pytest.param(".owl", id="punkt-vorne"),
        pytest.param("_owl", id="unterstrich-vorne"),
        pytest.param("a" * 65, id="65-zeichen"),
        pytest.param("owl ft", id="leerzeichen-innen"),
        pytest.param(" owl-ft", id="leerzeichen-vorne"),
        pytest.param("owl-ft ", id="leerzeichen-hinten"),
        pytest.param("owl-ft\n", id="zeilenumbruch-hinten"),
        pytest.param("owl/ft", id="schraegstrich"),
        pytest.param("../owl", id="pfad"),
        pytest.param("owl:ft", id="doppelpunkt"),
        pytest.param("owlä", id="umlaut"),
        pytest.param("owl\x00ft", id="nullbyte"),
    ],
)
def test_rejected_model_names(name: str) -> None:
    with pytest.raises(ValidationError):
        _settings(name)


@pytest.mark.parametrize("name", ["", "owl ft", "owl/ft", "a" * 65, "owl-ft\n"])
def test_rejected_model_name_does_not_leak_key(name: str) -> None:
    with pytest.raises(ValidationError) as info:
        _settings(name)
    for text in (str(info.value), repr(info.value)):
        assert "GEHEIM" not in text
        assert "1234567890" not in text


def test_rejected_model_name_from_environment_does_not_leak_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GUI_OWL_API_KEY", KEY)
    monkeypatch.setenv("GUI_OWL_MODEL", "owl ft")
    with pytest.raises(ValidationError) as info:
        GuiOwlSettings(_env_file=None)
    assert "GEHEIM" not in str(info.value)
    assert "GEHEIM" not in repr(info.value)


@given(st.from_regex(NAME_PATTERN, fullmatch=True))
def test_every_name_matching_the_rule_is_accepted(name: str) -> None:
    assert _model_of(_settings(name)) == name


@given(st.text(max_size=80))
def test_name_is_accepted_exactly_when_it_matches_the_rule(name: str) -> None:
    allowed = NAME_PATTERN.fullmatch(name) is not None
    try:
        result = _settings(name)
    except ValidationError:
        assert not allowed, f"gültiger Name abgelehnt: {name!r}"
    else:
        assert allowed, f"ungültiger Name angenommen: {name!r}"
        assert _model_of(result) == name


def test_gui_owl_settings_helper_is_none_for_invalid_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GUI_OWL_API_KEY", KEY)
    monkeypatch.setenv("GUI_OWL_MODEL", "owl/ft")
    assert cli._gui_owl_settings() is None


def test_gui_owl_settings_helper_reads_model_from_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GUI_OWL_API_KEY", KEY)
    monkeypatch.setenv("GUI_OWL_MODEL", FT_MODEL)
    settings = cli._gui_owl_settings()
    assert settings is not None
    assert _model_of(settings) == FT_MODEL


# --- Modellname in der Anfrage an den Server ---


class Wire:
    """Zeichnet die Anfragen auf und antwortet immer mit einem Klick in die Mitte."""

    def __init__(self) -> None:
        self.requests: list[httpx2.Request] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        body = completion_json(answer("Click.", "left_click", coordinate=[500, 500]))
        return httpx2.Response(200, json=body)

    def bodies(self) -> list[dict[str, object]]:
        result: list[dict[str, object]] = []
        for request in self.requests:
            if request.url.path.endswith("/chat/completions"):
                loaded: dict[str, object] = json.loads(request.content)
                result.append(loaded)
        return result


@pytest.fixture
def wire(monkeypatch: pytest.MonkeyPatch) -> Wire:
    recorder = Wire()

    def fake_openai(settings: GuiOwlSettings, config: GuiOwlConfig) -> openai.OpenAI:
        http_client = openai.DefaultHttpx2Client(transport=httpx2.MockTransport(recorder))
        return gui_owl_client.build_openai(settings, config, http_client=http_client)

    monkeypatch.setattr(cli, "build_openai", fake_openai)
    return recorder


def _decide(decider: Decider) -> None:
    screen = screen_1280()
    image = solid_png(screen.width, screen.height)
    decider.decide(context(task=make_task(screen), obs=observation(screen, image=image)))


def _plan() -> ResolvedPlan:
    return ResolvedPlan(
        name="probe", steps=(GroundStep(target="ziel-a", count=1, bereich=(0, 0, 1280, 800)),)
    )


def test_request_uses_default_model_name(wire: Wire) -> None:
    _decide(cli.build_decider("gui-owl", "computer", None, _settings()))
    assert [b["model"] for b in wire.bodies()] == [DEFAULT_MODEL]


def test_request_uses_configured_model_name(wire: Wire) -> None:
    _decide(cli.build_decider("gui-owl", "computer", None, _settings(FT_MODEL)))
    assert [b["model"] for b in wire.bodies()] == [FT_MODEL]


def test_request_uses_configured_model_name_with_plan(wire: Wire) -> None:
    decider = cli.build_decider("gui-owl", "computer", None, _settings(FT_MODEL), plan=_plan())
    _decide(decider)
    assert [b["model"] for b in wire.bodies()] == [FT_MODEL]


def test_waechter_uses_configured_model_name_and_waechter_temperature(wire: Wire) -> None:
    decider = cli.build_decider(
        "gui-owl", "computer", None, _settings(FT_MODEL), plan=_plan(), waechter=True
    )
    _decide(decider)
    bodies = wire.bodies()
    assert len(bodies) == 1
    assert bodies[0]["model"] == FT_MODEL
    assert bodies[0]["temperature"] == WAECHTER_TEMPERATURE


def test_waechter_uses_default_model_name_without_variable(wire: Wire) -> None:
    decider = cli.build_decider(
        "gui-owl", "computer", None, _settings(), plan=_plan(), waechter=True
    )
    _decide(decider)
    assert [b["model"] for b in wire.bodies()] == [DEFAULT_MODEL]


def test_model_name_from_environment_reaches_the_server(
    wire: Wire, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Integration: Umgebung → `_gui_owl_settings()` → `decider_for_task` → Anfrage."""
    monkeypatch.setenv("GUI_OWL_API_KEY", KEY)
    monkeypatch.setenv("GUI_OWL_BASE_URL", URL)
    monkeypatch.setenv("GUI_OWL_MODEL", FT_MODEL)
    path = _write_task(tmp_path / "sandbox")
    settings = cli._gui_owl_settings()
    assert settings is not None

    _decide(cli.decider_for_task("gui-owl", load_task_file(path), path, None, settings))

    assert [b["model"] for b in wire.bodies()] == [FT_MODEL]


def _write_task(root: Path) -> Path:
    (root / "tasks").mkdir(parents=True)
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
    path = root / "tasks" / "probe.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


# --- CLI: ungültiger Modellname ---


def test_run_with_invalid_model_name_exits_2_without_run_or_key(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def forbidden(*_args: object, **_kwargs: object) -> int:
        raise AssertionError("Lauf, Programmstart oder Netzwerk im Test")

    monkeypatch.setattr(subprocess, "Popen", forbidden)
    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(cli, "_run_task", forbidden)
    monkeypatch.setenv("GUI_OWL_API_KEY", KEY)
    monkeypatch.setenv("GUI_OWL_MODEL", "owl ft")
    path = _write_task(tmp_path / "sandbox")

    code = cli.main(["run", str(path), "--out", str(tmp_path / "out"), "--model", "gui-owl"])

    captured = capsys.readouterr()
    assert code == 2
    assert captured.err.strip()
    assert KEY not in captured.out + captured.err
