"""Plandatei: Format, Platzhalter und Laden (Spezifikation: docs/SPEC-PLANER.md, Abschnitt 6).

Schnittstellen-Gerüst (Baustein 17): Modelle und Signaturen, das Verhalten folgt.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from click_agent.domain.actions import Key, TypeText, Wait

PLACEHOLDER_NAME = r"[a-z_][a-z0-9_]*"


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class ClickStep(_Model):
    kind: Literal["click"]
    target: str


class DoubleClickStep(_Model):
    kind: Literal["double_click"]
    target: str


class TypeTextStep(_Model):
    kind: Literal["type_text"]
    text: str


class KeyStep(_Model):
    kind: Literal["key"]
    keys: tuple[str, ...]


class WaitStep(_Model):
    kind: Literal["wait"]
    seconds: float


type PlanStep = Annotated[
    ClickStep | DoubleClickStep | TypeTextStep | KeyStep | WaitStep,
    Field(discriminator="kind"),
]


class Plan(_Model):
    description: str
    placeholders: dict[str, str]
    steps: tuple[PlanStep, ...]


class PlanFile(_Model):
    plans: dict[str, Plan]


class GroundStep(_Model):
    """Klick-Schritt, den der Ausführer verortet; `target` ist schon ersetzt."""

    target: str
    count: Literal[1, 2]


class ResolvedPlan(_Model):
    name: str
    steps: tuple[TypeText | Key | Wait | GroundStep, ...]


class PlanError(ValueError):
    """Plan nicht ladbar oder Werte passen nicht (fail closed); die Meldung nennt nie Werte."""


def load_plan(path: Path, name: str, values: Mapping[str, str]) -> ResolvedPlan:
    raise NotImplementedError
