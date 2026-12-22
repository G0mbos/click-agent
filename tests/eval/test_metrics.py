"""Kennzahlen eines Laufs aus der Ereignisdatei (docs/SPEC-MESSREIHE.md, Abschnitt 3.1).

Die Fixtures unter `fixtures/` sind gekürzte echte Läufe vom 2026-12-10 (Start, erste
Beobachtung und die letzten Einträge). Erwartungswerte sind von Hand aus den Dateien
abgelesen: Kosten, Tokens, Schritte, Dauer, Aktionen und Stillstand.
"""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

import pytest
from eval_fakes import event_dicts, lines_of, write_events

from click_agent.eval.metrics import RunResult, is_infrastructure_failure, read_run

FIXTURES = Path(__file__).resolve().parent / "fixtures"

SUCCESS = FIXTURES / "events-gnucash-porto-20261210-184744.jsonl"  # Haiku, goal_met
LOOP = FIXTURES / "events-gnucash-porto-20261210-185228.jsonl"  # GUI-Owl, loop_detected
BUDGET = FIXTURES / "events-gnucash-porto-20261210-200803.jsonl"  # GUI-Owl, budget_exhausted
REJECTED = FIXTURES / "events-gnucash-lieferant-20261210-185509.jsonl"  # goal_rejected_repeatedly


def write_raw(directory: Path, text: str, task_id: str = "gnucash-porto") -> Path:
    path = directory / f"events-{task_id}-20261211-120000.jsonl"
    path.write_bytes(text.encode("utf-8"))
    return path


# --- Echte Läufe ----------------------------------------------------------------------------------


def test_successful_haiku_run_is_read_completely() -> None:
    result = read_run(SUCCESS)
    assert result.task_id == "gnucash-porto"
    assert result.end_state == "erfolg"
    assert result.end_event == "goal_met"
    assert result.steps == 10
    assert result.duration_s == pytest.approx(19571.520985198 - 19547.476388917)
    assert result.cost_usd == Decimal("0.0660438")
    assert result.input_tokens == 109828
    assert result.output_tokens == 1276
    assert result.actions == 9
    # Nur der erste Klick (Schritt 1) ließ den Bildschirm unverändert.
    assert result.stalled_actions == 1


def test_loop_detected_run_counts_every_action_as_stalled() -> None:
    result = read_run(LOOP)
    assert result.end_state == "braucht_input"
    assert result.end_event == "loop_detected"
    assert result.steps == 12
    assert result.duration_s == pytest.approx(19894.564503546 - 19832.068299263)
    assert result.cost_usd == Decimal(0)
    assert result.input_tokens == 6596 + 6642
    assert result.output_tokens == 79 + 79
    assert result.actions == 3
    assert result.stalled_actions == 3


def test_budget_exhausted_run_ends_aborted() -> None:
    result = read_run(BUDGET)
    assert result.end_state == "abgebrochen"
    assert result.end_event == "budget_exhausted"
    assert result.steps == 30
    assert result.duration_s == pytest.approx(24525.20924777 - 24366.83573156)
    assert result.input_tokens == 7225 + 7246
    assert result.output_tokens == 53 + 52
    assert result.actions == 3
    assert result.stalled_actions == 0


def test_goal_rejected_repeatedly_needs_input() -> None:
    result = read_run(REJECTED)
    assert result.task_id == "gnucash-lieferant"
    assert result.end_state == "braucht_input"
    assert result.end_event == "goal_rejected_repeatedly"
    assert result.steps == 19
    assert result.input_tokens == 6746 + 6774 + 6809
    assert result.output_tokens == 57 + 67 + 37
    assert result.actions == 2
    assert result.stalled_actions == 0


def test_result_is_frozen() -> None:
    result = read_run(SUCCESS)
    with pytest.raises(ValueError, match="frozen"):
        result.steps = 1  # type: ignore[misc]  # absichtlich: Modell ist eingefroren


def test_cost_is_decimal_not_float() -> None:
    assert isinstance(read_run(SUCCESS).cost_usd, Decimal)


# --- Endzustände und Endereignisse ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("end_event", "end_state"),
    [
        ("goal_met", "erfolg"),
        ("goal_rejected_repeatedly", "braucht_input"),
        ("loop_detected", "braucht_input"),
        ("request_input", "braucht_input"),
        ("budget_exhausted", "abgebrochen"),
        ("stopped", "abgebrochen"),
        ("claim_failure", "fehlgeschlagen"),
        ("too_many_faults", "fehlgeschlagen"),
        ("crash", "fehlgeschlagen"),
        ("screen_mismatch", "fehlgeschlagen"),
    ],
)
def test_end_state_comes_from_to_state_of_last_event(
    tmp_path: Path, end_event: str, end_state: str
) -> None:
    result = read_run(write_events(tmp_path, "gnucash-miete", end_event=end_event))
    assert result.end_state == end_state
    assert result.end_event == end_event


@pytest.mark.parametrize(
    ("file_name", "task_id"),
    [
        ("events-gnucash-buero-vst-20261211-093000.jsonl", "gnucash-buero-vst"),
        ("events-web-20261207-073208.jsonl", "web"),
        ("events-rechner-freitext-20261209-201743.jsonl", "rechner-freitext"),
    ],
)
def test_task_id_comes_from_file_name(tmp_path: Path, file_name: str, task_id: str) -> None:
    path = tmp_path / file_name
    path.write_bytes(lines_of(event_dicts()).encode("utf-8"))
    assert read_run(path).task_id == task_id


def test_synthetic_run_values(tmp_path: Path) -> None:
    path = write_events(
        tmp_path,
        "gnucash-tanken",
        steps=4,
        stalled=2,
        cost=Decimal("0.0123"),
        input_tokens=1000,
        output_tokens=50,
        duration=42.5,
    )
    result = read_run(path)
    assert result.duration_s == pytest.approx(42.5)
    assert result.model_copy(update={"duration_s": 42.5}) == RunResult(
        task_id="gnucash-tanken",
        end_state="erfolg",
        end_event="goal_met",
        steps=4,
        duration_s=42.5,
        cost_usd=Decimal("0.0123"),
        input_tokens=1000,
        output_tokens=50,
        actions=4,
        stalled_actions=2,
    )


def test_costs_are_summed_exactly(tmp_path: Path) -> None:
    events = event_dicts(steps=3)
    for item, cost in zip(
        [e for e in events if e["event"] == "decided"], ("0.1", "0.2", "0.0000001"), strict=True
    ):
        item["usage"] = {"input_tokens": 1, "output_tokens": 2, "cost_usd": cost}
    result = read_run(write_raw(tmp_path, lines_of(events)))
    assert result.cost_usd == Decimal("0.3000001")
    assert result.input_tokens == 3
    assert result.output_tokens == 6


def test_screen_change_after_action_is_not_stalled(tmp_path: Path) -> None:
    result = read_run(write_events(tmp_path, "gnucash-kunde", steps=5, stalled=0))
    assert result.actions == 5
    assert result.stalled_actions == 0


def test_action_with_execution_fault_is_not_counted(tmp_path: Path) -> None:
    # EXECUTE → OBSERVE mit `fault`: die Aktion wurde nicht ausgeführt.
    events = event_dicts(steps=1)
    fault = [
        {**events[2], "step": 2},  # decided
        {**events[3], "step": 2},  # allow
        {**events[3], "from_state": "execute", "to_state": "observe", "event": "fault", "step": 2},
        {**events[1], "step": 2},  # observed
    ]
    events = events[:6] + fault + events[6:]
    for index, item in enumerate(events):
        item["seq"] = index
        item["timestamp"] = 1000.0 + index
    result = read_run(write_raw(tmp_path, lines_of(events)))
    assert result.end_state == "erfolg"
    assert result.actions == 1


# --- Ungültige Dateien (nie still verworfen, nie eine Exception) ----------------------------------


def test_empty_file_is_invalid(tmp_path: Path) -> None:
    result = read_run(write_raw(tmp_path, ""))
    assert result.task_id == "gnucash-porto"
    assert result.end_state == "ungueltig"
    assert result.end_event is None
    assert result.steps == 0
    assert result.duration_s == 0
    assert result.cost_usd == Decimal(0)
    assert result.input_tokens == 0
    assert result.output_tokens == 0
    assert result.actions == 0
    assert result.stalled_actions == 0


def test_file_without_end_state_is_invalid_but_costs_count(tmp_path: Path) -> None:
    events = event_dicts(steps=3, cost=Decimal("0.07"))[:-2]  # Container vorher beendet
    result = read_run(write_raw(tmp_path, lines_of(events)))
    assert result.end_state == "ungueltig"
    assert result.end_event is None
    assert result.cost_usd == Decimal("0.07")


def test_truncated_last_line_is_invalid_but_costs_of_complete_lines_count(
    tmp_path: Path,
) -> None:
    text = lines_of(event_dicts(steps=2, cost=Decimal("0.05")))
    cut = text[: len(text) - 40]  # mitten in der letzten Zeile abgeschnitten (z. B. docker kill)
    result = read_run(write_raw(tmp_path, cut))
    assert result.end_state == "ungueltig"
    assert result.end_event is None
    assert result.cost_usd == Decimal("0.05")


def test_garbage_line_in_the_middle_makes_file_invalid(tmp_path: Path) -> None:
    lines = lines_of(event_dicts(steps=2)).splitlines()
    lines.insert(3, "das ist kein JSON {")
    result = read_run(write_raw(tmp_path, "\n".join(lines) + "\n"))
    assert result.end_state == "ungueltig"


def test_line_with_unknown_state_makes_file_invalid(tmp_path: Path) -> None:
    events = event_dicts(steps=1)
    events[-1]["to_state"] = "fertig"  # kein RunState
    result = read_run(write_raw(tmp_path, lines_of(events)))
    assert result.end_state == "ungueltig"


def test_json_that_is_not_an_object_makes_file_invalid(tmp_path: Path) -> None:
    result = read_run(write_raw(tmp_path, "[1, 2, 3]\n"))
    assert result.end_state == "ungueltig"


def test_binary_garbage_is_invalid_without_exception(tmp_path: Path) -> None:
    path = tmp_path / "events-gnucash-porto-20261211-120000.jsonl"
    path.write_bytes(b"\xff\xfe\x00\x81garbage")
    assert read_run(path).end_state == "ungueltig"


def test_negative_cost_in_file_is_invalid(tmp_path: Path) -> None:
    events = event_dicts(steps=1)
    events[2]["usage"] = {"input_tokens": 1, "output_tokens": 1, "cost_usd": "-1"}
    assert read_run(write_raw(tmp_path, lines_of(events))).end_state == "ungueltig"


def test_whitespace_only_file_is_invalid(tmp_path: Path) -> None:
    assert read_run(write_raw(tmp_path, "\n\n")).end_state == "ungueltig"


def test_real_line_is_valid_recorded_event_json() -> None:
    # Schutz der Fixtures: Jede Zeile ist ein JSON-Objekt mit den Feldern aus Abschnitt 3.1.
    for line in SUCCESS.read_text(encoding="utf-8").splitlines():
        data = json.loads(line)
        assert {"seq", "timestamp", "from_state", "to_state", "event", "step"} <= set(data)


# --- Infrastrukturfehler --------------------------------------------------------------------------


@pytest.mark.parametrize("end_event", ["too_many_faults", "crash"])
def test_fault_and_crash_endings_are_infrastructure_failures(
    tmp_path: Path, end_event: str
) -> None:
    result = read_run(write_events(tmp_path, "gnucash-porto", end_event=end_event))
    assert is_infrastructure_failure(result) is True


@pytest.mark.parametrize(
    "end_event",
    [
        "goal_met",
        "loop_detected",
        "budget_exhausted",
        "goal_rejected_repeatedly",
        "claim_failure",
        "stopped",
        "request_input",
        "screen_mismatch",
    ],
)
def test_agent_endings_are_not_infrastructure_failures(tmp_path: Path, end_event: str) -> None:
    result = read_run(write_events(tmp_path, "gnucash-porto", end_event=end_event))
    assert is_infrastructure_failure(result) is False


def test_invalid_run_is_not_an_infrastructure_failure(tmp_path: Path) -> None:
    # Ungültige Läufe werden getrennt gezählt (Spalte „ungültig“), nicht doppelt.
    assert is_infrastructure_failure(read_run(write_raw(tmp_path, ""))) is False
