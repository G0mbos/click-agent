"""Demo-Oberfläche: Decider mit dem Plan der Vorlage (docs/SPEC-PLANER.md 1.1, 9).

`ui.plan.decider_for_run(run_plan, tasks_dir, claude, gui_owl)` baut den Decider für einen Lauf:
mit Plan der Vorlage `<tasks_dir>/<template_name>.json` → `PlanDecider`, sonst wie bisher.
Ohne Netz: Es wird nur gebaut und ein direkter Planschritt entschieden (kein Modell-Aufruf).
Übergangslösung (Entscheidung des Nutzers): Vorlagentext unverändert (`verified=True`) → Plan;
von Hand geänderter Text (`verified=False`) → Lauf ohne Plan, normaler Decider wie bisher.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import SecretStr
from ui_fakes import template_data

from click_agent.core.protocols import DecisionContext, Observation
from click_agent.deciders.claude import ClaudeDecider
from click_agent.deciders.claude_client import ClaudeSettings
from click_agent.deciders.gui_owl import GuiOwlDecider
from click_agent.deciders.gui_owl_client import GuiOwlSettings
from click_agent.deciders.plan import PlanDecider
from click_agent.domain.actions import Key, TypeText
from click_agent.model_choice import ModelChoice
from click_agent.ui.plan import (
    RunPlan,
    StartRequest,
    build_run_plan,
    decider_for_run,
    load_templates,
)

GUI_OWL_KEY = "sk-test-GUIOWL-UI-1234567890"  # gitleaks:allow (Test-Dummy)
ANTHROPIC_KEY = "sk-test-ANTHROPIC-UI-0987654321"  # gitleaks:allow (Test-Dummy)
REPO = Path(__file__).resolve().parents[2]
PLAN_YAML = """\
plans:
  notiz:
    description: Notiz tippen
    placeholders: {gruss: Grußtext}
    steps:
      - kind: type_text
        text: "{gruss}"
      - kind: key
        keys: [ctrl, s]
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


def _run_plan(tasks: Path, name: str, model: ModelChoice) -> RunPlan:
    template = load_templates(tasks)[name]
    request = StartRequest.model_validate(
        {"template": name, "goal": template.task.goal, "max_cost_usd": "0.10", "model": model}
    )
    run_plan = build_run_plan(template, name, request)
    assert run_plan.verified
    return run_plan


def _ctx(run_plan: RunPlan) -> DecisionContext:
    return DecisionContext(
        task=run_plan.task,
        observation=Observation(fingerprint="fp", size=run_plan.task.screen, image=b"\x89PNG"),
        history=(),
    )


MODELS: list[ModelChoice] = ["gui-owl", "claude-haiku-5-5"]


@pytest.mark.parametrize("model", MODELS)
def test_template_with_plan_gets_plan_decider(tmp_path: Path, model: ModelChoice) -> None:
    tasks = _sandbox(tmp_path)
    run_plan = _run_plan(tasks, "editor-plan", model)

    decider = decider_for_run(run_plan, tasks, _claude(), _gui_owl())

    assert isinstance(decider, PlanDecider)
    assert decider.decide(_ctx(run_plan)).action == TypeText(text="Hallo Welt")


@pytest.mark.parametrize(
    ("model", "expected"), [("gui-owl", GuiOwlDecider), ("claude-haiku-5-5", ClaudeDecider)]
)
def test_template_without_plan_gets_plain_decider(
    tmp_path: Path, model: ModelChoice, expected: type
) -> None:
    tasks = _sandbox(tmp_path)
    run_plan = _run_plan(tasks, "editor", model)

    decider = decider_for_run(run_plan, tasks, _claude(), _gui_owl())

    assert not isinstance(decider, PlanDecider)
    assert isinstance(decider, expected)


def test_plan_steps_follow_in_order(tmp_path: Path) -> None:
    tasks = _sandbox(tmp_path)
    run_plan = _run_plan(tasks, "editor-plan", "gui-owl")
    decider = decider_for_run(run_plan, tasks, None, _gui_owl())
    assert isinstance(decider, PlanDecider)
    assert decider.plan.steps == (TypeText(text="Hallo Welt"), Key(keys=("ctrl", "s")))


def test_repo_template_with_plan_gets_plan_decider() -> None:
    tasks = REPO / "sandbox" / "tasks"
    run_plan = _run_plan(tasks, "gnucash-porto-plan", "gui-owl")
    assert isinstance(decider_for_run(run_plan, tasks, None, _gui_owl()), PlanDecider)


def test_repo_template_without_plan_gets_plain_decider() -> None:
    tasks = REPO / "sandbox" / "tasks"
    run_plan = _run_plan(tasks, "gnucash-porto", "gui-owl")
    assert isinstance(decider_for_run(run_plan, tasks, None, _gui_owl()), GuiOwlDecider)


# --- Übergangslösung: von Hand geänderter Text läuft ohne Plan (Entscheidung des Nutzers) -------


def _freetext_run_plan(tasks: Path, name: str, model: ModelChoice) -> RunPlan:
    template = load_templates(tasks)[name]
    request = StartRequest.model_validate(
        {
            "template": name,
            "goal": template.task.goal + " Bitte zusätzlich speichern.",
            "max_cost_usd": "0.10",
            "model": model,
        }
    )
    run_plan = build_run_plan(template, name, request)
    assert not run_plan.verified
    return run_plan


@pytest.mark.parametrize(
    ("model", "expected"), [("gui-owl", GuiOwlDecider), ("claude-haiku-5-5", ClaudeDecider)]
)
def test_edited_goal_of_plan_template_runs_without_plan(
    tmp_path: Path, model: ModelChoice, expected: type
) -> None:
    """Vorlage mit Plan, Text von Hand geändert (verified=False) → normaler Decider ohne Plan."""
    tasks = _sandbox(tmp_path)
    run_plan = _freetext_run_plan(tasks, "editor-plan", model)

    decider = decider_for_run(run_plan, tasks, _claude(), _gui_owl())

    assert not isinstance(decider, PlanDecider)
    assert isinstance(decider, expected)


def test_edited_goal_of_repo_plan_template_runs_without_plan() -> None:
    tasks = REPO / "sandbox" / "tasks"
    run_plan = _freetext_run_plan(tasks, "gnucash-porto-plan", "gui-owl")
    decider = decider_for_run(run_plan, tasks, None, _gui_owl())
    assert not isinstance(decider, PlanDecider)
    assert isinstance(decider, GuiOwlDecider)
