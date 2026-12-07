"""Budgetgrenzen (Spezifikation: docs/SPEC-LAUFKERN.md, Abschnitt 6)."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, field_validator

from click_agent.core.protocols import Usage


class BudgetLimits(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    max_steps: int = 30
    max_cost_usd: Decimal = Field(default=Decimal("0.50"), strict=True)  # strict: kein float
    max_seconds: float = 300.0
    max_tokens: int | None = None

    @field_validator("max_cost_usd", mode="before")
    @classmethod
    def _decimal_from_string(cls, value: object) -> object:
        """Ein Text wie "0.30" gilt auch aus einem Dict (wie aus JSON); float und int nicht."""
        if not isinstance(value, str):
            return value
        try:
            return Decimal(value)
        except InvalidOperation:
            msg = "max_cost_usd ist keine Dezimalzahl"
            raise ValueError(msg) from None


class BudgetLimit(StrEnum):
    """Welche Grenze überschritten wurde (intern; der Runner macht daraus eine `EndCause`)."""

    STEPS = "steps"
    COST = "cost"
    TOKENS = "tokens"
    TIME = "time"


class BudgetTracker:
    """Buchhaltung eines Laufs (intern, Spezifikation Abschnitt 6).

    Zählt Schritte, Kosten und Tokens und rechnet die Zeit ohne die Wartezeit beim Menschen.
    Die Uhr kommt von außen: der Tracker bekommt `now` als Argument und kennt keine echte Zeit.
    """

    def __init__(self, limits: BudgetLimits, start: float) -> None:
        self._limits = limits
        self._start = start
        self._human_wait = 0.0
        self._steps = 0
        self._cost = Decimal(0)
        self._input_tokens = 0
        self._output_tokens = 0

    @property
    def steps(self) -> int:
        return self._steps

    @property
    def usage(self) -> Usage:
        return Usage(
            input_tokens=self._input_tokens,
            output_tokens=self._output_tokens,
            cost_usd=self._cost,
        )

    def count_step(self) -> None:
        """Ein Schritt ist ein Aufruf von `decide`."""
        self._steps += 1

    def add_usage(self, usage: Usage) -> None:
        self._cost += usage.cost_usd
        self._input_tokens += usage.input_tokens
        self._output_tokens += usage.output_tokens

    def add_human_wait(self, seconds: float) -> None:
        self._human_wait += seconds

    def _elapsed(self, now: float) -> float:
        return now - self._start - self._human_wait

    def check_before_step(self, now: float) -> BudgetLimit | None:
        """Vor einem Schritt ist das Budget bei Erreichen der Grenze erschöpft (`>=`)."""
        limits = self._limits
        tokens = self._input_tokens + self._output_tokens
        if self._steps >= limits.max_steps:
            return BudgetLimit.STEPS
        if self._cost >= limits.max_cost_usd:
            return BudgetLimit.COST
        if limits.max_tokens is not None and tokens >= limits.max_tokens:
            return BudgetLimit.TOKENS
        if self._elapsed(now) >= limits.max_seconds:
            return BudgetLimit.TIME
        return None

    def check_after_decision(self, now: float) -> BudgetLimit | None:
        """Nach der Entscheidung zählt erst das Überschreiten (`>`); Schritte zählen hier nicht."""
        limits = self._limits
        tokens = self._input_tokens + self._output_tokens
        if self._cost > limits.max_cost_usd:
            return BudgetLimit.COST
        if limits.max_tokens is not None and tokens > limits.max_tokens:
            return BudgetLimit.TOKENS
        if self._elapsed(now) > limits.max_seconds:
            return BudgetLimit.TIME
        return None
