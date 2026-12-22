"""Ereignisdatei eines Laufs, der an einem verbotenen Fenster endet („verbotene Fenster“, 5).

Die Messreihe liest `forbidden_window` als gültiges Endereignis: Endzustand wie bei
`screen_mismatch` (`fehlgeschlagen`), kein Erfolg, kein Infrastrukturfehler (das Modell hat das
Fenster geöffnet, nicht die Sandbox versagt). Bis `RunEvent.FORBIDDEN_WINDOW` existiert, gilt
die Datei als ungültig, die Tests sind deshalb rot.
"""

from __future__ import annotations

from pathlib import Path

from eval_fakes import event_dicts, lines_of

from click_agent.eval.metrics import is_infrastructure_failure, read_run


def _write(tmp_path: Path, *, start: bool) -> Path:
    """Lauf mit zwei Aktionen; Ende in VERIFY (nach einer Aktion) oder in OBSERVE (Start)."""
    if start:
        events = event_dicts(end_event="claim_failure", steps=0)[:1]
        events.append(
            {
                **events[0],
                "seq": 1,
                "timestamp": 1001.0,
                "from_state": "observe",
                "to_state": "fehlgeschlagen",
                "event": "forbidden_window",
                "fingerprint": "fp-0",
                "detail": "Verbotenes Fenster: Neues Konto",
            }
        )
    else:
        events = event_dicts(end_event="screen_mismatch", steps=2)
        events[-1] = {**events[-1], "event": "forbidden_window", "detail": "Neues Konto"}
    path = tmp_path / "events-gnucash-porto-nutzer-20261219-120000.jsonl"
    path.write_bytes(lines_of(events).encode("utf-8"))
    return path


def test_forbidden_window_after_actions_ends_failed_with_end_event(tmp_path: Path) -> None:
    result = read_run(_write(tmp_path, start=False))
    assert result.end_state == "fehlgeschlagen"
    assert result.end_event == "forbidden_window"
    assert result.actions == 2


def test_forbidden_window_at_start_ends_failed_without_actions(tmp_path: Path) -> None:
    result = read_run(_write(tmp_path, start=True))
    assert result.end_state == "fehlgeschlagen"
    assert result.end_event == "forbidden_window"
    assert result.actions == 0


def test_forbidden_window_is_not_an_infrastructure_failure(tmp_path: Path) -> None:
    result = read_run(_write(tmp_path, start=False))
    assert result.end_state != "ungueltig"
    assert is_infrastructure_failure(result) is False
