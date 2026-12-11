"""Hilfen für die Tests der Messreihe: Ereignisdateien, Aufgabendateien, Fake-Docker.

Die Ereignisdateien haben das Format von `RecordedEvent` (docs/SPEC-MESSREIHE.md, 3.1):
Der `executed`-Eintrag trägt den Fingerabdruck vor der Aktion, der Eintrag, der VERIFY
verlässt, den danach.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

# Endereignis → (Zustand vorher, Endzustand) laut Übergangstabelle (docs/SPEC-LAUFKERN.md, 8).
END_TRANSITIONS: dict[str, tuple[str, str]] = {
    "goal_met": ("goal_check", "erfolg"),
    "goal_rejected_repeatedly": ("goal_check", "braucht_input"),
    "loop_detected": ("verify", "braucht_input"),
    "request_input": ("decide", "braucht_input"),
    "budget_exhausted": ("verify", "abgebrochen"),
    "stopped": ("decide", "abgebrochen"),
    "claim_failure": ("decide", "fehlgeschlagen"),
    "too_many_faults": ("decide", "fehlgeschlagen"),
    "crash": ("decide", "fehlgeschlagen"),
    "screen_mismatch": ("verify", "fehlgeschlagen"),
}

TIMESTAMP = "20261211-120000"


def _event(
    seq: int,
    timestamp: float,
    from_state: str,
    to_state: str,
    event: str,
    step: int,
    *,
    fingerprint: str | None = None,
    usage: dict[str, object] | None = None,
) -> dict[str, object]:
    return {
        "seq": seq,
        "timestamp": timestamp,
        "from_state": from_state,
        "to_state": to_state,
        "event": event,
        "step": step,
        "action": None,
        "fingerprint": fingerprint,
        "usage": usage,
        "detail": "",
        "rationale": "",
    }


def event_dicts(
    *,
    end_event: str = "goal_met",
    steps: int = 3,
    stalled: int = 0,
    cost: Decimal = Decimal(0),
    input_tokens: int = 0,
    output_tokens: int = 0,
    duration: float = 10.0,
    start: float = 1000.0,
) -> list[dict[str, object]]:
    """Ein vollständiger Lauf mit `steps` ausgeführten Aktionen, davon die ersten `stalled`
    ohne Bildschirmänderung. Kosten und Tokens stehen gesamt auf der ersten Entscheidung."""
    events: list[dict[str, object]] = [
        _event(0, 0.0, "init", "observe", "start", 0),
        _event(1, 0.0, "observe", "decide", "observed", 0, fingerprint="fp-0"),
    ]
    fingerprint = "fp-0"
    for step in range(1, steps + 1):
        usage: dict[str, object] = {
            "input_tokens": input_tokens if step == 1 else 0,
            "output_tokens": output_tokens if step == 1 else 0,
            "cost_usd": str(cost) if step == 1 else "0",
        }
        events.append(
            _event(
                0, 0.0, "decide", "policy", "decided", step, fingerprint=fingerprint, usage=usage
            )
        )
        events.append(_event(0, 0.0, "policy", "execute", "allow", step, fingerprint=fingerprint))
        events.append(
            _event(0, 0.0, "execute", "verify", "executed", step, fingerprint=fingerprint)
        )
        after = fingerprint if step <= stalled else f"fp-{step}"
        last_step = step == steps
        if last_step and END_TRANSITIONS[end_event][0] == "verify":
            break  # das Endereignis verlässt VERIFY selbst (mit dem Fingerabdruck danach)
        events.append(_event(0, 0.0, "verify", "decide", "verified", step, fingerprint=after))
        fingerprint = after
    from_state, to_state = END_TRANSITIONS[end_event]
    if steps == 0 and from_state == "verify":
        msg = "Ein Endereignis aus VERIFY braucht mindestens einen Schritt."
        raise ValueError(msg)
    if from_state == "verify":
        after = fingerprint if steps <= stalled else f"fp-{steps}"
        events.append(_event(0, 0.0, "verify", to_state, end_event, steps, fingerprint=after))
    elif from_state == "goal_check":
        events.append(
            _event(0, 0.0, "decide", "goal_check", "claim_success", steps, fingerprint=fingerprint)
        )
        events.append(
            _event(0, 0.0, "goal_check", to_state, end_event, steps, fingerprint=fingerprint)
        )
    else:
        events.append(_event(0, 0.0, "decide", to_state, end_event, steps, fingerprint=fingerprint))
    last = len(events) - 1
    for index, item in enumerate(events):
        item["seq"] = index
        item["timestamp"] = start + duration * index / last
    return events


def lines_of(events: Sequence[dict[str, object]]) -> str:
    return "".join(json.dumps(item, ensure_ascii=False) + "\n" for item in events)


def write_events(
    directory: Path, task_id: str, *, timestamp: str = TIMESTAMP, **kwargs: object
) -> Path:
    """Schreibt eine Ereignisdatei `events-<task>-<timestamp>.jsonl` nach `directory`."""
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"events-{task_id}-{timestamp}.jsonl"
    events = event_dicts(**kwargs)  # type: ignore[arg-type]  # Testhilfe reicht Schlüsselwörter durch
    path.write_bytes(lines_of(events).encode("utf-8"))
    return path


def task_data(
    task_id: str,
    *,
    max_cost_usd: str = "0.30",
    max_seconds: float = 300.0,
    startup_seconds: float = 10.0,
) -> dict[str, object]:
    return {
        "title": f"GnuCash: {task_id}",
        "task": {
            "id": task_id,
            "goal": f"Aufgabe {task_id}",
            "screen": {"width": 1280, "height": 800},
            "allowed_kinds": ["click", "type_text", "key", "wait"],
            "confirm_rules": [],
        },
        "goal": {
            "kind": "sqlite",
            "path": f"/out/gnucash/{task_id}.gnucash",
            "checks": [{"query": "SELECT 1", "equals": "1"}],
        },
        "launch": ["/app/sandbox/gnucash/start.sh", task_id],
        "startup_seconds": startup_seconds,
        "budget": {"max_steps": 30, "max_cost_usd": max_cost_usd, "max_seconds": max_seconds},
    }


def write_task(tasks_dir: Path, task_id: str, **kwargs: object) -> None:
    tasks_dir.mkdir(parents=True, exist_ok=True)
    data = task_data(task_id, **kwargs)  # type: ignore[arg-type]  # Testhilfe reicht Schlüsselwörter durch
    (tasks_dir / f"{task_id}.json").write_text(json.dumps(data), encoding="utf-8")


@dataclass(frozen=True)
class Outcome:
    """Was der Fake-Container in das gemountete `/out` schreibt."""

    end_event: str = "goal_met"
    cost: Decimal = Decimal("0.10")
    timeout: bool = False
    write_events: bool = True
    partial: bool = False  # Container beendet, bevor das Endereignis geschrieben ist
    steps: int = 3


@dataclass
class Call:
    argv: tuple[str, ...]
    timeout_s: float
    model: str
    task_id: str
    run_dir: Path


def _value_after(argv: Sequence[str], flag: str) -> str | None:
    for index, item in enumerate(argv[:-1]):
        if item == flag:
            return argv[index + 1]
    return None


def mounted_out(argv: Sequence[str]) -> Path:
    """Host-Pfad des Mounts nach `/out` (Wert hinter `-v`, endet auf `:/out`)."""
    for index, item in enumerate(argv[:-1]):
        if item == "-v" and argv[index + 1].endswith(":/out"):
            return Path(argv[index + 1].removesuffix(":/out"))
    msg = f"Kein Mount nach /out in {list(argv)}"
    raise AssertionError(msg)


def model_of(argv: Sequence[str]) -> str:
    for index, item in enumerate(argv[:-1]):
        if item == "-e" and argv[index + 1].startswith("CLICK_AGENT_MODEL="):
            return argv[index + 1].removeprefix("CLICK_AGENT_MODEL=")
    msg = f"CLICK_AGENT_MODEL fehlt in {list(argv)}"
    raise AssertionError(msg)


@dataclass
class FakeDocker:
    """Simuliert `docker run`: schreibt je nach `outcomes` eine Ereignisdatei in den Mount.

    Schlüssel von `outcomes`: (Modell, Aufgabe, Wiederholung); sonst gilt `default`.
    `timestamp` steht im Dateinamen; ein späterer Versuch braucht einen größeren Wert, damit er
    die neueste Datei ist und die alte nicht überschreibt.
    """

    outcomes: dict[tuple[str, str, int], Outcome] = field(default_factory=dict)
    default: Outcome = field(default_factory=Outcome)
    calls: list[Call] = field(default_factory=list)
    killed: list[str] = field(default_factory=list)
    timestamp: str = TIMESTAMP

    def run(self, argv: Sequence[str], *, timeout_s: float) -> int | None:
        run_dir = mounted_out(argv)
        model = model_of(argv)
        task_id = argv[-1]
        repeat = int(run_dir.name.removeprefix("lauf-"))
        self.calls.append(Call(tuple(argv), timeout_s, model, task_id, run_dir))
        outcome = self.outcomes.get((model, task_id, repeat), self.default)
        if outcome.write_events:
            events = event_dicts(
                end_event=outcome.end_event, cost=outcome.cost, steps=outcome.steps
            )
            if outcome.partial:
                events = events[:-1]
            run_dir.mkdir(parents=True, exist_ok=True)
            path = run_dir / f"events-{task_id}-{self.timestamp}.jsonl"
            path.write_bytes(lines_of(events).encode("utf-8"))
        if outcome.timeout:
            return None
        return 0

    def kill(self, container_name: str) -> None:
        self.killed.append(container_name)

    def container_name(self, call: Call) -> str | None:
        return _value_after(call.argv, "--name")
