"""Aufgabe und Bestätigungsregeln (Spezifikation: docs/SPEC-LAUFKERN.md, Abschnitt 4)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, field_validator

from click_agent.domain.actions import ActionKind, normalize_chord, normalize_element_name

_MAX_WINDOW_ENTRY = 100
_NON_EXECUTABLE = frozenset({ActionKind.REQUEST_INPUT, ActionKind.FINISH})


def _only_executable(kind: ActionKind) -> ActionKind:
    if kind in _NON_EXECUTABLE:
        msg = f"{kind.value} ist keine ausführbare Aktionsart."
        raise ValueError(msg)
    return kind


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class ScreenSize(_Model):
    width: int = Field(gt=0)
    height: int = Field(gt=0)


class Region(_Model):
    x: int = Field(ge=0)
    y: int = Field(ge=0)
    width: int = Field(gt=0)
    height: int = Field(gt=0)


class ConfirmKey(_Model):
    keys: tuple[str, ...]

    @field_validator("keys")
    @classmethod
    def _normalize(cls, keys: tuple[str, ...]) -> tuple[str, ...]:
        return normalize_chord(keys)


class ConfirmRegion(_Model):
    region: Region


class ConfirmKind(_Model):
    kind: ActionKind

    @field_validator("kind")
    @classmethod
    def _executable(cls, kind: ActionKind) -> ActionKind:
        return _only_executable(kind)


class ConfirmElement(_Model):
    role: str
    name: str

    @field_validator("name")
    @classmethod
    def _normalize(cls, name: str) -> str:
        return normalize_element_name(name)


type ConfirmRule = ConfirmKey | ConfirmRegion | ConfirmKind | ConfirmElement


class Task(_Model):
    id: str
    goal: str
    screen: ScreenSize
    allowed_kinds: frozenset[ActionKind]
    confirm_rules: tuple[ConfirmRule, ...] = ()
    forbidden_windows: tuple[str, ...] = ()

    @field_validator("forbidden_windows")
    @classmethod
    def _valid_forbidden_windows(cls, entries: tuple[str, ...]) -> tuple[str, ...]:
        for entry in entries:
            if not entry or len(entry) > _MAX_WINDOW_ENTRY:
                msg = f"Verbotenes Fenster: 1 bis {_MAX_WINDOW_ENTRY} Zeichen erforderlich."
                raise ValueError(msg)
            if any(ord(c) < 0x20 or ord(c) == 0x7F for c in entry):
                msg = "Verbotenes Fenster: keine Steuerzeichen erlaubt."
                raise ValueError(msg)
        return entries

    @field_validator("allowed_kinds")
    @classmethod
    def _executable_kinds(cls, kinds: frozenset[ActionKind]) -> frozenset[ActionKind]:
        for kind in kinds:
            _only_executable(kind)
        return kinds
