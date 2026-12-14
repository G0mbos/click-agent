"""Gerüst Plan erstellen (Baustein 18, SPEC-PLAN-ERSTELLEN): nur Signaturen."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Literal, Protocol

import anthropic.types
from pydantic import BaseModel, ConfigDict

from click_agent.assign import ChatClient
from click_agent.planfile import Plan
from click_agent.taskfile import TaskFile

MAX_ROUNDS = 3
MAX_COST_USD = Decimal("1.00")
DRAFT_TOOL = "plan_entwurf"
NAME_PATTERN = r"[a-z][a-z0-9_]{0,39}"


class AnonymizeError(ValueError): ...


class DraftError(ValueError): ...


class SaveError(ValueError): ...


class _M(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class FoundValue(_M):
    name: str
    typ: Literal["datum", "betrag", "text"]
    raw: str
    value: str


class Anonymized(_M):
    text: str
    values: tuple[FoundValue, ...]
    hints: tuple[str, ...]


class Draft(_M):
    name: str
    plan: Plan
    samples: dict[str, str]


class CheckResult(_M):
    query: str
    expected: str
    actual: str | None
    ok: bool


class ProbeFeedback(_M):
    end_state: str
    end_event: str | None
    last_step: str | None
    checks: tuple[CheckResult, ...]
    screenshot: bytes | None

    @property
    def success(self) -> bool:
        raise NotImplementedError


class CreationResult(_M):
    status: Literal["ok", "gescheitert"]
    draft: Draft | None
    rounds: int
    cost_usd: Decimal
    reason: str | None


class ProgramBase(_M):
    launch_script: str
    db_dir: str
    startup_seconds: float
    screen_width: int
    screen_height: int


PROGRAMS: Mapping[str, ProgramBase] = {}


class ClaudeMessages(Protocol):
    def create(self, params: Mapping[str, object]) -> anthropic.types.Message: ...


class Prober(Protocol):
    def probe(self, draft: Draft) -> ProbeFeedback: ...


@dataclass(frozen=True)
class CreateDeps:
    gui_owl: ChatClient
    gui_owl_model: str
    claude: ClaudeMessages
    claude_model: str
    prober: Prober
    confirm: Callable[[str], bool]
    show: Callable[[str], None]
    plans_dir: Path
    tasks_dir: Path
    out: Path


def anonymize_request(text: str, model: str) -> dict[str, object]:
    raise NotImplementedError


def anonymize(text: str, client: ChatClient, model: str) -> Anonymized:
    raise NotImplementedError


def draft_request(anonymized: Anonymized, program: str, model: str) -> dict[str, object]:
    raise NotImplementedError


def parse_draft(message: anthropic.types.Message, anonymized: Anonymized) -> Draft:
    raise NotImplementedError


def probe_values(draft: Draft) -> dict[str, str]:
    raise NotImplementedError


def correction_request(
    anonymized: Anonymized,
    program: str,
    draft: Draft | None,
    feedback: ProbeFeedback | None,
    error: str | None,
    model: str,
) -> dict[str, object]:
    raise NotImplementedError


def run_checks(db_path: Path, plan: Plan, values: Mapping[str, str]) -> tuple[CheckResult, ...]:
    raise NotImplementedError


def probe_files(draft: Draft, program: str, probe_id: str) -> tuple[TaskFile, str]:
    raise NotImplementedError


def probe_docker_argv(
    probe_dir: Path,
    run_dir: Path,
    *,
    image: str,
    env_file: Path | None,
    container_name: str,
    task_id: str,
) -> list[str]:
    raise NotImplementedError


def feedback_from_run(run_dir: Path, task_id: str, draft: Draft) -> ProbeFeedback:
    raise NotImplementedError


def create_plan(
    anonymized: Anonymized,
    program: str,
    claude: ClaudeMessages,
    prober: Prober,
    model: str,
    *,
    max_rounds: int = MAX_ROUNDS,
    max_cost: Decimal = MAX_COST_USD,
) -> CreationResult:
    raise NotImplementedError


def save_plan(draft: Draft, program: str, plans_dir: Path, tasks_dir: Path) -> tuple[Path, Path]:
    raise NotImplementedError


def create_flow(text: str, program: str, deps: CreateDeps, *, testdaten: bool) -> int:
    raise NotImplementedError
