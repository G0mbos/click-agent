"""Plan schrittweise ausführen (Spezifikation: docs/SPEC-PLANER.md, Abschnitte 2 bis 5).

Der aktuelle Schritt ergibt sich aus dem Verlauf (kein eigener Zustand): Er zählt die Einträge
mit `executed` oder `no_progress`. Direkte Schritte kommen ohne Modell-Aufruf, Klick-Schritte
verortet der Ausführer.
"""

from __future__ import annotations

import logging
from collections.abc import Callable

from click_agent.core.protocols import (
    Decider,
    Decision,
    DecisionContext,
    DecisionError,
    StepOutcome,
    Usage,
)
from click_agent.domain.actions import Action, Click, Finish, Key, RequestInput, TypeText, Wait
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
            finish = Decision(
                action=Finish(
                    claimed="success", reason=f"Plan {self.plan.name} vollständig ausgeführt"
                ),
                usage=Usage(),
                rationale=f"Plan {self.plan.name}, Ende",
            )
            if self.versuche is None:
                return finish
            return self._ask_direct(
                ctx,
                goal="The task is complete. Finish.",
                label=f"Plan {self.plan.name}, Ende",
                planned=finish,
                planned_kind="finish",
                is_hit=lambda a: isinstance(a, Finish) and a.claimed == "success",
                strict=False,
            )
        prefix = f"Plan {self.plan.name}, Schritt {index + 1}/{total}"
        step = self.plan.steps[index]
        if not isinstance(step, GroundStep):
            planned = Decision(action=step, usage=Usage(), rationale=prefix)
            if self.versuche is None:
                return planned
            return self._ask_direct(
                ctx,
                goal=_action_text(step),
                label=prefix,
                planned=planned,
                planned_kind=step.kind.value,
                is_hit=lambda a: _matches(step, a),
                strict=True,
            )
        verb = "Click" if step.count == 1 else "Double-click"
        sentence = f"{verb} on {step.target}."
        if self.versuche is not None:
            context = ctx.model_copy(update={"hint": sentence})
        else:
            task = ctx.task.model_copy(update={"goal": sentence})
            context = ctx.model_copy(update={"task": task})
        bereich = step.bereich if self.versuche is not None else None
        attempts = 1 if bereich is None or self.versuche is None else self.versuche
        usage = Usage()
        outside = 0
        for attempt in range(1, attempts + 1):
            try:
                answer = self.executor.decide(context)
            except DecisionError as error:
                if bereich is None:
                    raise
                usage = _add(usage, error.usage)
                kind = "fehler"
            else:
                usage = _add(usage, answer.usage)
                action = answer.action
                if isinstance(action, RequestInput):
                    return answer.model_copy(update={"usage": usage})
                if isinstance(action, Click):
                    if bereich is None or _inside(action.point.x, action.point.y, bereich):
                        rationale = f"{prefix}: {answer.rationale}" if answer.rationale else prefix
                        return Decision(
                            action=Click(point=action.point, count=step.count, button="left"),
                            usage=usage,
                            rationale=rationale,
                        )
                    outside += 1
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
                    continue
                if bereich is None:
                    msg = f"{prefix}: erwartet wurde click, geliefert wurde {action.kind.value}"
                    raise DecisionError(msg, usage=usage)
                kind = _kind_label(action)
            _LOG.info(
                "%s: Aktion %s statt %s verworfen, Versuch %d/%d",
                prefix,
                kind,
                "click" if step.count == 1 else "double_click",
                attempt,
                attempts,
            )
        if outside == attempts:
            msg = f"{prefix}: Klick außerhalb des Trefferbereichs nach {attempts} Versuchen"
        else:
            planned_kind = "click" if step.count == 1 else "double_click"
            msg = f"{prefix}: keine passende Antwort für {planned_kind} nach {attempts} Versuchen"
        raise DecisionError(msg, usage=usage)

    def _ask_direct(
        self,
        ctx: DecisionContext,
        *,
        goal: str,
        label: str,
        planned: Decision,
        planned_kind: str,
        is_hit: Callable[[Action], bool],
        strict: bool,
    ) -> Decision:
        """Fragt den Ausführer bis zu `versuche`-mal; Ergebnis ist die geplante Decision.

        Mit `strict` (Tippen, Tasten) bricht es ohne passende Antwort mit DecisionError ab.
        """
        attempts = self.versuche or 1
        context = ctx.model_copy(update={"hint": goal})
        usage = Usage()
        for attempt in range(1, attempts + 1):
            try:
                answer = self.executor.decide(context)
            except DecisionError as error:
                usage = _add(usage, error.usage)
                kind = "fehler"
            else:
                usage = _add(usage, answer.usage)
                if is_hit(answer.action):
                    rationale = f"{label}: {answer.rationale}" if answer.rationale else label
                    return planned.model_copy(update={"usage": usage, "rationale": rationale})
                kind = _kind_label(answer.action)
            _LOG.info(
                "%s: Aktion %s statt %s verworfen, Versuch %d/%d",
                label,
                kind,
                planned_kind,
                attempt,
                attempts,
            )
        if strict:
            msg = f"{label}: keine passende Antwort für {planned_kind} nach {attempts} Versuchen"
            raise DecisionError(msg, usage=usage)
        return planned.model_copy(update={"usage": usage, "rationale": label})


def _kind_label(action: Action) -> str:
    if isinstance(action, Finish) and action.claimed == "failure":
        return "finish_failure"
    return action.kind.value


def _action_text(step: Action) -> str:
    if isinstance(step, TypeText):
        return f"Type '{step.text}'."
    if isinstance(step, Key):
        return (
            f"The next action is already decided: action=key with keys {'+'.join(step.keys)}. "
            "Perform exactly this action and describe it in the Action line."
        )
    if isinstance(step, Wait):
        return (
            "The next action is already decided: action=wait. "
            "Perform exactly this action and describe it in the Action line."
        )
    raise ValueError(f"kein Action-Text für {step.kind.value}")


def _matches(step: Action, answer: Action) -> bool:
    if isinstance(step, TypeText):
        return isinstance(answer, TypeText) and answer.text == step.text
    if isinstance(step, Wait):
        return isinstance(answer, Wait)
    return isinstance(step, Key) and isinstance(answer, Key) and answer.keys == step.keys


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
