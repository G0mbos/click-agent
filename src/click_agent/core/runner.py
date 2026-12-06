"""Runner (Spezifikation: docs/SPEC-LAUFKERN.md, Abschnitt 8). Platzhalter."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from click_agent.core.budget import BudgetLimits
from click_agent.core.policy import PolicyLimits, PolicyVerdict, check
from click_agent.core.protocols import (
    Clock,
    Decider,
    Environment,
    GoalCheck,
    HumanGate,
    Recorder,
    StepRecord,
    Usage,
)
from click_agent.core.state_machine import RunState
from click_agent.domain.actions import ExecutableAction
from click_agent.domain.task import Task


class EndCause(StrEnum):
    GOAL_MET = "goal_met"
    CLAIM_FAILURE = "claim_failure"
    REQUEST_INPUT = "request_input"
    CONFIRM_REJECTED = "confirm_rejected"
    LOOP = "loop"
    TOO_MANY_FAULTS = "too_many_faults"
    SCREEN_MISMATCH = "screen_mismatch"
    CRASH = "crash"
    BUDGET_STEPS = "budget_steps"
    BUDGET_COST = "budget_cost"
    BUDGET_TOKENS = "budget_tokens"
    BUDGET_TIME = "budget_time"


class RunConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    budget: BudgetLimits = Field(default_factory=BudgetLimits)
    policy: PolicyLimits = Field(default_factory=PolicyLimits)
    loop_threshold: int = 3
    max_consecutive_faults: int = 3


@dataclass(frozen=True)
class RunnerDeps:
    """Abhängigkeiten des Runners; ein Dataclass, weil Protocols keine Pydantic-Felder sind."""

    decider: Decider
    environment: Environment
    human: HumanGate
    goal_check: GoalCheck
    recorder: Recorder
    clock: Clock
    policy: Callable[[Task, ExecutableAction, PolicyLimits], PolicyVerdict] = check


class RunResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    state: RunState
    cause: EndCause
    reason: str
    steps: int
    usage: Usage
    question: str | None
    history: tuple[StepRecord, ...]


def run(task: Task, deps: RunnerDeps, config: RunConfig | None = None) -> RunResult:
    """Führt eine Aufgabe aus (Platzhalter)."""
    raise NotImplementedError
