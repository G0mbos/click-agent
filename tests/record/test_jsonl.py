"""`JsonlRecorder` (Spezifikation: docs/SPEC-SANDBOX.md, Abschnitt 7).

Pro Event eine JSON-Zeile (UTF-8, `\\n`), sofort geflusht: Die Datei ist schon während des
Laufs vollständig lesbar, ohne den Recorder zu schließen.
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

from click_agent.core.protocols import RecordedEvent, Recorder, Usage
from click_agent.core.state_machine import RunEvent, RunState
from click_agent.domain.actions import Point, Scroll, TypeText
from click_agent.record.jsonl import JsonlRecorder


def start_event() -> RecordedEvent:
    return RecordedEvent(
        seq=0,
        timestamp=1000.0,
        from_state=RunState.INIT,
        to_state=RunState.OBSERVE,
        event=RunEvent.START,
        step=0,
    )


def typed_event() -> RecordedEvent:
    return RecordedEvent(
        seq=1,
        timestamp=1001.5,
        from_state=RunState.DECIDE,
        to_state=RunState.POLICY,
        event=RunEvent.DECIDED,
        step=1,
        action=TypeText(text='Grüße\nZeile 2 "zitiert"'),
        fingerprint="ab" * 32,
        usage=Usage(input_tokens=12, output_tokens=3, cost_usd=Decimal("0.0012")),
        detail="Ä-Detail",
    )


def scroll_event() -> RecordedEvent:
    return RecordedEvent(
        seq=2,
        timestamp=1002.0,
        from_state=RunState.EXECUTE,
        to_state=RunState.VERIFY,
        event=RunEvent.EXECUTED,
        step=1,
        action=Scroll(point=Point(x=1, y=2), dx=0, dy=-3),
    )


def read_events(path: Path) -> list[RecordedEvent]:
    lines = path.read_bytes().decode("utf-8").split("\n")
    assert lines[-1] == "", "jede Zeile endet mit \\n"
    return [RecordedEvent.model_validate_json(line) for line in lines[:-1]]


def test_jsonl_recorder_satisfies_protocol(tmp_path: Path) -> None:
    recorder: Recorder = JsonlRecorder(tmp_path / "events.jsonl")
    assert recorder is not None


def test_each_event_is_readable_right_after_append(tmp_path: Path) -> None:
    path = tmp_path / "events.jsonl"
    recorder = JsonlRecorder(path)
    events = [start_event(), typed_event(), scroll_event()]
    for count, event in enumerate(events, start=1):
        recorder.append(event)
        assert read_events(path) == events[:count]


def test_lines_are_exact_model_dump_json_with_lf_only(tmp_path: Path) -> None:
    path = tmp_path / "events.jsonl"
    recorder = JsonlRecorder(path)
    recorder.append(start_event())
    recorder.append(typed_event())
    data = path.read_bytes()
    assert b"\r" not in data
    expected = start_event().model_dump_json() + "\n" + typed_event().model_dump_json() + "\n"
    assert data == expected.encode("utf-8")


def test_text_with_newline_stays_on_one_line(tmp_path: Path) -> None:
    path = tmp_path / "events.jsonl"
    JsonlRecorder(path).append(typed_event())
    assert path.read_bytes().count(b"\n") == 1
