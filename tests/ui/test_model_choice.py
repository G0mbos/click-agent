"""Modellwahl in der Web-UI (docs/SPEC-GUI-OWL-ADAPTER.md, Abschnitt 9).

- `StartRequest.model` (streng, Standard Haiku) und `RunPlan.model`.
- `create_app(..., models=...)`: `GET /api/models`, `POST /api/start` mit nicht verfügbarem Modell
  → 400 mit dem Namen der fehlenden Variable, ohne Lauf.
- Statische Seite: Auswahlfeld `<select id="model">`.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import pytest
from pydantic import ValidationError
from starlette.testclient import TestClient
from ui_fakes import EDITOR_GOAL, FakeRunnerFactory, blocking, session, template, templates

from click_agent.ui.app import create_app
from click_agent.ui.plan import StartRequest, build_run_plan

# Gleiche Werte wie `click_agent.cli.ModelChoice`; Literal-Typen sind strukturell gleich.
type Choice = Literal["claude-haiku-5-5", "claude-sonnet-5-5", "gui-owl"]

BASE = "http://localhost:8080"
ORIGIN = {"origin": "http://localhost:8080"}
STATIC = Path(__file__).resolve().parents[2] / "src" / "click_agent" / "ui" / "static"
ALL_MODELS: tuple[Choice, ...] = ("claude-haiku-5-5", "claude-sonnet-5-5", "gui-owl")
TITLES = {
    "claude-haiku-5-5": "Claude Haiku 5.5",
    "claude-sonnet-5-5": "Claude Sonnet 5.5",
    "gui-owl": "GUI-Owl 1.5 (lokal)",
}
KEY_NAMES = {
    "claude-haiku-5-5": "ANTHROPIC_API_KEY",
    "claude-sonnet-5-5": "ANTHROPIC_API_KEY",
    "gui-owl": "GUI_OWL_API_KEY",
}


def _body(**overrides: object) -> dict[str, object]:
    data: dict[str, object] = {"template": "editor", "goal": EDITOR_GOAL, "max_cost_usd": "0.10"}
    data.update(overrides)
    return data


# --- StartRequest / RunPlan ------------------------------------------------------------------


def test_start_request_defaults_to_haiku() -> None:
    assert StartRequest.model_validate(_body()).model == "claude-haiku-5-5"


@pytest.mark.parametrize("model", ALL_MODELS)
def test_start_request_accepts_every_model_choice(model: str) -> None:
    assert StartRequest.model_validate(_body(model=model)).model == model


@pytest.mark.parametrize(
    "model",
    ["gpt-5", "GUI-OWL", "gui_owl", "claude-opus-5-5", "", " gui-owl", 1, None, ["gui-owl"]],
)
def test_start_request_rejects_unknown_model(model: object) -> None:
    with pytest.raises(ValidationError):
        StartRequest.model_validate(_body(model=model))


def test_start_request_still_forbids_extra_fields() -> None:
    with pytest.raises(ValidationError):
        StartRequest.model_validate(_body(model="gui-owl", modell="gui-owl"))


@pytest.mark.parametrize("model", ALL_MODELS)
def test_run_plan_takes_model_from_request(model: str) -> None:
    request = StartRequest.model_validate(_body(model=model))
    assert build_run_plan(template(), "editor", request).model == model


def test_run_plan_defaults_to_haiku() -> None:
    request = StartRequest.model_validate(_body())
    assert build_run_plan(template(), "editor", request).model == "claude-haiku-5-5"


# --- App -------------------------------------------------------------------------------------


@dataclass
class Env:
    client: TestClient
    factory: FakeRunnerFactory


type Build = Callable[[Sequence[Choice] | None], Env]


@pytest.fixture
def make_env(tmp_path: Path) -> Iterator[Build]:
    releases: list[threading.Event] = []

    def build(models: Sequence[Choice] | None) -> Env:
        release = threading.Event()
        releases.append(release)
        run_session, factory = session(blocking(release))
        novnc = tmp_path / "novnc"
        novnc.mkdir(exist_ok=True)
        hosts = ["localhost"]
        origins = ["http://localhost:8080"]
        if models is None:
            app = create_app(
                run_session,
                templates(),
                allowed_hosts=hosts,
                allowed_origins=origins,
                novnc_dir=novnc,
                vnc_address="127.0.0.1:1",
            )
        else:
            app = create_app(
                run_session,
                templates(),
                allowed_hosts=hosts,
                allowed_origins=origins,
                novnc_dir=novnc,
                vnc_address="127.0.0.1:1",
                models=models,
            )
        return Env(TestClient(app, base_url=BASE), factory)

    yield build
    for release in releases:
        release.set()


def _start(env: Env, **overrides: object) -> tuple[int, dict[str, object]]:
    response = env.client.post("/api/start", json=_body(**overrides), headers=ORIGIN)
    data = response.json()
    assert isinstance(data, dict)
    return response.status_code, data


def test_models_default_is_haiku_only(make_env: Build) -> None:
    response = make_env(None).client.get("/api/models")
    assert response.status_code == 200
    assert response.json() == [{"name": "claude-haiku-5-5", "title": "Claude Haiku 5.5"}]


@pytest.mark.parametrize(
    "models",
    [ALL_MODELS, ("gui-owl",), ("claude-haiku-5-5", "claude-sonnet-5-5")],
    ids=["alle", "nur-gui-owl", "nur-claude"],
)
def test_models_lists_available_models_with_titles(
    make_env: Build, models: tuple[Choice, ...]
) -> None:
    response = make_env(models).client.get("/api/models")
    assert response.json() == [{"name": name, "title": TITLES[name]} for name in models]


@pytest.mark.parametrize(
    ("models", "wanted"),
    [
        (("claude-haiku-5-5", "claude-sonnet-5-5"), "gui-owl"),
        (("gui-owl",), "claude-haiku-5-5"),
        (("gui-owl",), "claude-sonnet-5-5"),
    ],
)
def test_start_with_unavailable_model_is_400_naming_variable(
    make_env: Build, models: tuple[Choice, ...], wanted: str
) -> None:
    env = make_env(models)
    status, data = _start(env, model=wanted)
    assert status == 400
    assert KEY_NAMES[wanted] in str(data["error"])
    assert env.factory.plans == []


def test_start_without_model_uses_haiku_and_fails_if_only_gui_owl(make_env: Build) -> None:
    env = make_env(("gui-owl",))
    status, data = _start(env)
    assert status == 400
    assert "ANTHROPIC_API_KEY" in str(data["error"])
    assert env.factory.plans == []


@pytest.mark.parametrize("model", ALL_MODELS)
def test_start_with_available_model_puts_it_into_plan(make_env: Build, model: Choice) -> None:
    env = make_env(ALL_MODELS)
    status, _ = _start(env, model=model)
    assert status == 202
    assert len(env.factory.plans) == 1
    assert env.factory.plans[0].model == model


def test_start_with_unknown_model_is_422(make_env: Build) -> None:
    env = make_env(ALL_MODELS)
    status, data = _start(env, model="gpt-5")
    assert status == 422
    assert "model" in str(data.get("fields"))
    assert env.factory.plans == []


def test_index_has_model_select() -> None:
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    assert '<select id="model"' in html
