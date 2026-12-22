"""Demo-Oberfläche: Zuordnen und Start mit Plan (docs/SPEC-ZUORDNEN.md, Abschnitte 2, 3, 6, 7).

- `POST /api/assign`: gleiche Origin- (403) und Content-Type-Prüfung (415) wie `/api/start`;
  Body `{goal}`, extra verboten, 1 bis 500 Zeichen, sonst 422. Antwort 200 mit
  `{status, plan, template, title, fields: [{name, beschreibung, value, raw, issue}]}`.
  Body nur aus Leerraum → 422. Kein `assigner` oder `openai.APIConnectionError`,
  `APITimeoutError`, `AuthenticationError` → 200 `{status: "nicht_erreichbar"}`; jede andere
  Ausnahme des `assigner` → 200 `{status: "fehler"}`, nie 500, Text weder in Antwort noch Log
  (Entscheidung des Nutzers 2026-12-13).
- `POST /api/start` mit `plan`: Plan muss im Katalog sein und zur Vorlage passen, die Werte
  bestehen `check_start`; sonst 422 mit `fields == ["plan"]`, ohne Werte in der Antwort.
  Erfolg → `RunPlan` mit Ziel = Freitext, `task.id` `<vorlage>-plan`, `verified=False`,
  Erfolgsprüfung aus `plan_goal`, `plan` = `TaskPlan` mit normalisierten Werten.
- `decider_for_run` mit `RunPlan.plan` → `PlanDecider` mit diesen Werten; Ausführer ist das
  gewählte Modell.

TestClient ohne Server und ohne Modell; der `assigner` ist ein Fake.
"""

from __future__ import annotations

import json
import logging
import threading
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path

import httpx2
import openai
import pytest
from pydantic import SecretStr
from starlette.testclient import TestClient
from ui_fakes import WAIT, FakeRunnerFactory, blocking, session, template, template_data, templates

from click_agent.assign import Assignment, CatalogEntry, FieldProposal
from click_agent.core.protocols import DecisionContext, Observation
from click_agent.deciders.claude import ClaudeDecider
from click_agent.deciders.claude_client import ClaudeSettings
from click_agent.deciders.gui_owl import GuiOwlDecider
from click_agent.deciders.gui_owl_client import GuiOwlSettings
from click_agent.deciders.plan import PlanDecider
from click_agent.domain.actions import TypeText
from click_agent.model_choice import ModelChoice
from click_agent.planfile import Plan
from click_agent.taskfile import SqliteCheck, SqliteGoal, TaskFile, TaskPlan
from click_agent.ui.app import create_app
from click_agent.ui.plan import RunPlan, StartRequest, build_run_plan, decider_for_run

BASE = "http://localhost:8080"
ORIGIN = {"origin": "http://localhost:8080"}
GUI_OWL_KEY = "sk-test-GUIOWL-ZUORDNEN-1234567890"  # gitleaks:allow (Test-Dummy)
ANTHROPIC_KEY = "sk-test-ANTHROPIC-ZUORDNEN-0987654321"  # gitleaks:allow (Test-Dummy)
VORGABE = "1000 Kasse"
BOOK = "/out/gnucash/porto.gnucash"
# Freitext, in dem alle Werte (außer der Vorgabe) wörtlich stehen.
TEXT = "Porto bar bezahlt: 8,50 € am 03.11.2026, Beleg K-0815, Briefmarken, Konto 4910"
VALUES = {
    "kasse": VORGABE,
    "datum": "03.11.2026",
    "beleg": "K-0815",
    "text": "Briefmarken",
    "konto": "4910",
    "betrag": "8,50",
}
# Markante Werte, die nie in Antworten mit Fehler oder in Logs auftauchen dürfen.
MARKED_KONTO = "7777"
MARKED_TEXT = "Porto MARKIERT-ZUORDNEN-42 bar bezahlt"


# --- Bausteine ------------------------------------------------------------------------------------


def plan_data() -> dict[str, object]:
    return {
        "description": "Barbuchung im Kassenkonto",
        "placeholders": {
            "kasse": {"beschreibung": "Kontoname der Kasse", "vorgabe": VORGABE},
            "datum": {"beschreibung": "Belegdatum", "format": "datum"},
            "beleg": "Belegnummer",
            "text": "Buchungstext",
            "konto": {"beschreibung": "Kontonummer des Gegenkontos", "muster": "[0-9]{4}"},
            "betrag": {"beschreibung": "Geldbetrag", "format": "betrag"},
        },
        "steps": [{"kind": "type_text", "text": "{beleg}"}],
        "checks": [
            {"query": "SELECT count(*) FROM transactions WHERE num=:beleg", "equals": "1"},
            {
                "query": "SELECT description, amount FROM transactions WHERE num=:beleg",
                "equals": "{text}|{betrag}",
            },
        ],
    }


def entry(name: str = "barbuchung", template_name: str = "porto") -> CatalogEntry:
    return CatalogEntry(
        name=name,
        template_name=template_name,
        plan_file="gnucash.yaml",
        plan=Plan.model_validate(plan_data()),
    )


def porto_template() -> TaskFile:
    return template(
        task_id="porto",
        goal="Buche Porto bar.",
        title="GnuCash: Porto",
        goal_spec={
            "kind": "sqlite",
            "path": BOOK,
            "checks": [{"query": "SELECT 1", "equals": "1"}],
        },
    )


def all_templates() -> dict[str, TaskFile]:
    return {**templates(), "porto": porto_template()}


def proposal(
    name: str, value: str | None, issue: str | None = None, raw: str | None = None
) -> FieldProposal:
    return FieldProposal.model_validate(
        {
            "name": name,
            "beschreibung": f"Beschreibung {name}",
            "raw": value if raw is None else raw,
            "value": value,
            "issue": issue,
        }
    )


def ok_assignment() -> Assignment:
    return Assignment(
        status="ok",
        plan="barbuchung",
        template="porto",
        fields=(
            proposal("kasse", VORGABE, raw=""),
            proposal("datum", "03.11.2026"),
            proposal("beleg", "K-0815"),
            proposal("text", "Briefmarken"),
            proposal("konto", "4530", "nicht_im_text", raw="4530 Kfz-Kosten"),
            proposal("betrag", None, "fehlt", raw=""),
        ),
    )


def connection_error() -> openai.APIConnectionError:
    request = httpx2.Request("POST", "http://127.0.0.1:8000/v1/chat/completions")
    return openai.APIConnectionError(request=request)


def timeout_error() -> openai.APITimeoutError:
    request = httpx2.Request("POST", "http://127.0.0.1:8000/v1/chat/completions")
    return openai.APITimeoutError(request=request)


def auth_error() -> openai.AuthenticationError:
    request = httpx2.Request("POST", "http://127.0.0.1:8000/v1/chat/completions")
    body = {"error": {"message": "invalid api key", "code": 401}}
    response = httpx2.Response(401, request=request, json=body)
    return openai.AuthenticationError("Error code: 401", response=response, body=body)


@dataclass
class FakeAssigner:
    reply: Assignment | Exception
    calls: list[str] = field(default_factory=list)

    def __call__(self, text: str) -> Assignment:
        self.calls.append(text)
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


@dataclass
class Env:
    client: TestClient
    factory: FakeRunnerFactory
    assigner: FakeAssigner | None


type MakeEnv = Callable[..., Env]


@pytest.fixture
def make_env(tmp_path: Path) -> Iterator[MakeEnv]:
    releases: list[threading.Event] = []

    def build(
        assigner: FakeAssigner | None = None,
        catalog: tuple[CatalogEntry, ...] = (entry(),),
        models: tuple[ModelChoice, ...] = ("claude-haiku-5-5", "gui-owl"),
    ) -> Env:
        release = threading.Event()
        releases.append(release)
        run_session, factory = session(blocking(release))
        (tmp_path / "novnc").mkdir(exist_ok=True)
        app = create_app(
            run_session,
            all_templates(),
            allowed_hosts=["localhost", "127.0.0.1"],
            allowed_origins=["http://localhost:8080"],
            novnc_dir=tmp_path / "novnc",
            vnc_address="127.0.0.1:5900",
            models=models,
            catalog=catalog,
            assigner=assigner,
        )
        return Env(TestClient(app, base_url=BASE), factory, assigner)

    yield build
    for release in releases:
        release.set()


def assign_post(env: Env, body: object) -> httpx2.Response:
    return env.client.post("/api/assign", json=body, headers=ORIGIN)


def start_body(
    values: dict[str, str] | None = None,
    *,
    confirmed: tuple[str, ...] = (),
    name: str = "barbuchung",
    template_name: str = "porto",
    goal: str = TEXT,
    model: ModelChoice = "claude-haiku-5-5",
) -> dict[str, object]:
    return {
        "template": template_name,
        "goal": goal,
        "max_cost_usd": "0.10",
        "model": model,
        "plan": {
            "name": name,
            "values": dict(VALUES if values is None else values),
            "confirmed": list(confirmed),
        },
    }


def start_post(env: Env, body: Mapping[str, object]) -> httpx2.Response:
    return env.client.post("/api/start", json=body, headers=ORIGIN)


def started_plan(env: Env) -> RunPlan:
    assert env.factory.started.wait(WAIT), "Lauf wurde nicht gestartet"
    assert len(env.factory.plans) == 1
    return env.factory.plans[0]


# --- /api/assign: Origin, Content-Type, Body ------------------------------------------------------


def test_assign_without_origin_gets_403(make_env: MakeEnv) -> None:
    env = make_env(FakeAssigner(ok_assignment()))
    assert env.client.post("/api/assign", json={"goal": TEXT}).status_code == 403
    assert env.assigner is not None
    assert env.assigner.calls == []


def test_assign_with_foreign_origin_gets_403(make_env: MakeEnv) -> None:
    env = make_env(FakeAssigner(ok_assignment()))
    response = env.client.post(
        "/api/assign", json={"goal": TEXT}, headers={"origin": "http://evil.example"}
    )
    assert response.status_code == 403


@pytest.mark.parametrize("content_type", ["text/plain", "application/x-www-form-urlencoded"])
def test_assign_with_wrong_content_type_gets_415(make_env: MakeEnv, content_type: str) -> None:
    env = make_env(FakeAssigner(ok_assignment()))
    response = env.client.post(
        "/api/assign",
        content=json.dumps({"goal": TEXT}).encode(),
        headers={**ORIGIN, "content-type": content_type},
    )
    assert response.status_code == 415
    assert env.assigner is not None
    assert env.assigner.calls == []


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"goal": ""},
        {"goal": "   "},
        {"goal": "\n\t \u00a0"},
        {"goal": "x" * 501},
        {"goal": 42},
        {"goal": None},
        {"goal": TEXT, "extra": 1},
        [TEXT],
    ],
    ids=[
        "missing",
        "empty",
        "only-spaces",
        "only-whitespace",
        "too-long",
        "number",
        "null",
        "extra-key",
        "list",
    ],
)
def test_invalid_assign_body_gets_422_without_assigner_call(
    make_env: MakeEnv, body: object
) -> None:
    env = make_env(FakeAssigner(ok_assignment()))
    response = assign_post(env, body)
    assert response.status_code == 422
    assert env.assigner is not None
    assert env.assigner.calls == []


def test_assign_body_that_is_no_json_gets_422(make_env: MakeEnv) -> None:
    env = make_env(FakeAssigner(ok_assignment()))
    response = env.client.post(
        "/api/assign",
        content=b"{kein json",
        headers={**ORIGIN, "content-type": "application/json"},
    )
    assert response.status_code == 422


def test_assign_accepts_500_characters(make_env: MakeEnv) -> None:
    env = make_env(FakeAssigner(ok_assignment()))
    assert assign_post(env, {"goal": "x" * 500}).status_code == 200


# --- /api/assign: Antwort -------------------------------------------------------------------------


def test_assign_passes_the_text_to_the_assigner(make_env: MakeEnv) -> None:
    env = make_env(FakeAssigner(ok_assignment()))
    assign_post(env, {"goal": TEXT})
    assert env.assigner is not None
    assert env.assigner.calls == [TEXT]


def test_assign_ok_returns_plan_template_title_and_fields(make_env: MakeEnv) -> None:
    env = make_env(FakeAssigner(ok_assignment()))
    response = assign_post(env, {"goal": TEXT})
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert data["plan"] == "barbuchung"
    assert data["template"] == "porto"
    assert data["title"] == "GnuCash: Porto"
    assert data["fields"] == [
        {
            "name": item.name,
            "beschreibung": item.beschreibung,
            "value": item.value,
            "raw": item.raw,
            "issue": item.issue,
        }
        for item in ok_assignment().fields
    ]


def test_assign_kein_plan_has_no_fields(make_env: MakeEnv) -> None:
    reply = Assignment(status="kein_plan", plan=None, template=None, fields=())
    env = make_env(FakeAssigner(reply))
    data = assign_post(env, {"goal": TEXT}).json()
    assert data["status"] == "kein_plan"
    assert data["plan"] is None
    assert data["fields"] == []


def test_assign_fehler_is_reported_as_fehler(make_env: MakeEnv) -> None:
    reply = Assignment(status="fehler", plan=None, template=None, fields=())
    env = make_env(FakeAssigner(reply))
    response = assign_post(env, {"goal": TEXT})
    assert response.status_code == 200
    assert response.json()["status"] == "fehler"
    assert response.json()["fields"] == []


def test_assign_without_assigner_is_nicht_erreichbar(make_env: MakeEnv) -> None:
    env = make_env(None)
    response = assign_post(env, {"goal": TEXT})
    assert response.status_code == 200
    assert response.json()["status"] == "nicht_erreichbar"


@pytest.mark.parametrize(
    "error", [connection_error, timeout_error, auth_error], ids=["connection", "timeout", "auth"]
)
def test_assign_unreachable_errors_are_nicht_erreichbar(
    make_env: MakeEnv, error: Callable[[], Exception]
) -> None:
    env = make_env(FakeAssigner(error()))
    response = assign_post(env, {"goal": TEXT})
    assert response.status_code == 200
    assert response.json()["status"] == "nicht_erreichbar"


OTHER_ERRORS: list[Callable[[str], Exception]] = [
    lambda text: RuntimeError(f"kaputt: {text}"),
    lambda text: ValueError(text),
    lambda text: KeyError(text),
]


@pytest.mark.parametrize("error", OTHER_ERRORS, ids=["runtime", "value", "key"])
def test_other_assigner_error_is_fehler_without_text(
    make_env: MakeEnv, caplog: pytest.LogCaptureFixture, error: Callable[[str], Exception]
) -> None:
    """Nie 500: auch eine Ausnahme mit dem Text in der Meldung wird zu `fehler` ohne Text."""
    caplog.set_level(logging.DEBUG)
    env = make_env(FakeAssigner(error(MARKED_TEXT)))
    response = assign_post(env, {"goal": MARKED_TEXT})
    assert response.status_code == 200
    assert response.json()["status"] == "fehler"
    assert response.json()["fields"] == []
    assert "MARKIERT-ZUORDNEN-42" not in response.text
    assert "MARKIERT-ZUORDNEN-42" not in caplog.text


def test_assign_does_not_start_a_run(make_env: MakeEnv) -> None:
    env = make_env(FakeAssigner(ok_assignment()))
    assign_post(env, {"goal": TEXT})
    assert not env.factory.started.wait(0.2)


def test_assign_never_logs_the_text(make_env: MakeEnv, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    for reply in (ok_assignment(), connection_error(), timeout_error(), auth_error()):
        env = make_env(FakeAssigner(reply))
        assign_post(env, {"goal": MARKED_TEXT})
    assert "MARKIERT-ZUORDNEN-42" not in caplog.text


# --- /api/start mit Plan: Erfolg ------------------------------------------------------------------


def test_start_with_plan_runs_with_free_text_as_goal(make_env: MakeEnv) -> None:
    env = make_env()
    response = start_post(env, start_body())
    assert response.status_code == 202
    run_plan = started_plan(env)
    assert run_plan.template_name == "porto"
    assert run_plan.task.goal == TEXT
    assert run_plan.task.id == "porto-plan"
    assert run_plan.verified is False
    assert run_plan.model == "claude-haiku-5-5"
    assert run_plan.launch == porto_template().launch


def test_start_with_plan_carries_the_task_plan(make_env: MakeEnv) -> None:
    env = make_env()
    start_post(env, start_body())
    assert started_plan(env).plan == TaskPlan(file="gnucash.yaml", name="barbuchung", values=VALUES)


def test_start_with_plan_uses_normalized_values(make_env: MakeEnv) -> None:
    env = make_env()
    response = start_post(env, start_body({**VALUES, "betrag": "8,50 €"}))
    assert response.status_code == 202
    plan = started_plan(env).plan
    assert plan is not None
    assert plan.values["betrag"] == "8,50"


def test_start_with_plan_checks_with_bound_plan_queries(make_env: MakeEnv) -> None:
    env = make_env()
    start_post(env, start_body())
    assert started_plan(env).goal == SqliteGoal(
        kind="sqlite",
        path=BOOK,
        checks=(
            SqliteCheck(
                query="SELECT count(*) FROM transactions WHERE num=:beleg",
                equals="1",
                params={"beleg": "K-0815"},
            ),
            SqliteCheck(
                query="SELECT description, amount FROM transactions WHERE num=:beleg",
                equals="Briefmarken|8,50",
                params={"beleg": "K-0815"},
            ),
        ),
    )


def test_start_with_confirmed_value_not_in_text_runs(make_env: MakeEnv) -> None:
    env = make_env()
    body = start_body({**VALUES, "konto": "4930"}, confirmed=("konto",))
    assert start_post(env, body).status_code == 202
    plan = started_plan(env).plan
    assert plan is not None
    assert plan.values["konto"] == "4930"


@pytest.mark.parametrize("model", ["gui-owl", "claude-haiku-5-5"])
def test_start_with_plan_keeps_the_chosen_model(make_env: MakeEnv, model: ModelChoice) -> None:
    env = make_env()
    assert start_post(env, start_body(model=model)).status_code == 202
    assert started_plan(env).model == model


def test_start_without_plan_is_unchanged(make_env: MakeEnv) -> None:
    env = make_env()
    body = {"template": "porto", "goal": TEXT, "max_cost_usd": "0.10"}
    assert start_post(env, body).status_code == 202
    run_plan = started_plan(env)
    assert run_plan.plan is None
    assert run_plan.task.id == "porto-freitext"
    assert run_plan.goal is None


# --- /api/start mit Plan: Ablehnung ---------------------------------------------------------------


def _without(name: str) -> dict[str, str]:
    return {key: value for key, value in VALUES.items() if key != name}


REJECTED: list[tuple[str, dict[str, object]]] = [
    ("unknown-plan", start_body(name="miete")),
    ("wrong-template", start_body(template_name="editor")),
    ("other-template-of-catalog", start_body(template_name="web")),
    ("value-not-in-text", start_body({**VALUES, "konto": MARKED_KONTO})),
    ("confirmed-other-field", start_body({**VALUES, "konto": MARKED_KONTO}, confirmed=("beleg",))),
    ("missing-placeholder", start_body(_without("beleg"))),
    ("extra-placeholder", start_body({**VALUES, "fremd": MARKED_KONTO})),
    ("invalid-date", start_body({**VALUES, "datum": "31.02.2026"}, confirmed=("datum",))),
    ("muster-mismatch", start_body({**VALUES, "konto": "77X7"}, confirmed=("konto",))),
    ("empty-value", start_body({**VALUES, "beleg": ""}, confirmed=("beleg",))),
]


@pytest.mark.parametrize("body", [body for _, body in REJECTED], ids=[i for i, _ in REJECTED])
def test_invalid_plan_start_gets_422_on_plan(make_env: MakeEnv, body: dict[str, object]) -> None:
    env = make_env()
    response = start_post(env, body)
    assert response.status_code == 422
    assert response.json()["fields"] == ["plan"]
    assert env.factory.plans == []


def test_plan_start_with_empty_catalog_gets_422(make_env: MakeEnv) -> None:
    env = make_env(catalog=())
    response = start_post(env, start_body())
    assert response.status_code == 422
    assert response.json()["fields"] == ["plan"]
    assert env.factory.plans == []


def test_rejected_plan_start_never_echoes_values(
    make_env: MakeEnv, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    env = make_env()
    body = start_body({**VALUES, "konto": MARKED_KONTO})
    response = start_post(env, body)
    assert response.status_code == 422
    assert MARKED_KONTO not in response.text
    assert MARKED_KONTO not in caplog.text


def test_plan_start_with_extra_key_in_plan_gets_422(make_env: MakeEnv) -> None:
    env = make_env()
    body = start_body()
    plan = body["plan"]
    assert isinstance(plan, dict)
    body["plan"] = {**plan, "fremd": 1}
    response = start_post(env, body)
    assert response.status_code == 422
    assert env.factory.plans == []


# --- decider_for_run mit RunPlan.plan -------------------------------------------------------------

PLAN_YAML = """\
plans:
  notiz:
    description: Notiz tippen
    placeholders: {gruss: Grußtext}
    steps:
      - kind: type_text
        text: "{gruss}"
    checks:
      - query: "SELECT :gruss"
        equals: "{gruss}"
"""


def _claude() -> ClaudeSettings:
    return ClaudeSettings(anthropic_api_key=SecretStr(ANTHROPIC_KEY), _env_file=None)


def _gui_owl() -> GuiOwlSettings:
    return GuiOwlSettings(
        gui_owl_api_key=SecretStr(GUI_OWL_KEY),
        gui_owl_base_url="http://127.0.0.1:8123/v1",
        _env_file=None,
    )


def _sandbox(root: Path) -> Path:
    tasks = root / "sandbox" / "tasks"
    tasks.mkdir(parents=True)
    (root / "sandbox" / "plans").mkdir()
    (root / "sandbox" / "plans" / "editor.yaml").write_text(PLAN_YAML, encoding="utf-8")
    plain = template_data(task_id="editor")
    with_plan = template_data(task_id="editor-plan")
    with_plan["plan"] = {"file": "editor.yaml", "name": "notiz", "values": {"gruss": "Hallo Welt"}}
    (tasks / "editor.json").write_text(json.dumps(plain), encoding="utf-8")
    (tasks / "editor-plan.json").write_text(json.dumps(with_plan), encoding="utf-8")
    return tasks


def _assigned_run_plan(name: str, model: ModelChoice, gruss: str) -> RunPlan:
    """RunPlan wie nach dem Zuordnen: Freitext (verified=False) und `plan` gesetzt."""
    data = template_data(task_id=name)
    request = StartRequest.model_validate(
        {"template": name, "goal": "Schreib Servus", "max_cost_usd": "0.10", "model": model}
    )
    run_plan = build_run_plan(TaskFile.model_validate(data), name, request)
    return run_plan.model_copy(
        update={"plan": TaskPlan(file="editor.yaml", name="notiz", values={"gruss": gruss})}
    )


def _ctx(run_plan: RunPlan) -> DecisionContext:
    return DecisionContext(
        task=run_plan.task,
        observation=Observation(fingerprint="fp", size=run_plan.task.screen, image=b"\x89PNG"),
        history=(),
    )


@pytest.mark.parametrize(
    ("model", "executor"), [("gui-owl", GuiOwlDecider), ("claude-haiku-5-5", ClaudeDecider)]
)
def test_assigned_plan_gets_plan_decider_with_chosen_executor(
    tmp_path: Path, model: ModelChoice, executor: type
) -> None:
    tasks = _sandbox(tmp_path)
    run_plan = _assigned_run_plan("editor", model, "Servus")

    decider = decider_for_run(run_plan, tasks, _claude(), _gui_owl())

    assert isinstance(decider, PlanDecider)
    assert isinstance(decider.executor, executor)
    assert decider.decide(_ctx(run_plan)).action == TypeText(text="Servus")


def test_assigned_plan_values_win_over_template_plan(tmp_path: Path) -> None:
    tasks = _sandbox(tmp_path)
    run_plan = _assigned_run_plan("editor-plan", "gui-owl", "Moin")

    decider = decider_for_run(run_plan, tasks, None, _gui_owl())

    assert isinstance(decider, PlanDecider)
    assert decider.plan.steps == (TypeText(text="Moin"),)
