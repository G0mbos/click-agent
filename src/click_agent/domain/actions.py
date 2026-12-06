"""Aktionen des Agents (Spezifikation: docs/SPEC-LAUFKERN.md, Abschnitt 3)."""

from __future__ import annotations

import string
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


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

KNOWN_KEYS: frozenset[str] = frozenset(
    [
        *string.ascii_lowercase,
        *string.digits,
        *(f"f{n}" for n in range(1, 25)),
        *("enter", "tab", "space", "backspace", "delete", "escape", "insert"),
        *("home", "end", "pageup", "pagedown", "up", "down", "left", "right"),
        *("ctrl", "alt", "shift", "super", "capslock", "printscreen", "menu"),
        *("plus", "minus", "comma", "period", "slash"),
    ]
)

_KEY_ALIASES: dict[str, str] = {
    "return": "enter",
    "kp_enter": "enter",
    "linefeed": "enter",
    "control": "ctrl",
    "esc": "escape",
    "del": "delete",
    "cmd": "super",
    "win": "super",
    "meta": "super",
    "option": "alt",
    "pgup": "pageup",
    "pgdn": "pagedown",
}


def normalize_key(name: str) -> str:
    """Normalisiert einen Tastennamen: Rand-Leerraum weg, klein, Alias aufgelöst."""
    lowered = name.strip().lower()
    return _KEY_ALIASES.get(lowered, lowered)


def normalize_chord(keys: tuple[str, ...]) -> tuple[str, ...]:
    """Normalisiert und sortiert einen Tasten-Akkord; wirft `ValueError` bei ungültigen Namen.

    Wird von `Key` und `ConfirmKey` gemeinsam genutzt, damit beide gleich prüfen.
    """
    if not keys:
        msg = "Ein Akkord braucht mindestens eine Taste."
        raise ValueError(msg)
    normalized = tuple(normalize_key(name) for name in keys)
    for name in normalized:
        if not name:
            msg = "Ein Tastenname darf nicht leer sein."
            raise ValueError(msg)
        if "+" in name or any(ch.isspace() for ch in name):
            msg = f"Ungültiger Tastenname {name!r}: kein '+' und kein Leerraum erlaubt."
            raise ValueError(msg)
    if len(set(normalized)) != len(normalized):
        msg = "Eine Taste kommt im Akkord doppelt vor."
        raise ValueError(msg)
    return tuple(sorted(normalized))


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
    count: int = Field(default=1, ge=1, le=3)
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

    @model_validator(mode="after")
    def _movement_is_not_zero(self) -> Scroll:
        if self.dx == 0 and self.dy == 0:
            msg = "Scroll braucht eine Bewegung (dx und dy nicht beide 0)."
            raise ValueError(msg)
        return self


class TypeText(_Model):
    kind: Literal[ActionKind.TYPE_TEXT] = ActionKind.TYPE_TEXT
    text: str = Field(min_length=1)
    expectation: str | None = None


class Key(_Model):
    kind: Literal[ActionKind.KEY] = ActionKind.KEY
    keys: tuple[str, ...]
    expectation: str | None = None

    @field_validator("keys")
    @classmethod
    def _normalize(cls, keys: tuple[str, ...]) -> tuple[str, ...]:
        return normalize_chord(keys)


class Wait(_Model):
    kind: Literal[ActionKind.WAIT] = ActionKind.WAIT
    seconds: float = Field(gt=0, allow_inf_nan=False)
    expectation: str | None = None


class RequestInput(_Model):
    kind: Literal[ActionKind.REQUEST_INPUT] = ActionKind.REQUEST_INPUT
    question: str = Field(min_length=1)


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
