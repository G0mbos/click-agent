"""Laufkern mit Aktionen über Refs (docs/SPEC-BROWSER-TOOLSET.md, Abschnitte 3 und 10).

Integration: Laufkern + echte Policy + Fakes. Ein `ClickRef` auf „Bestellen“ mit passender
`ConfirmElement`-Regel fragt den Menschen; lehnt er ab, wird nichts ausgeführt.
"""

from __future__ import annotations

from fakes import decision, finish_success, harness, make_task

from click_agent.core.runner import EndCause
from click_agent.core.state_machine import RunState
from click_agent.domain.actions import ActionKind, ClickRef, FillRef
from click_agent.domain.task import ConfirmElement

KINDS = frozenset({ActionKind.CLICK_REF, ActionKind.FILL_REF})


def order_click() -> ClickRef:
    return ClickRef(ref="ref_9", role="button", name="Bestellen", nth=0)


def name_fill() -> FillRef:
    return FillRef(ref="ref_2", role="textbox", name="Name", nth=0, value="Max")


def test_click_ref_on_confirmed_element_asks_human_and_stops_when_rejected() -> None:
    h = harness([decision(name_fill()), decision(order_click())], confirm_answers=[False])
    task = make_task(
        allowed_kinds=KINDS, confirm_rules=(ConfirmElement(role="button", name="bestellen"),)
    )
    result = h.run(task)
    assert [call.action for call in h.human.calls] == [order_click()]
    assert h.environment.executed == [name_fill()]
    assert result.state == RunState.BRAUCHT_INPUT
    assert result.cause == EndCause.CONFIRM_REJECTED


def test_click_ref_on_confirmed_element_is_executed_when_approved() -> None:
    h = harness(
        [decision(order_click()), decision(finish_success())],
        confirm_answers=[True],
        fingerprints=("A", "B", "C"),
    )
    task = make_task(
        allowed_kinds=KINDS, confirm_rules=(ConfirmElement(role="button", name="Bestellen"),)
    )
    result = h.run(task)
    assert len(h.human.calls) == 1
    assert h.environment.executed == [order_click()]
    assert result.state == RunState.ERFOLG


def test_fill_ref_without_rule_is_executed_without_asking() -> None:
    h = harness([decision(name_fill()), decision(finish_success())], fingerprints=("A", "B", "C"))
    result = h.run(make_task(allowed_kinds=KINDS))
    assert h.human.calls == []
    assert h.environment.executed == [name_fill()]
    assert result.state == RunState.ERFOLG


def test_click_ref_is_not_executed_when_kind_not_allowed() -> None:
    h = harness([decision(order_click()), decision(finish_success())])
    h.run(make_task(allowed_kinds=frozenset({ActionKind.FILL_REF})))
    assert h.environment.attempted == []
    assert h.human.calls == []
