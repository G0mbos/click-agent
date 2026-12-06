"""Budgetgrenzen (Spezifikation: docs/SPEC-LAUFKERN.md, Abschnitt 6)."""

from __future__ import annotations

from decimal import Decimal

from pydantic import BaseModel, ConfigDict


class BudgetLimits(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    max_steps: int = 30
    max_cost_usd: Decimal = Decimal("0.50")
    max_seconds: float = 300.0
    max_tokens: int | None = None
