"""Aufgabendatei: Format und Laden (Spezifikation: docs/SPEC-SANDBOX.md, Abschnitt 8).

Neutrales Modul, damit `cli.py` und `eval/series.py` sich nicht gegenseitig importieren.
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    model_validator,
)

from click_agent.core.budget import BudgetLimits
from click_agent.domain.task import Task
from click_agent.planfile import PlanError, ResolvedPlan, load_plan


class FileGoal(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: Literal["file"] = "file"
    path: str
    contains: tuple[str, ...] = Field(min_length=1)


class ClipboardGoal(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: Literal["clipboard"]
    # Kein führender Bindestrich: So lässt sich keine Option an xdotool einschleusen.
    # (Pydantic nutzt Rust-Regex, daher kein Lookahead.)
    window_class: str = Field(pattern=r"^[A-Za-z0-9_.][A-Za-z0-9_.-]{0,63}$")
    equals: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class DomGoal(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: Literal["dom"]
    # Nur localhost: So lässt sich keine fremde Adresse eintragen (SPEC-WEB-DOM, Abschnitt 2).
    cdp_url: str = Field(pattern=r"^http://127\.0\.0\.1:[0-9]{2,5}$")
    heading: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    lines: tuple[
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)], ...
    ] = Field(min_length=1)


class SqliteCheck(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    query: str = Field(min_length=1)
    equals: str
    # Gebundene SQLite-Parameter `:name` (SPEC-ZUORDNEN, 5); leer nicht ausgegeben, damit
    # bestehende Aufgaben unverändert serialisiert werden.
    params: dict[str, str] = Field(default_factory=dict, exclude_if=lambda params: not params)


class SqliteGoal(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: Literal["sqlite"]
    path: str
    checks: tuple[SqliteCheck, ...] = Field(min_length=1)


GoalSpec = FileGoal | ClipboardGoal | DomGoal | SqliteGoal

type Toolset = Literal["computer", "browser"]


class TaskPlan(BaseModel):
    """Verweis auf einen Plan (docs/SPEC-PLANER.md, Abschnitt 6); `file` liegt in `plans/`."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    file: str = Field(pattern=r"^[a-z0-9-]+\.yaml$")
    name: str
    values: dict[str, str]


class TaskFile(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    title: str | None = None  # Anzeigename in der Demo-Oberfläche; sonst gilt `task.id`
    task: Task
    goal: GoalSpec
    toolset: Toolset = "computer"  # "browser": Baum und Refs im Web (docs/SPEC-BROWSER-TOOLSET.md)
    launch: tuple[str, ...] = Field(min_length=1)
    startup_seconds: float = Field(default=5.0, gt=0, le=60)
    budget: BudgetLimits = Field(default_factory=BudgetLimits)
    plan: TaskPlan | None = None  # docs/SPEC-PLANER.md, Abschnitt 6

    @model_validator(mode="after")
    def _browser_needs_dom_goal(self) -> TaskFile:
        if self.toolset == "browser" and not isinstance(self.goal, DomGoal):
            msg = "toolset 'browser' verlangt ein Ziel vom Typ 'dom'."
            raise ValueError(msg)
        return self


def plan_for(taskfile: TaskFile, task_path: Path) -> ResolvedPlan | None:
    """Der aufgelöste Plan der Aufgabe aus `<tasks>/../plans/<file>`; `None` ohne Plan."""
    if taskfile.plan is None:
        return None
    plan = taskfile.plan
    return load_plan(task_path.parent.parent / "plans" / plan.file, plan.name, plan.values)


def task_for_run(taskfile: TaskFile, task_path: Path, *, ohne_plan: bool) -> Task:
    """Aufgabe für den Lauf (SPEC-PLANER, Abschnitt 15).

    Nur mit `ohne_plan` und Auftragssatz ersetzt dieser das Ziel; sonst bleibt die Aufgabe gleich.
    Ein nicht lesbarer Plan führt zu `PlanError`, nie zum stillen Rückfall auf das alte Ziel.
    """
    plan = plan_for(taskfile, task_path) if ohne_plan else None
    if plan is None or plan.auftrag is None:
        return taskfile.task
    return taskfile.task.model_copy(update={"goal": plan.auftrag})


def load_task_file(path: Path) -> TaskFile:
    try:
        raw = path.read_text(encoding="utf-8")
    except (OSError, ValueError) as error:
        raise ValueError(f"Aufgabendatei nicht lesbar: {path} ({type(error).__name__})") from error
    try:
        taskfile = TaskFile.model_validate_json(raw)
    except ValidationError as error:
        problems = "; ".join(
            f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in error.errors()
        )
        raise ValueError(f"Aufgabendatei ungültig: {problems}") from error
    try:
        plan_for(taskfile, path)  # fail closed: ein kaputter Plan lehnt die Aufgabe schon hier ab
    except PlanError as error:
        raise ValueError(f"Aufgabendatei ungültig: {error}") from error
    return taskfile
