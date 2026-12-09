"""GUI-Owl-Adapter (Spezifikation: docs/SPEC-GUI-OWL-ADAPTER.md). Gerüst ohne Logik."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Final, Protocol

from openai.types.chat import ChatCompletion
from pydantic import BaseModel, ConfigDict, Field

from click_agent.core.protocols import Decision, DecisionContext
from click_agent.deciders.claude import ImageScaler
from click_agent.domain.actions import Point
from click_agent.domain.task import ScreenSize

SYSTEM_PROMPT: Final[str] = ""


class GuiOwlConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    model: str = "gui-owl-1.5-8b"
    image_window: int = Field(default=5, ge=1)
    temperature: float = Field(default=0.0, ge=0)
    max_tokens: int = Field(default=512, gt=0)
    max_parse_retries: int = Field(default=2, ge=0)
    timeout_seconds: float = Field(default=60.0, gt=0)


class ChatClient(Protocol):
    def create(self, params: Mapping[str, object]) -> ChatCompletion: ...


class GuiOwlFatalError(Exception):
    """Nicht behebbarer Fehler des GUI-Owl-Servers."""


class ParsedReply(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    action_text: str
    action: str
    arguments: dict[str, object]
    extra_calls: int


def parse_reply(text: str) -> ParsedReply:
    raise NotImplementedError


def to_screen(coordinate: object, screen: ScreenSize) -> Point:
    raise NotImplementedError


class GuiOwlDecider:
    def __init__(self, config: GuiOwlConfig, client: ChatClient, scaler: ImageScaler) -> None:
        self._config = config
        self._client = client
        self._scaler = scaler

    def decide(self, ctx: DecisionContext) -> Decision:
        raise NotImplementedError
