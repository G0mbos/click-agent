"""Plan schrittweise ausführen (Spezifikation: docs/SPEC-PLANER.md, Abschnitte 2 bis 5).

Schnittstellen-Gerüst (Baustein 17): Signatur, das Verhalten folgt.
"""

from __future__ import annotations

from click_agent.core.protocols import Decider, Decision, DecisionContext
from click_agent.planfile import ResolvedPlan


class PlanDecider:
    """Umhüllt einen Ausführer; direkte Schritte ohne Modell, Klick-Schritte über den Ausführer."""

    def __init__(self, plan: ResolvedPlan, executor: Decider) -> None:
        self.plan = plan
        self.executor = executor

    def decide(self, ctx: DecisionContext) -> Decision:
        raise NotImplementedError
