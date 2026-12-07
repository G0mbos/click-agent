"""Sitzung der Demo-Oberfläche (Spezifikation: docs/SPEC-DEMO-UI.md, Abschnitt 6 und 13).

Kennt kein asyncio und kein Netzwerk: Ein Lauf läuft in einem Daemon-Thread, Ereignisse gehen
an thread-sichere Warteschlangen. Der Server liest sie über `Subscription.get`.
"""

from __future__ import annotations

import queue
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from click_agent.cli import FileGoal
from click_agent.core.protocols import Clock, HumanGate, RecordedEvent, Recorder, Usage
from click_agent.core.runner import EndCause, RunResult
from click_agent.core.state_machine import RunState
from click_agent.domain.actions import ExecutableAction
from click_agent.ui.events import end_event, short_action, to_ui_event
from click_agent.ui.plan import RunPlan

type UiEvent = dict[str, object]
type ConfirmBy = Literal["human", "stop", "timeout"]

DEFAULT_CONFIRM_TIMEOUT = 120.0


class SessionBusy(Exception):  # noqa: N818  (Name laut Spezifikation)
    """Es läuft schon ein Lauf."""


class Subscription:
    """Thread-sichere Warteschlange eines Abonnenten."""

    def __init__(self) -> None:
        self._queue: queue.Queue[UiEvent] = queue.Queue()

    def put(self, event: UiEvent) -> None:
        self._queue.put(event)

    def get(self, timeout: float | None = None) -> UiEvent:
        """Nächstes Ereignis; wirft `queue.Empty`, wenn in `timeout` Sekunden keines kommt."""
        return self._queue.get(timeout=timeout)


class _Pending:
    def __init__(self, request_id: int, *, free_text: bool = False) -> None:
        self.request_id = request_id
        self.free_text = free_text  # True: Rückfrage per `ask`, sonst `confirm`
        self.text: str | None = None
        self.resolved = threading.Event()
        self.approved = False
        self.by: ConfirmBy = "timeout"


class WebHumanGate:
    """Rückfrage über die Webseite: wartet auf Antwort, Stopp oder Timeout (fail closed)."""

    def __init__(
        self,
        publish: Callable[[UiEvent], None],
        stop_flag: threading.Event,
        timeout: float = DEFAULT_CONFIRM_TIMEOUT,
    ) -> None:
        self._publish = publish
        self._stop_flag = stop_flag
        self._timeout = timeout
        self._lock = threading.Lock()
        self._next_id = 1
        self._pending: _Pending | None = None

    def confirm(self, action: ExecutableAction, reason: str) -> bool:
        with self._lock:
            pending = _Pending(self._next_id)
            self._next_id += 1
            self._pending = pending
        self._publish(
            {
                "type": "confirm_request",
                "request_id": pending.request_id,
                "action": short_action(action),
                "reason": reason,
            }
        )
        if self._stop_flag.is_set():  # Der Stopp kam schon vor der Rückfrage.
            self._resolve(pending, approved=False, by="stop")
        pending.resolved.wait(self._timeout)
        self._resolve(pending, approved=False, by="timeout")  # wirkt nur, wenn noch offen
        self._publish(
            {
                "type": "confirm_done",
                "request_id": pending.request_id,
                "approved": pending.approved,
                "by": pending.by,
            }
        )
        return pending.approved

    def _resolve(
        self, pending: _Pending, *, approved: bool, by: ConfirmBy, text: str | None = None
    ) -> bool:
        """Beantwortet die Rückfrage genau einmal; `False`, wenn sie schon beantwortet war."""
        with self._lock:
            if pending.resolved.is_set():
                return False
            pending.approved = approved
            pending.text = text
            pending.by = by
            pending.resolved.set()
            if self._pending is pending:
                self._pending = None
            return True

    def answer(self, request_id: int, approved: bool) -> bool:
        with self._lock:
            pending = self._pending
        if pending is None or pending.free_text or pending.request_id != request_id:
            return False
        return self._resolve(pending, approved=approved, by="human")

    def ask(self, question: str) -> str | None:
        """Freitext-Rückfrage wie `confirm` (docs/SPEC-RUECKFRAGE.md, Abschnitt 1)."""
        with self._lock:
            pending = _Pending(self._next_id, free_text=True)
            self._next_id += 1
            self._pending = pending
        self._publish(
            {"type": "input_request", "request_id": pending.request_id, "question": question}
        )
        if self._stop_flag.is_set():  # Der Stopp kam schon vor der Rückfrage.
            self._resolve(pending, approved=False, by="stop")
        pending.resolved.wait(self._timeout)
        self._resolve(pending, approved=False, by="timeout")  # wirkt nur, wenn noch offen
        self._publish(
            {
                "type": "input_done",
                "request_id": pending.request_id,
                "answered": pending.text is not None,
            }
        )
        return pending.text

    def answer_text(self, request_id: int, text: str) -> bool:
        """Antwort auf eine offene `ask`-Rückfrage; `False`, wenn keine passende offen ist."""
        with self._lock:
            pending = self._pending
        if pending is None or not pending.free_text or pending.request_id != request_id:
            return False
        return self._resolve(pending, approved=True, by="human", text=text)

    def cancel(self) -> None:
        """Stopp: Eine wartende Rückfrage wird mit `False` beantwortet."""
        with self._lock:
            pending = self._pending
        if pending is not None:
            self._resolve(pending, approved=False, by="stop")


@dataclass(frozen=True)
class RunnerHooks:
    """Was die Sitzung dem Lauf mitgibt: Aufzeichnung, Rückfrage und Stopp-Flag."""

    recorder: Recorder
    human: HumanGate
    stop_requested: Callable[[], bool]


type RunnerFactory = Callable[[RunPlan, RunnerHooks], RunResult]


class _SessionRecorder:
    def __init__(self, session: RunSession) -> None:
        self._session = session

    def append(self, event: RecordedEvent) -> None:
        self._session.record(event)


class RunSession:
    """Ein Lauf zur Zeit. `clock` ist Teil der Schnittstelle (Spezifikation 6.1) und für
    spätere Zeitstempel vorgesehen; die Sitzung braucht sie bisher nicht."""

    def __init__(
        self,
        runner_factory: RunnerFactory,
        clock: Clock,
        *,
        confirm_timeout: float = DEFAULT_CONFIRM_TIMEOUT,
    ) -> None:
        self._factory = runner_factory
        self._clock = clock
        self._confirm_timeout = confirm_timeout
        self._lock = threading.Lock()
        self._running = False
        self._stop_flag = threading.Event()
        self._gate: WebHumanGate | None = None
        self._events: list[UiEvent] = []
        self._subscribers: list[Subscription] = []
        self._totals = Usage()
        self._steps = 0

    # --- Ereignisse --------------------------------------------------------------------------

    def _publish(self, event: UiEvent) -> None:
        """Nummeriert das Ereignis, merkt es für das Replay und verteilt es (unter dem Lock)."""
        with self._lock:
            self._publish_locked(event)

    def _publish_locked(self, event: UiEvent) -> None:
        numbered: UiEvent = {"id": len(self._events) + 1, **event}
        self._events.append(numbered)
        for subscriber in self._subscribers:
            subscriber.put(numbered)

    def record(self, event: RecordedEvent) -> None:
        """Vom Runner aufgerufen: Summen fortschreiben und das UI-Ereignis veröffentlichen."""
        with self._lock:
            if event.usage is not None:
                self._totals = Usage(
                    input_tokens=self._totals.input_tokens + event.usage.input_tokens,
                    output_tokens=self._totals.output_tokens + event.usage.output_tokens,
                    cost_usd=self._totals.cost_usd + event.usage.cost_usd,
                )
            self._steps = max(self._steps, event.step)
            ui_event = to_ui_event(event, self._totals)
            if ui_event is not None:
                self._publish_locked(ui_event)

    def subscribe(self) -> Subscription:
        """Neue Warteschlange mit allen bisherigen Ereignissen (Replay), danach mit neuen."""
        subscription = Subscription()
        with self._lock:
            for event in self._events:
                subscription.put(event)
            self._subscribers.append(subscription)
        return subscription

    def unsubscribe(self, subscription: Subscription) -> None:
        with self._lock:
            if subscription in self._subscribers:
                self._subscribers.remove(subscription)

    # --- Steuerung ---------------------------------------------------------------------------

    def start(self, plan: RunPlan) -> None:
        with self._lock:
            if self._running:
                raise SessionBusy
            self._running = True
            self._stop_flag = threading.Event()
            self._gate = WebHumanGate(self._publish, self._stop_flag, self._confirm_timeout)
            self._events = []
            self._totals = Usage()
            self._steps = 0
            self._publish_locked(
                {
                    "type": "run_started",
                    "template": plan.template_name,
                    "goal": plan.task.goal,
                    "verified": plan.verified,
                    "max_cost_usd": format(plan.budget.max_cost_usd, "f"),
                    "screen": {
                        "width": plan.task.screen.width,
                        "height": plan.task.screen.height,
                    },
                }
            )
            hooks = RunnerHooks(_SessionRecorder(self), self._gate, self._stop_flag.is_set)
        threading.Thread(target=self._run, args=(plan, hooks), daemon=True).start()

    def _run(self, plan: RunPlan, hooks: RunnerHooks) -> None:
        try:
            if isinstance(plan.goal, FileGoal):
                Path(plan.goal.path).unlink(missing_ok=True)  # kein altes Ergebnis darf zählen
            result = self._factory(plan, hooks)
        # Bewusst breit: Jede Ausnahme beendet den Lauf mit crash; die Meldung nennt nur den
        # Typnamen (kein Inhalt, der einen Schlüssel enthalten könnte).
        except Exception as error:
            result = self._crash_result(f"Unerwarteter Fehler: {type(error).__name__}")
        with self._lock:
            # Erst als beendet markieren, dann `end` senden: Ein Start danach gelingt immer.
            self._running = False
            self._gate = None
            self._publish_locked(end_event(result, plan.verified))

    def _crash_result(self, reason: str) -> RunResult:
        with self._lock:
            return RunResult(
                state=RunState.FEHLGESCHLAGEN,
                cause=EndCause.CRASH,
                reason=reason,
                steps=self._steps,
                usage=self._totals,
                question=None,
                history=(),
            )

    def stop(self) -> None:
        with self._lock:
            if not self._running:
                return
            self._stop_flag.set()
            gate = self._gate
        if gate is not None:
            gate.cancel()

    def answer(self, request_id: int, approved: bool) -> bool:
        with self._lock:
            gate = self._gate
        return gate is not None and gate.answer(request_id, approved)

    def answer_text(self, request_id: int, text: str) -> bool:
        """Freitext-Antwort auf eine offene `ask`-Rückfrage (docs/SPEC-RUECKFRAGE.md, 1)."""
        with self._lock:
            gate = self._gate
        return gate is not None and gate.answer_text(request_id, text)
