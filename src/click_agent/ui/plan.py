"""Freitext und Vorlagen (Spezifikation: docs/SPEC-DEMO-UI.md, Abschnitt 4 und 13).

`build_run_plan` ist pur: Es nimmt Programmstart, Bildschirm, Aktionsarten und Bestätigungsregeln
aus der Vorlage, ersetzt das Ziel und begrenzt das Budget serverseitig.
"""

from __future__ import annotations

import posixpath
from collections.abc import Mapping
from decimal import Decimal
from pathlib import Path
from typing import Annotated

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
)

from click_agent.assign import CatalogEntry, plan_goal
from click_agent.cli import (
    DomGoal,
    FileGoal,
    GoalSpec,
    SqliteGoal,
    TaskFile,
    Toolset,
    build_decider,
    decider_for_task,
    load_task_file,
)
from click_agent.core.budget import BudgetLimits
from click_agent.core.protocols import Decider, GoalCheck
from click_agent.deciders.claude_client import ClaudeSettings
from click_agent.deciders.gui_owl_client import GuiOwlSettings
from click_agent.domain.task import Task
from click_agent.model_choice import ModelChoice
from click_agent.planfile import load_plan
from click_agent.sandbox.commands import CommandRunner
from click_agent.sandbox.goal import build_goal_check
from click_agent.taskfile import TaskPlan

MAX_COST_USD = Decimal("0.30")
MAX_STEPS = 30
MAX_SECONDS = 300.0
_OUT_PREFIX = "/out/"


class PlanChoice(BaseModel):
    """Bestätigte Zuordnung aus dem Formular (docs/SPEC-ZUORDNEN.md, Abschnitt 6)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    values: dict[str, str]
    confirmed: tuple[str, ...] = ()


class StartRequest(BaseModel):
    """Start-Anfrage der Seite; alles von außen, deshalb streng validiert."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    template: str
    goal: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    max_cost_usd: Decimal = Field(gt=0, le=MAX_COST_USD, allow_inf_nan=False)
    model: ModelChoice = "claude-haiku-5-5"
    plan: PlanChoice | None = None  # docs/SPEC-ZUORDNEN.md, Abschnitt 6

    @field_validator("max_cost_usd", mode="before")
    @classmethod
    def _only_string(cls, value: object) -> object:
        # Abschnitt 13.10: nur ein String, keine JSON-Zahl (kein float, kein int).
        if not isinstance(value, str):
            msg = "max_cost_usd muss ein Text sein"
            raise ValueError(msg)
        return value


class RunPlan(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    template_name: str
    task: Task
    budget: BudgetLimits
    launch: tuple[str, ...]
    startup_seconds: float
    goal: GoalSpec | None  # None: Freitext, ungeprüft
    verified: bool
    toolset: Toolset = "computer"
    model: ModelChoice
    cdp_url: str | None = None  # nur im Browser-Modus, aus dem `DomGoal` der Vorlage
    plan: TaskPlan | None = None  # Plan aus dem Zuordnen (docs/SPEC-ZUORDNEN.md, Abschnitt 2)


def goal_check_for(plan: RunPlan, runner: CommandRunner) -> GoalCheck | None:
    """Freitext (kein Ziel): keine maschinelle Prüfung, der Runner fragt den Menschen."""
    if plan.goal is None:
        return None
    return build_goal_check(plan.goal, runner)


def build_run_plan(template: TaskFile, template_name: str, request: StartRequest) -> RunPlan:
    verified = request.goal == template.task.goal.strip()
    task_id = template.task.id if verified else f"{template_name}-freitext"
    task = template.task.model_copy(update={"id": task_id, "goal": request.goal})
    budget = BudgetLimits(
        max_steps=min(template.budget.max_steps, MAX_STEPS),
        max_cost_usd=request.max_cost_usd,
        max_seconds=min(template.budget.max_seconds, MAX_SECONDS),
        max_tokens=template.budget.max_tokens,
    )
    cdp_url = (
        template.goal.cdp_url
        if template.toolset == "browser" and isinstance(template.goal, DomGoal)
        else None
    )
    return RunPlan(
        template_name=template_name,
        task=task,
        budget=budget,
        launch=template.launch,
        startup_seconds=template.startup_seconds,
        goal=template.goal if verified else None,
        verified=verified,
        toolset=template.toolset,
        model=request.model,
        cdp_url=cdp_url,
    )


def assigned_run_plan(
    run_plan: RunPlan, entry: CatalogEntry, template: TaskFile, values: Mapping[str, str]
) -> RunPlan:
    """Lauf mit zugeordnetem Plan: Ziel ist der Freitext, geprüft über die Abfragen des Plans."""
    task = run_plan.task.model_copy(update={"id": f"{run_plan.template_name}-plan"})
    return run_plan.model_copy(
        update={
            "task": task,
            "goal": plan_goal(entry, template, values),
            "verified": False,
            "plan": TaskPlan(file=entry.plan_file, name=entry.name, values=dict(values)),
        }
    )


def _check_goal_path(name: str, path: str) -> None:
    normalized = posixpath.normpath(path)
    if not normalized.startswith(_OUT_PREFIX) or normalized == _OUT_PREFIX.rstrip("/"):
        msg = f"Vorlage {name}: Die Zieldatei muss unter /out/ liegen."
        raise ValueError(msg)


def load_templates(directory: Path) -> dict[str, TaskFile]:
    """Lädt alle `*.json` im Ordner; der Dateiname ohne Endung ist der Name der Vorlage."""
    templates: dict[str, TaskFile] = {}
    for path in sorted(directory.glob("*.json")):
        template = load_task_file(path)
        if isinstance(template.goal, FileGoal | SqliteGoal):
            _check_goal_path(path.stem, template.goal.path)
        templates[path.stem] = template
    return templates


def decider_for_run(
    plan: RunPlan,
    tasks_dir: Path,
    claude: ClaudeSettings | None,
    gui_owl: GuiOwlSettings | None,
) -> Decider:
    """Decider für einen Lauf der Demo-Oberfläche, mit dem Plan der Vorlage (SPEC-PLANER, 9).

    Die Vorlage ist `<tasks_dir>/<template_name>.json`.
    """
    if plan.plan is not None:  # zugeordneter Plan: seine Werte gewinnen (SPEC-ZUORDNEN, 2)
        assigned = plan.plan
        resolved = load_plan(
            tasks_dir.parent / "plans" / assigned.file, assigned.name, assigned.values
        )
        return build_decider(plan.model, plan.toolset, claude, gui_owl, plan=resolved)
    if not plan.verified:  # von Hand geänderter Text: Lauf ohne Plan (SPEC-PLANER, 9)
        return build_decider(plan.model, plan.toolset, claude, gui_owl)
    path = tasks_dir / f"{plan.template_name}.json"
    taskfile = load_task_file(path)
    return decider_for_task(plan.model, taskfile, path, claude, gui_owl)
