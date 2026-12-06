"""Aktionen des Agents (Spezifikation: docs/SPEC-LAUFKERN.md, Abschnitt 3).

Platzhalter: Deklarationen stehen, Validierung und Normalisierung fehlen noch.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field


class ActionKind(StrEnum):
    CLICK = "click"
    DRAG = "drag"
    SCROLL = "scroll"
    TYPE_TEXT = "type_text"
    KEY = "key"
    WAIT = "wait"
    REQUEST_INPUT = "request_input"
    FINISH = "finish"


type MouseButton = Literal["left", "right", "middle"]

KNOWN_KEYS: frozenset[str] = frozenset()


def normalize_key(name: str) -> str:
    """Normalisiert einen Tastennamen (Platzhalter)."""
    raise NotImplementedError


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Point(_Model):
    """Display-Pixel; `ge=0` ist deklarativ und wird für Tests beim Import gebraucht."""

    x: int = Field(ge=0)
    y: int = Field(ge=0)


class Click(_Model):
    kind: Literal[ActionKind.CLICK] = ActionKind.CLICK
    point: Point
    button: MouseButton = "left"
    count: int = 1
    expectation: str | None = None


class Drag(_Model):
    kind: Literal[ActionKind.DRAG] = ActionKind.DRAG
    start: Point
    end: Point
    expectation: str | None = None


class Scroll(_Model):
    kind: Literal[ActionKind.SCROLL] = ActionKind.SCROLL
    point: Point
    dx: int
    dy: int
    expectation: str | None = None


class TypeText(_Model):
    kind: Literal[ActionKind.TYPE_TEXT] = ActionKind.TYPE_TEXT
    text: str
    expectation: str | None = None


class Key(_Model):
    kind: Literal[ActionKind.KEY] = ActionKind.KEY
    keys: tuple[str, ...]
    expectation: str | None = None


class Wait(_Model):
    kind: Literal[ActionKind.WAIT] = ActionKind.WAIT
    seconds: float
    expectation: str | None = None


class RequestInput(_Model):
    kind: Literal[ActionKind.REQUEST_INPUT] = ActionKind.REQUEST_INPUT
    question: str


class Finish(_Model):
    kind: Literal[ActionKind.FINISH] = ActionKind.FINISH
    claimed: Literal["success", "failure"]
    reason: str


type ExecutableAction = Annotated[
    Click | Drag | Scroll | TypeText | Key | Wait, Field(discriminator="kind")
]
type Action = Annotated[
    Click | Drag | Scroll | TypeText | Key | Wait | RequestInput | Finish,
    Field(discriminator="kind"),
]
