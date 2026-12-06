"""Claude-Adapter (Spezifikation: docs/SPEC-CLAUDE-ADAPTER.md).

Platzhalter: Deklarationen stehen, Verhalten (decide, cost_of, PRICES) fehlt noch.
"""

from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal
from typing import Literal, Protocol

from anthropic.types import Message
from anthropic.types import Usage as SdkUsage
from pydantic import BaseModel, ConfigDict, Field

from click_agent.core.protocols import Decision, DecisionContext, Usage
from click_agent.domain.geometry import ImageSize

ClaudeModel = Literal["claude-sonnet-5-5", "claude-haiku-5-5"]


class ClaudeConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    model: ClaudeModel = "claude-sonnet-5-5"
    max_tokens: int = Field(default=16000, gt=0)
    effort: Literal["medium"] = "medium"
    timeout_seconds: float = Field(default=90.0, gt=0)


class MessagesClient(Protocol):
    def create(self, params: Mapping[str, object]) -> Message: ...


class ImageScaler(Protocol):
    def scale(self, png: bytes, size: ImageSize) -> bytes: ...


class ClaudeFatalError(Exception):
    """Dauerhafter Fehler: Wiederholen bringt nichts, der Lauf endet mit CRASH."""


# Platzhalter: Preise je Modell (Decimal, $ pro Million Tokens) kommen mit der Umsetzung.
PRICES: Mapping[ClaudeModel, Mapping[str, Decimal]] = {}


def cost_of(model: ClaudeModel, usage: SdkUsage) -> Usage:
    raise NotImplementedError


class ClaudeDecider:
    def __init__(self, config: ClaudeConfig, client: MessagesClient, scaler: ImageScaler) -> None:
        self._config = config
        self._client = client
        self._scaler = scaler

    def decide(self, ctx: DecisionContext) -> Decision:
        raise NotImplementedError
