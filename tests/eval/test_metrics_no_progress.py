"""Ereignisdateien mit `no_progress` (docs/SPEC-ZYKLUS.md, Abschnitt 7).

`eval` zählt `no_progress` nicht als eigene Metrik; der Lauf bleibt gültig, der Schritt zählt als
ausgeführte Aktion, das Endereignis bleibt das bekannte.
"""

from __future__ import annotations

from pathlib import Path

from eval_fakes import lines_of

from click_agent.eval.metrics import read_run


def _event(
    seq: int, from_state: str, to_state: str, event: str, step: int, fingerprint: str | None
) -> dict[str, object]:
    return {
        "seq": seq,
        "timestamp": 1000.0 + seq,
        "from_state": from_state,
        "to_state": to_state,
        "event": event,
        "step": step,
        "action": None,
        "fingerprint": fingerprint,
        "usage": None,
        "detail": "Bildschirm wie vor 2 Schritten" if event == "no_progress" else "",
    }


def test_run_with_no_progress_is_read_with_known_end_event(tmp_path: Path) -> None:
    rows = [
        ("init", "observe", "start", 0, None),
        ("observe", "decide", "observed", 0, "A"),
        ("decide", "policy", "decided", 1, "A"),
        ("policy", "execute", "allow", 1, "A"),
        ("execute", "verify", "executed", 1, "A"),
        ("verify", "decide", "verified", 1, "B"),
        ("decide", "policy", "decided", 2, "B"),
        ("policy", "execute", "allow", 2, "B"),
        ("execute", "verify", "executed", 2, "B"),
        ("verify", "observe", "no_progress", 2, "A"),
        ("observe", "decide", "observed", 2, "A"),
        ("decide", "goal_check", "claim_success", 3, "A"),
        ("goal_check", "erfolg", "goal_met", 3, "A"),
    ]
    events = [_event(i, *row) for i, row in enumerate(rows)]
    path = tmp_path / "events-gnucash-porto-20261211-120000.jsonl"
    path.write_bytes(lines_of(events).encode("utf-8"))
    result = read_run(path)
    assert result.end_state == "erfolg"
    assert result.end_event == "goal_met"
    assert result.steps == 3
    assert result.actions == 2
    assert result.stalled_actions == 0
