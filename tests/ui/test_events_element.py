"""Darstellung von `ClickRef`/`FillRef` in UI und CLI (SPEC-BROWSER-TOOLSET, Abschnitt 12.12).

`ClickRef` → `Klick auf ref_N (role "name")`, `FillRef` → `Wert für ref_N (role "name")`.
Den Wert zeigt die UI nicht. Annahme des test-writers: In der UI-Kurzform (ein Dict) steht der Text
als ein Feldwert neben `kind`; der Feldname ist nicht festgelegt und wird nicht geprüft.
"""

from __future__ import annotations

import json
from decimal import Decimal

from ui_fakes import recorded

from click_agent.cli import format_summary
from click_agent.core.protocols import StepOutcome, StepRecord, Usage
from click_agent.core.runner import EndCause, RunResult
from click_agent.core.state_machine import RunEvent, RunState
from click_agent.domain.actions import Action, ClickRef, FillRef
from click_agent.ui.events import to_ui_event

CLICK_TEXT = 'Klick auf ref_2 (button "Bestellen")'
FILL_TEXT = 'Wert für ref_1 (textbox "Name")'
HIDDEN_FILL_VALUE = "Max Muster aus Wien"


def click_ref() -> ClickRef:
    return ClickRef(ref="ref_2", role="button", name="Bestellen", nth=0)


def fill_ref() -> FillRef:
    return FillRef(ref="ref_1", role="textbox", name="Name", nth=0, value=HIDDEN_FILL_VALUE)


def short(action: Action) -> dict[str, object]:
    event = recorded(
        3, RunState.DECIDE, RunEvent.DECIDED, RunState.POLICY, step=2, action=action, rationale=""
    )
    out = to_ui_event(event, Usage())
    assert out is not None
    loaded = json.loads(json.dumps(out))
    assert isinstance(loaded, dict)
    value = loaded["action"]
    assert isinstance(value, dict)
    return value


def test_ui_shows_click_ref_as_text() -> None:
    out = short(click_ref())
    assert out["kind"] == "click_ref"
    assert CLICK_TEXT in out.values()


def test_ui_shows_fill_ref_as_text_without_value() -> None:
    out = short(fill_ref())
    assert out["kind"] == "fill_ref"
    assert FILL_TEXT in out.values()
    assert HIDDEN_FILL_VALUE not in json.dumps(out, ensure_ascii=False)


def test_ui_hides_bool_value_of_fill_ref() -> None:
    action = FillRef(ref="ref_5", role="checkbox", name="AGB", nth=0, value=True)
    out = short(action)
    assert 'Wert für ref_5 (checkbox "AGB")' in out.values()
    assert True not in out.values()


def _summary(action: Action) -> str:
    return format_summary(
        RunResult(
            state=RunState.ERFOLG,
            cause=EndCause.GOAL_MET,
            reason="ok",
            steps=1,
            usage=Usage(input_tokens=1, output_tokens=1, cost_usd=Decimal("0.0001")),
            question=None,
            history=(
                StepRecord(step=1, action=action, outcome=StepOutcome.EXECUTED, detail="d-1"),
            ),
        )
    )


def test_cli_summary_describes_click_ref() -> None:
    assert CLICK_TEXT in _summary(click_ref())


def test_cli_summary_describes_fill_ref() -> None:
    assert FILL_TEXT in _summary(fill_ref())
