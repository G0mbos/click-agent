"""Plan schrittweise ausführen (Spezifikation: docs/SPEC-PLANER.md, Abschnitte 2 bis 5).

Der aktuelle Schritt ergibt sich aus dem Verlauf (kein eigener Zustand): Er zählt die Einträge
mit `executed` oder `no_progress`. Direkte Schritte kommen ohne Modell-Aufruf, Klick-Schritte
verortet der Ausführer.
"""

from __future__ import annotations

import logging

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

_LOG = logging.getLogger(__name__)

_ADVANCING = frozenset({StepOutcome.EXECUTED, StepOutcome.NO_PROGRESS})

WAECHTER_VERSUCHE = 5
WAECHTER_TEMPERATURE = 0.5


class PlanDecider:
    """Umhüllt einen Ausführer; direkte Schritte ohne Modell, Klick-Schritte über den Ausführer."""

    def __init__(
        self, plan: ResolvedPlan, executor: Decider, *, versuche: int | None = None
    ) -> None:
        if versuche is not None and versuche < 1:
            raise ValueError("versuche muss mindestens 1 sein")
        self.versuche = versuche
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
        context = ctx.model_copy(update={"task": task})
        bereich = step.bereich if self.versuche is not None else None
        attempts = 1 if bereich is None or self.versuche is None else self.versuche
        usage = Usage()
        for attempt in range(1, attempts + 1):
            try:
                answer = self.executor.decide(context)
            except DecisionError as error:
                if bereich is None:
                    raise
                raise DecisionError(str(error), usage=_add(usage, error.usage)) from error
            usage = _add(usage, answer.usage)
            action = answer.action
            if isinstance(action, RequestInput):
                return answer.model_copy(update={"usage": usage})
            if not isinstance(action, Click):
                msg = f"{prefix}: erwartet wurde click, geliefert wurde {action.kind.value}"
                raise DecisionError(msg, usage=usage)
            if bereich is None or _inside(action.point.x, action.point.y, bereich):
                rationale = f"{prefix}: {answer.rationale}" if answer.rationale else prefix
                return Decision(
                    action=Click(point=action.point, count=step.count, button="left"),
                    usage=usage,
                    rationale=rationale,
                )
            _LOG.info(
                "Plan %s, Schritt %d/%d: Klick (%d, %d) außerhalb des Trefferbereichs "
                "verworfen, Versuch %d/%d",
                self.plan.name,
                index + 1,
                total,
                action.point.x,
                action.point.y,
                attempt,
                attempts,
            )
        msg = f"{prefix}: Klick außerhalb des Trefferbereichs nach {attempts} Versuchen"
        raise DecisionError(msg, usage=usage)


def _add(left: Usage, right: Usage | None) -> Usage:
    if right is None:
        return left
    return Usage(
        input_tokens=left.input_tokens + right.input_tokens,
        output_tokens=left.output_tokens + right.output_tokens,
        cost_usd=left.cost_usd + right.cost_usd,
    )


def _inside(x: int, y: int, bereich: tuple[int, int, int, int]) -> bool:
    x1, y1, x2, y2 = bereich
    return x1 <= x <= x2 and y1 <= y <= y2
