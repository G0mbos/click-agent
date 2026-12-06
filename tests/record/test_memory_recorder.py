"""Tests für `InMemoryRecorder` (Spezifikation: docs/SPEC-LAUFKERN.md, Abschnitt 7)."""

from __future__ import annotations

from click_agent.core.protocols import RecordedEvent
from click_agent.core.state_machine import RunEvent, RunState
from click_agent.record.memory import InMemoryRecorder


def event(seq: int) -> RecordedEvent:
    return RecordedEvent(
        seq=seq,
        timestamp=float(seq),
        from_state=RunState.INIT,
        to_state=RunState.OBSERVE,
        event=RunEvent.START,
        step=0,
    )


def test_new_recorder_has_no_events() -> None:
    assert InMemoryRecorder().events == ()


def test_recorder_keeps_events_in_order_as_tuple() -> None:
    recorder = InMemoryRecorder()
    first, second, third = event(0), event(1), event(2)
    recorder.append(first)
    recorder.append(second)
    recorder.append(third)
    assert isinstance(recorder.events, tuple)
    assert recorder.events == (first, second, third)


def test_recorders_do_not_share_events() -> None:
    a, b = InMemoryRecorder(), InMemoryRecorder()
    a.append(event(0))
    assert b.events == ()


def test_events_snapshot_does_not_change_on_later_append() -> None:
    recorder = InMemoryRecorder()
    recorder.append(event(0))
    snapshot = recorder.events
    recorder.append(event(1))
    assert snapshot == (event(0),)
    assert len(recorder.events) == 2
