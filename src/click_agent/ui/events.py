"""UI-Ereignisse aus Laufkern-Ereignissen (Spezifikation: docs/SPEC-DEMO-UI.md, Abschnitt 7).

Pure Funktionen, ohne Netzwerk und ohne Zustand.
"""

from __future__ import annotations

from click_agent.cli import _shorten, describe_element
from click_agent.core.protocols import RecordedEvent, Usage
from click_agent.core.runner import RunResult
from click_agent.core.state_machine import RunEvent, RunState
from click_agent.domain.actions import (
    Action,
    Click,
    ClickRef,
    Drag,
    FillRef,
    Key,
    Scroll,
    TypeText,
)

_PROBLEMS = frozenset(
    {
        RunEvent.FAULT,
        RunEvent.DENY,
        RunEvent.REJECTED,
        RunEvent.LOOP_DETECTED,
        RunEvent.NO_PROGRESS,
        RunEvent.SCREEN_MISMATCH,
        RunEvent.FORBIDDEN_WINDOW,
        RunEvent.GOAL_REJECTED_REPEATEDLY,
    }
)
# Verlassen von DECIDE ohne Entscheidung (keine Aktion; den Stopp meldet das `end`-Ereignis).
_NO_DECISION = frozenset({RunEvent.STOPPED, RunEvent.CRASH, RunEvent.TOO_MANY_FAULTS})


def short_action(action: Action) -> dict[str, object]:
    """Kurzform der Aktion; Koordinaten in Bildschirmpixeln, Text auf 60 Zeichen gekürzt."""
    short: dict[str, object] = {"kind": action.kind.value}
    if isinstance(action, Click | Scroll):
        short["x"] = action.point.x
        short["y"] = action.point.y
    elif isinstance(action, Drag):
        short.update(x=action.start.x, y=action.start.y, to_x=action.end.x, to_y=action.end.y)
    elif isinstance(action, TypeText):
        short["text"] = _shorten(action.text)
    elif isinstance(action, ClickRef | FillRef):
        short["text"] = describe_element(action)  # ohne Wert
    elif isinstance(action, Key):
        short["keys"] = list(action.keys)
    return short


def to_ui_event(event: RecordedEvent, totals: Usage) -> dict[str, object] | None:
    """Bildet ein Laufkern-Ereignis auf ein UI-Ereignis ab; `None`, wenn es keines braucht."""
    if event.event in _PROBLEMS:
        return {
            "type": "problem",
            "step": event.step,
            "event": event.event.value,
            "detail": event.detail,
        }
    if event.from_state is RunState.DECIDE:
        if event.event in _NO_DECISION or event.action is None:
            return None
        return {
            "type": "decision",
            "step": event.step,
            "action": short_action(event.action),
            "rationale": event.rationale,
            "input_tokens": totals.input_tokens,
            "output_tokens": totals.output_tokens,
            "cost_usd": format(totals.cost_usd, "f"),
        }
    if event.event is RunEvent.EXECUTED and event.action is not None:
        return {"type": "executed", "step": event.step, "action": short_action(event.action)}
    return None


def end_event(result: RunResult, verified: bool) -> dict[str, object]:
    return {
        "type": "end",
        "state": result.state.value,
        "cause": result.cause.value,
        "reason": result.reason,
        "steps": result.steps,
        "input_tokens": result.usage.input_tokens,
        "output_tokens": result.usage.output_tokens,
        "cost_usd": format(result.usage.cost_usd, "f"),
        "verified": verified,
    }
