"""Aufgabe und Bestätigungsregeln (Spezifikation: docs/SPEC-LAUFKERN.md, Abschnitt 4).

Platzhalter: Deklarationen stehen, Validierung und Normalisierung fehlen noch.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from click_agent.domain.actions import ActionKind


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class ScreenSize(_Model):
    width: int
    height: int


class Region(_Model):
    x: int
    y: int
    width: int
    height: int


class ConfirmKey(_Model):
    keys: tuple[str, ...]


class ConfirmRegion(_Model):
    region: Region


class ConfirmKind(_Model):
    kind: ActionKind


type ConfirmRule = ConfirmKey | ConfirmRegion | ConfirmKind


class Task(_Model):
    id: str
    goal: str
    screen: ScreenSize
    allowed_kinds: frozenset[ActionKind]
    confirm_rules: tuple[ConfirmRule, ...] = ()
