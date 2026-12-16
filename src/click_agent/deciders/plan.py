"""Plan schrittweise ausführen (Spezifikation: docs/SPEC-PLANER.md, Abschnitte 2 bis 5).

Der aktuelle Schritt ergibt sich aus dem Verlauf (kein eigener Zustand): Er zählt die Einträge
mit `executed` oder `no_progress`. Direkte Schritte kommen ohne Modell-Aufruf, Klick-Schritte
verortet der Ausführer.
"""

from __future__ import annotations

from click_agent.core.protocols import (
    Decider,
    Decision,
    DecisionContext,
    DecisionError,
    StepOutcome,
    Usage,
)
from click_agent.domain.actions import Click, Finish, RequestInput
from click_agent.planfile import GroundStep, ResolvedPlan

_ADVANCING = frozenset({StepOutcome.EXECUTED, StepOutcome.NO_PROGRESS})

WAECHTER_VERSUCHE = 5
WAECHTER_TEMPERATURE = 0.5


class PlanDecider:
    """Umhüllt einen Ausführer; direkte Schritte ohne Modell, Klick-Schritte über den Ausführer."""

    def __init__(
        self, plan: ResolvedPlan, executor: Decider, *, versuche: int | None = None
    ) -> None:
        if versuche is not None:
            raise NotImplementedError("Treffer-Wächter (versuche) ist noch nicht umgesetzt")
        self.plan = plan
        self.executor = executor

    def decide(self, ctx: DecisionContext) -> Decision:
        total = len(self.plan.steps)
        index = min(sum(1 for record in ctx.history if record.outcome in _ADVANCING), total)
        if index == total:
            return Decision(
                action=Finish(
                    claimed="success", reason=f"Plan {self.plan.name} vollständig ausgeführt"
                ),
                usage=Usage(),
                rationale=f"Plan {self.plan.name}, Ende",
            )
        prefix = f"Plan {self.plan.name}, Schritt {index + 1}/{total}"
        step = self.plan.steps[index]
        if not isinstance(step, GroundStep):
            return Decision(action=step, usage=Usage(), rationale=prefix)
        verb = "Click" if step.count == 1 else "Double-click"
        task = ctx.task.model_copy(update={"goal": f"{verb} on {step.target}."})
        answer = self.executor.decide(ctx.model_copy(update={"task": task}))
        action = answer.action
        if isinstance(action, RequestInput):
            return answer
        if not isinstance(action, Click):
            msg = f"{prefix}: erwartet wurde click, geliefert wurde {action.kind.value}"
            raise DecisionError(msg, usage=answer.usage)
        rationale = f"{prefix}: {answer.rationale}" if answer.rationale else prefix
        return Decision(
            action=Click(point=action.point, count=step.count, button="left"),
            usage=answer.usage,
            rationale=rationale,
        )
