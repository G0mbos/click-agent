"""Bausteine für die Tests der Demo-Oberfläche (docs/SPEC-DEMO-UI.md, Abschnitte 4 bis 8).

Name `ui_fakes` statt `fakes`: Die Testverzeichnisse haben kein `__init__.py`, ein zweites
`fakes.py` würde mit `tests/core/fakes.py` kollidieren.

Keine Domänenobjekte auf Modulebene, nur Funktionen und Klassen. Jede Wartestelle hat ein Timeout,
damit ein Fehler im Code nie einen hängenden Testlauf erzeugt.
"""

from __future__ import annotations

import queue
import threading
import time
from collections.abc import Callable, Sequence
from decimal import Decimal
from pathlib import Path

from click_agent.cli import TaskFile
from click_agent.core.protocols import RecordedEvent, Usage
from click_agent.core.runner import EndCause, RunResult
from click_agent.core.state_machine import RunEvent, RunState
from click_agent.domain.actions import Action, Click, Point
from click_agent.ui.plan import RunPlan, StartRequest, build_run_plan
from click_agent.ui.session import RunnerHooks, RunSession, Subscription

WAIT = 5.0  # Sekunden, längste Wartezeit eines Tests auf ein Ereignis

EDITOR_GOAL = "Schreibe den Text Hallo BDS421 und speichere die Datei als /out/notiz.txt."
WEB_GOAL = "Fülle das Bestellformular aus und sende es ab."
RECHNER_GOAL = "Berechne im Taschenrechner 127 * 48 - 1234."


def clipboard_goal_data(
    window_class: str = "galculator", equals: str = "4862"
) -> dict[str, object]:
    """Zwischenablage-Ziel wie in docs/SPEC-RECHNER.md, Abschnitt 2."""
    return {"kind": "clipboard", "window_class": window_class, "equals": equals}


def dom_goal_data() -> dict[str, object]:
    """DOM-Ziel wie in docs/SPEC-WEB-DOM.md, Abschnitte 2 und 5."""
    return {
        "kind": "dom",
        "cdp_url": "http://127.0.0.1:9222",
        "heading": "Danke für Ihre Bestellung",
        "lines": ["name: Max Muster", "menge: 2"],
    }


# --- Vorlagen ------------------------------------------------------------------------------------


def template_data(
    *,
    task_id: str = "editor",
    goal: str = EDITOR_GOAL,
    goal_path: str = "/out/notiz.txt",
    max_steps: int = 25,
    max_seconds: float = 240,
    title: str | None = "Mousepad",
    goal_spec: dict[str, object] | None = None,
) -> dict[str, object]:
    """`goal_spec` ersetzt das Ziel ganz (z. B. `clipboard_goal_data()`); sonst Datei-Ziel."""
    data: dict[str, object] = {
        "task": {
            "id": task_id,
            "goal": goal,
            "screen": {"width": 1280, "height": 800},
            "allowed_kinds": ["click", "scroll", "type_text", "key", "wait"],
            "confirm_rules": [{"keys": ["enter"]}],
        },
        "goal": goal_spec
        if goal_spec is not None
        else {"path": goal_path, "contains": ["Hallo BDS421"]},
        "launch": ["mousepad", "--disable-server"],
        "startup_seconds": 7,
        "budget": {"max_steps": max_steps, "max_cost_usd": "0.30", "max_seconds": max_seconds},
    }
    if title is not None:
        data["title"] = title
    return data


def template(
    *,
    task_id: str = "editor",
    goal: str = EDITOR_GOAL,
    goal_path: str = "/out/notiz.txt",
    max_steps: int = 25,
    max_seconds: float = 240,
    title: str | None = "Mousepad",
    goal_spec: dict[str, object] | None = None,
) -> TaskFile:
    return TaskFile.model_validate(
        template_data(
            task_id=task_id,
            goal=goal,
            goal_path=goal_path,
            max_steps=max_steps,
            max_seconds=max_seconds,
            title=title,
            goal_spec=goal_spec,
        )
    )


def clipboard_template(goal: str = RECHNER_GOAL, task_id: str = "rechner") -> TaskFile:
    """Vorlage mit Zwischenablage-Ziel (docs/SPEC-RECHNER.md, Abschnitte 2 und 4)."""
    return template(task_id=task_id, goal=goal, title=None, goal_spec=clipboard_goal_data())


def dom_template(goal: str = WEB_GOAL, task_id: str = "web") -> TaskFile:
    """Vorlage mit DOM-Ziel (docs/SPEC-WEB-DOM.md, Abschnitte 2 und 4)."""
    return template(task_id=task_id, goal=goal, title=None, goal_spec=dom_goal_data())


def templates() -> dict[str, TaskFile]:
    return {
        "editor": template(),
        "web": template(task_id="web", goal=WEB_GOAL, goal_path="/out/bestellung.txt", title=None),
    }


def start_request(
    goal: str = EDITOR_GOAL, template_name: str = "editor", cost: str = "0.10"
) -> StartRequest:
    return StartRequest.model_validate(
        {"template": template_name, "goal": goal, "max_cost_usd": cost}
    )


def plan(goal: str = EDITOR_GOAL, cost: str = "0.10") -> RunPlan:
    return build_run_plan(template(), "editor", start_request(goal, cost=cost))


# --- Laufkern-Daten ------------------------------------------------------------------------------


def click_action(x: int = 640, y: int = 400) -> Click:
    return Click(point=Point(x=x, y=y))


def recorded(
    seq: int,
    from_state: RunState,
    event: RunEvent,
    to_state: RunState,
    *,
    step: int = 1,
    action: Action | None = None,
    usage: Usage | None = None,
    detail: str = "",
    rationale: str = "",
) -> RecordedEvent:
    return RecordedEvent(
        seq=seq,
        timestamp=1000.0 + seq,
        from_state=from_state,
        to_state=to_state,
        event=event,
        step=step,
        action=action,
        usage=usage,
        detail=detail,
        rationale=rationale,
    )


def usage(input_tokens: int, output_tokens: int, cost: str) -> Usage:
    return Usage(input_tokens=input_tokens, output_tokens=output_tokens, cost_usd=Decimal(cost))


def result(
    state: RunState = RunState.ERFOLG,
    cause: EndCause = EndCause.GOAL_MET,
    reason: str = "Das Ziel ist erreicht.",
    steps: int = 1,
    total: Usage | None = None,
) -> RunResult:
    return RunResult(
        state=state,
        cause=cause,
        reason=reason,
        steps=steps,
        usage=total if total is not None else Usage(),
        question=None,
        history=(),
    )


# --- Uhr ----------------------------------------------------------------------------------------


class FakeClock:
    """Erfüllt `Clock` (`now()`) und ist zugleich aufrufbar, weil die Spezifikation die Form offen
    lässt (Abschnitt 6.1, `RunSession(runner_factory, clock)`)."""

    def __init__(self) -> None:
        self.current = 1000.0

    def now(self) -> float:
        self.current += 0.001
        return self.current

    def __call__(self) -> float:
        return self.now()


# --- Fake-runner_factory --------------------------------------------------------------------------


type Script = Callable[[RunnerHooks], RunResult]


class FakeRunnerFactory:
    """Führt pro Aufruf ein Skript mit den Hooks aus; merkt sich Pläne, Hooks und Antworten."""

    def __init__(self, script: Script | None = None) -> None:
        self.script: Script = script if script is not None else (lambda hooks: result())
        self.plans: list[RunPlan] = []
        self.hooks: list[RunnerHooks] = []
        self.started = threading.Event()

    def __call__(self, run_plan: RunPlan, hooks: RunnerHooks) -> RunResult:
        self.plans.append(run_plan)
        self.hooks.append(hooks)
        self.started.set()
        return self.script(hooks)


def emit(events: Sequence[RecordedEvent], end: RunResult | None = None) -> Script:
    def script(hooks: RunnerHooks) -> RunResult:
        for event in events:
            hooks.recorder.append(event)
        return end if end is not None else result()

    return script


def blocking(release: threading.Event) -> Script:
    """Läuft, bis `release` gesetzt ist (höchstens `WAIT` Sekunden)."""

    def script(hooks: RunnerHooks) -> RunResult:
        release.wait(WAIT)
        return result()

    return script


def wait_for_stop(seen: list[bool]) -> Script:
    """Pollt `stop_requested`, bis es `True` liefert; das Ergebnis landet in `seen`."""

    def script(hooks: RunnerHooks) -> RunResult:
        deadline = time.monotonic() + WAIT
        while time.monotonic() < deadline:
            if hooks.stop_requested():
                seen.append(True)
                return result(RunState.ABGEBROCHEN, EndCause.STOPPED_BY_HUMAN, "Vom Menschen.")
            time.sleep(0.01)
        seen.append(False)
        return result(RunState.FEHLGESCHLAGEN, EndCause.CRASH, "kein Stopp")

    return script


def confirming(
    answers: list[bool], *, after: Callable[[RunnerHooks], None] | None = None
) -> Script:
    """Fragt einmal beim Menschen nach; die Antwort landet in `answers`."""

    def script(hooks: RunnerHooks) -> RunResult:
        answers.append(hooks.human.confirm(click_action(), "Region Absenden"))
        if after is not None:
            after(hooks)
        return result()

    return script


def session(
    script: Script | None = None, *, confirm_timeout: float | None = None
) -> tuple[RunSession, FakeRunnerFactory]:
    """`confirm_timeout`: Annahme des test-writer (Spezifikation 6.3 nennt nur „über den
    Konstruktor einstellbar“), siehe offene Fragen im Bericht."""
    factory = FakeRunnerFactory(script)
    if confirm_timeout is None:
        return RunSession(factory, FakeClock()), factory
    return RunSession(factory, FakeClock(), confirm_timeout=confirm_timeout), factory


# --- Warteschlange lesen ------------------------------------------------------------------------


def next_event(sub: Subscription, timeout: float = WAIT) -> dict[str, object]:
    event = sub.get(timeout)
    assert isinstance(event, dict), f"kein Ereignis innerhalb von {timeout} s"
    return event


def until(sub: Subscription, event_type: str, timeout: float = WAIT) -> list[dict[str, object]]:
    """Liest Ereignisse bis einschließlich des ersten vom Typ `event_type`."""
    seen: list[dict[str, object]] = []
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        event = next_event(sub, max(0.01, deadline - time.monotonic()))
        seen.append(event)
        if event.get("type") == event_type:
            return seen
    raise AssertionError(f"kein Ereignis vom Typ {event_type}: {[e.get('type') for e in seen]}")


def drain(sub: Subscription, timeout: float = 0.3) -> list[dict[str, object]]:
    """Liest, bis `timeout` Sekunden nichts mehr kommt (leere Warteschlange: `None` oder Empty)."""
    seen: list[dict[str, object]] = []
    while True:
        try:
            event = sub.get(timeout)
        except queue.Empty:
            return seen
        if event is None:
            return seen
        assert isinstance(event, dict)
        seen.append(event)


def start_and_finish(run_session: RunSession, run_plan: RunPlan) -> list[dict[str, object]]:
    sub = run_session.subscribe()
    try:
        run_session.start(run_plan)
        return until(sub, "end")
    finally:
        run_session.unsubscribe(sub)


def repo_root() -> Path:
    return Path(__file__).resolve().parent.parent.parent
