"""Freitext lokal einem Plan zuordnen (Spezifikation: docs/SPEC-ZUORDNEN.md, Abschnitte 3, 5, 6).

Zwei Stufen mit GUI-Owl (Planwahl per `structured_outputs`, Werte per `json_schema`), fail closed.
Freitext und Werte erscheinen nie in Logs oder Fehlermeldungen.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from pathlib import Path
from typing import Literal, Protocol

from openai.types.chat import ChatCompletion
from pydantic import BaseModel, ConfigDict

from click_agent.planfile import Plan
from click_agent.taskfile import SqliteGoal, TaskFile

PLAN_NONE = "KEIN_PLAN"
MAX_TEXT = 500


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class CatalogEntry(_Model):
    name: str
    template_name: str
    plan_file: str
    plan: Plan


class FieldProposal(_Model):
    name: str
    beschreibung: str
    raw: str | None
    value: str | None
    issue: Literal["nicht_im_text", "fehlt", "format"] | None


class Assignment(_Model):
    status: Literal["ok", "kein_plan", "fehler"]
    plan: str | None
    template: str | None
    fields: tuple[FieldProposal, ...]


class ChatClient(Protocol):
    def create(self, params: Mapping[str, object]) -> ChatCompletion: ...


def build_catalog(templates: Mapping[str, TaskFile], tasks_dir: Path) -> tuple[CatalogEntry, ...]:
    raise NotImplementedError


def clean_text(text: str) -> str:
    raise NotImplementedError


def choice_request(text: str, catalog: Sequence[CatalogEntry], model: str) -> dict[str, object]:
    raise NotImplementedError


def values_request(text: str, entry: CatalogEntry, model: str) -> dict[str, object]:
    raise NotImplementedError


def assign(
    text: str, catalog: Sequence[CatalogEntry], client: ChatClient, model: str
) -> Assignment:
    raise NotImplementedError


def check_start(
    entry: CatalogEntry, text: str, values: Mapping[str, str], confirmed: Collection[str]
) -> dict[str, str]:
    raise NotImplementedError


def plan_goal(entry: CatalogEntry, template: TaskFile, values: Mapping[str, str]) -> SqliteGoal:
    raise NotImplementedError
