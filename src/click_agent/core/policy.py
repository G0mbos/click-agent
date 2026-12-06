"""Policy zwischen Modell und Ausführung (Spezifikation: docs/SPEC-LAUFKERN.md, Abschnitt 5)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from click_agent.domain.actions import ExecutableAction
from click_agent.domain.task import Task


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class PolicyLimits(_Model):
    max_wait_seconds: float = 10.0
    max_text_length: int = 500
    max_scroll: int = 20
    max_keys: int = 4


class Allow(_Model):
    pass


class Confirm(_Model):
    reason: str


class Deny(_Model):
    reason: str


type PolicyVerdict = Allow | Confirm | Deny


def check(task: Task, action: ExecutableAction, limits: PolicyLimits) -> PolicyVerdict:
    """Prüft eine Aktion gegen die Aufgabe (Platzhalter)."""
    raise NotImplementedError
