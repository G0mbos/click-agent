"""Schnittstellen und Datentypen des Laufkerns (docs/SPEC-LAUFKERN.md, Abschnitt 7)."""

from __future__ import annotations

from decimal import Decimal
from enum import StrEnum
from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field

from click_agent.core.state_machine import RunEvent, RunState
from click_agent.domain.actions import Action, ExecutableAction
from click_agent.domain.task import ScreenSize, Task


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Usage(_Model):
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    cost_usd: Decimal = Field(default=Decimal(0), ge=0, strict=True)  # strict: kein float


class PageElement(_Model):
    ref: str
    role: str
    name: str
    nth: int


class PageSnapshot(_Model):
    """Der Accessibility Tree einer Webseite (docs/SPEC-BROWSER-TOOLSET.md, Abschnitt 4)."""

    tree: str
    text: str
    elements: tuple[PageElement, ...]


class Observation(_Model):
    # Bilddaten sind Binärdaten: im JSON als Base64 statt als (ungültiges) UTF-8.
    model_config = ConfigDict(
        frozen=True, extra="forbid", ser_json_bytes="base64", val_json_bytes="base64"
    )

    fingerprint: str
    size: ScreenSize
    image: bytes
    page: PageSnapshot | None = None
    windows: tuple[str, ...] = ()


class StepOutcome(StrEnum):
    EXECUTED = "executed"
    DENIED = "denied"
    EXECUTION_ERROR = "execution_error"
    DECISION_ERROR = "decision_error"
    REJECTED = "rejected"
    BUDGET_EXHAUSTED = "budget_exhausted"
    REQUEST_INPUT = "request_input"
    CLAIM_FAILURE = "claim_failure"
    GOAL_MET = "goal_met"
    GOAL_NOT_MET = "goal_not_met"
    LOOP_DETECTED = "loop_detected"
    CRASH = "crash"
    HUMAN_ANSWER = "human_answer"
    NO_PROGRESS = "no_progress"  # docs/SPEC-ZYKLUS.md, Abschnitt 5


class StepRecord(_Model):
    step: int
    action: Action | None
    outcome: StepOutcome
    detail: str
    cycle_steps: int | None = None  # k bei no_progress (docs/SPEC-ZYKLUS.md), sonst None


class DecisionContext(_Model):
    task: Task
    observation: Observation
    history: tuple[StepRecord, ...]
    hint: str | None = None  # Hinweis für genau diesen Schritt (Planer mit Wächter), sonst None


class Decision(_Model):
    action: Action
    usage: Usage
    rationale: str = ""


class RecordedEvent(_Model):
    seq: int
    timestamp: float
    from_state: RunState
    to_state: RunState
    event: RunEvent
    step: int
    action: Action | None = None
    fingerprint: str | None = None
    usage: Usage | None = None
    detail: str = ""
    rationale: str = ""  # nur auf dem Übergang, der DECIDE verlässt (docs/SPEC-DEMO-UI.md, 3)


class DecisionError(Exception):
    """`decide` konnte keine gültige Aktion liefern."""

    def __init__(self, message: str, usage: Usage | None = None) -> None:
        super().__init__(message)
        self.usage = usage


class ExecutionError(Exception):
    """Die Umgebung konnte die Aktion nicht ausführen."""


class Decider(Protocol):
    def decide(self, ctx: DecisionContext) -> Decision: ...


class Environment(Protocol):
    def observe(self) -> Observation: ...

    def execute(self, action: ExecutableAction) -> None: ...


class HumanGate(Protocol):
    def confirm(self, action: ExecutableAction, reason: str) -> bool: ...

    def ask(self, question: str) -> str | None: ...


class GoalCheck(Protocol):
    def check(self, task: Task) -> bool: ...


class Clock(Protocol):
    def now(self) -> float: ...


class Recorder(Protocol):
    def append(self, event: RecordedEvent) -> None: ...
