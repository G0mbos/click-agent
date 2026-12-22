"""Runner (Spezifikation: docs/SPEC-LAUFKERN.md, Abschnitt 8)."""

from __future__ import annotations

import contextlib
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, model_validator

from click_agent.core._loop import CycleDetector, LoopDetector
from click_agent.core.budget import BudgetLimit, BudgetLimits, BudgetTracker
from click_agent.core.policy import Allow, Confirm, Deny, PolicyLimits, PolicyVerdict, check
from click_agent.core.protocols import (
    Clock,
    Decider,
    DecisionContext,
    DecisionError,
    Environment,
    ExecutionError,
    GoalCheck,
    HumanGate,
    Observation,
    RecordedEvent,
    Recorder,
    StepOutcome,
    StepRecord,
    Usage,
)
from click_agent.core.state_machine import TERMINAL_STATES, RunEvent, RunState, transition
from click_agent.domain.actions import Action, ExecutableAction, Finish, RequestInput
from click_agent.domain.task import Task


class EndCause(StrEnum):
    GOAL_MET = "goal_met"
    CLAIM_FAILURE = "claim_failure"
    REQUEST_INPUT = "request_input"
    CONFIRM_REJECTED = "confirm_rejected"
    LOOP = "loop"
    TOO_MANY_FAULTS = "too_many_faults"
    SCREEN_MISMATCH = "screen_mismatch"
    CRASH = "crash"
    BUDGET_STEPS = "budget_steps"
    BUDGET_COST = "budget_cost"
    BUDGET_TOKENS = "budget_tokens"
    BUDGET_TIME = "budget_time"
    STOPPED_BY_HUMAN = "stopped_by_human"
    GOAL_REJECTED = "goal_rejected"
    FORBIDDEN_WINDOW = "forbidden_window"


class RunConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    budget: BudgetLimits = Field(default_factory=BudgetLimits)
    policy: PolicyLimits = Field(default_factory=PolicyLimits)
    loop_threshold: int = 3
    max_consecutive_faults: int = 3
    max_goal_rejections: int = 2
    # Zyklus-Erkennung (docs/SPEC-ZYKLUS.md, Abschnitt 3)
    cycle_window: int = Field(default=8, ge=2)
    cycle_limit: int = Field(default=3, ge=1)
    cycle_span: int = Field(default=10, ge=1)

    @model_validator(mode="after")
    def _check_cycle_values(self) -> RunConfig:
        if self.cycle_limit > self.cycle_span:
            msg = "cycle_limit darf nicht größer als cycle_span sein"
            raise ValueError(msg)
        return self


_MAX_ANSWER_CHARS = 2000
_GOAL_QUESTION = "Das Modell meldet: Ziel erreicht. Stimmt das? Antworte ja oder nein."
_GOAL_REJECTED_QUESTION = (
    "Der Agent hat mehrmals Erfolg gemeldet, das Ziel ist aber nicht erreicht. Was soll er tun?"
)
_YES_ANSWERS = frozenset({"ja", "j", "yes", "y"})


def _never_stop() -> bool:
    return False


@dataclass(frozen=True)
class RunnerDeps:
    """Abhängigkeiten des Runners; ein Dataclass, weil Protocols keine Pydantic-Felder sind."""

    decider: Decider
    environment: Environment
    human: HumanGate
    goal_check: GoalCheck | None
    recorder: Recorder
    clock: Clock
    policy: Callable[[Task, ExecutableAction, PolicyLimits], PolicyVerdict] = check
    # Stopp durch den Menschen (docs/SPEC-DEMO-UI.md, Abschnitt 2); Standard: nie.
    stop_requested: Callable[[], bool] = _never_stop


class RunResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    state: RunState
    cause: EndCause
    reason: str
    steps: int
    usage: Usage
    question: str | None
    history: tuple[StepRecord, ...]


_BUDGET_CAUSES: dict[BudgetLimit, EndCause] = {
    BudgetLimit.STEPS: EndCause.BUDGET_STEPS,
    BudgetLimit.COST: EndCause.BUDGET_COST,
    BudgetLimit.TOKENS: EndCause.BUDGET_TOKENS,
    BudgetLimit.TIME: EndCause.BUDGET_TIME,
}


class _RecorderFailed(Exception):  # noqa: N818  (interne Hilfsausnahme)
    """`Recorder.append` hat eine Ausnahme geworfen; danach wird nichts mehr aufgezeichnet."""


class _Runner:
    """Ein Lauf: Zustand, Budget und Verlauf; jede `_on_*`-Methode bearbeitet einen Zustand.

    Jede dieser Methoden zeichnet am Ende genau ein Ereignis auf und verlässt damit den Zustand.
    Aufgezeichnet wird immer, bevor der nächste Baustein aufgerufen wird (fail closed).
    """

    def __init__(self, task: Task, deps: RunnerDeps, config: RunConfig) -> None:
        self._task = task
        self._deps = deps
        self._config = config
        self._budget = BudgetTracker(config.budget, start=deps.clock.now())
        self._loops = LoopDetector(config.loop_threshold)
        self._cycles = CycleDetector(config.cycle_window, config.cycle_limit, config.cycle_span)
        self._reuse_observation = False  # nach no_progress gilt die Beobachtung aus VERIFY
        self._state = RunState.INIT
        self._seq = 0
        self._history: list[StepRecord] = []
        self._faults = 0
        self._goal_rejections = 0
        self._observation: Observation | None = None
        # Der laufende Schritt: `_step_open` gilt von `decide` bis der Ausgang feststeht.
        self._action: Action | None = None
        self._step_open = False
        self._over_budget: BudgetLimit | None = None  # nur für Finish(success) über Budget
        self._cause = EndCause.CRASH
        self._reason = ""
        self._question: str | None = None
        self._pending_usage: Usage | None = None  # verbucht, noch nicht aufgezeichnet
        self._pending_rationale = ""  # Begründung der Entscheidung, gehört zu `_pending_usage`
        self._confirm_reason = ""  # Grund der Policy für die Bestätigung

    # --- Hauptschleife ---------------------------------------------------------------------

    def run(self) -> RunResult:
        handlers: dict[RunState, Callable[[], None]] = {
            RunState.OBSERVE: self._on_observe,
            RunState.DECIDE: self._on_decide,
            RunState.POLICY: self._on_policy,
            RunState.CONFIRM: self._on_confirm,
            RunState.EXECUTE: self._on_execute,
            RunState.VERIFY: self._on_verify,
            RunState.GOAL_CHECK: self._on_goal_check,
        }
        try:
            self._record(RunEvent.START)
            while self._state not in TERMINAL_STATES:
                handlers[self._state]()
        except _RecorderFailed:
            self._crash(record_event=False, reason="Die Aufzeichnung ist ausgefallen.")
        # Bewusst breit (Spez. 8.7, 11.1/11.10): Jede nicht vorgesehene Ausnahme (auch
        # ValidationError, auch aus observe) wird nie nach außen gereicht, sondern führt
        # zu CRASH -> FEHLGESCHLAGEN.
        except Exception as error:
            self._crash(record_event=True, reason=f"Unerwarteter Fehler: {error!r}")
        return RunResult(
            state=self._state,
            cause=self._cause,
            reason=self._reason,
            steps=self._budget.steps,
            usage=self._budget.usage,
            question=self._question,
            history=tuple(self._history),
        )

    def _crash(self, *, record_event: bool, reason: str) -> None:
        if self._step_open:
            self._close_step(StepOutcome.CRASH, reason)
        self._cause = EndCause.CRASH
        self._reason = reason
        self._question = None
        if record_event and self._state is not RunState.INIT:
            # Fällt auch das Aufzeichnen des Absturzes aus, endet der Lauf trotzdem so.
            with contextlib.suppress(_RecorderFailed):
                self._record(RunEvent.CRASH, detail=reason)
        self._state = RunState.FEHLGESCHLAGEN

    # --- Hilfen ----------------------------------------------------------------------------

    def _record(self, event: RunEvent, *, detail: str = "") -> None:
        """Übergang berechnen, aufzeichnen und erst dann den Zustand wechseln.

        Die verbuchte Usage der Entscheidung steht genau auf dem Übergang aus DECIDE.
        """
        target = transition(self._state, event)
        usage = self._pending_usage if self._state is RunState.DECIDE else None
        rationale = self._pending_rationale if self._state is RunState.DECIDE else ""
        observation = self._observation
        recorded = RecordedEvent(
            seq=self._seq,
            timestamp=self._deps.clock.now(),
            from_state=self._state,
            to_state=target,
            event=event,
            step=self._budget.steps,
            action=self._action,
            fingerprint=observation.fingerprint if observation is not None else None,
            usage=usage,
            detail=detail,
            rationale=rationale,
        )
        try:
            self._deps.recorder.append(recorded)
        # Bewusst breit (Spez. 8.7, 11.10/11.14): Jeder Recorder-Ausfall wird zu _RecorderFailed;
        # der Lauf endet in CRASH/FEHLGESCHLAGEN (Ursache crash), ohne weiteren Recorder-Aufruf.
        except Exception as error:
            raise _RecorderFailed from error
        self._seq += 1
        self._state = target
        if usage is not None:
            self._pending_usage = None
        if rationale:
            self._pending_rationale = ""

    def _close_step(self, outcome: StepOutcome, detail: str) -> None:
        """Hält den Ausgang des laufenden Schritts fest (genau ein StepRecord pro Schritt)."""
        self._history.append(
            StepRecord(step=self._budget.steps, action=self._action, outcome=outcome, detail=detail)
        )
        self._step_open = False

    def _finish(
        self,
        event: RunEvent,
        cause: EndCause,
        reason: str,
        question: str | None = None,
    ) -> None:
        """Zeichnet das Ereignis in einen Endzustand auf und merkt sich Ursache und Grund."""
        self._cause = cause
        self._reason = reason
        self._question = question
        self._record(event, detail=reason)

    def _finish_budget(self, limit: BudgetLimit) -> None:
        self._finish(
            RunEvent.BUDGET_EXHAUSTED,
            _BUDGET_CAUSES[limit],
            f"Das Budget ist erschöpft ({limit.value}).",
        )

    def _fault(self, event: RunEvent, reason: str) -> None:
        """Zählt einen Fehler; beim letzten erlaubten Fehler in Folge wird abgebrochen."""
        self._faults += 1
        if self._faults >= self._config.max_consecutive_faults:
            self._finish(
                RunEvent.TOO_MANY_FAULTS,
                EndCause.TOO_MANY_FAULTS,
                f"{self._faults} Fehler in Folge, zuletzt: {reason}",
            )
        else:
            self._record(event, detail=reason)

    def _observe(self) -> Observation | None:
        """Beobachtet und prüft die Bildschirmgröße; bei Abweichung ist der Lauf beendet."""
        observation = self._deps.environment.observe()
        self._observation = observation
        if observation.size != self._task.screen:
            self._finish(
                RunEvent.SCREEN_MISMATCH,
                EndCause.SCREEN_MISMATCH,
                "Die Bildschirmgröße weicht von der Aufgabe ab.",
            )
            return None
        for title in observation.windows:
            if any(entry in title for entry in self._task.forbidden_windows):
                self._finish(
                    RunEvent.FORBIDDEN_WINDOW,
                    EndCause.FORBIDDEN_WINDOW,
                    f"Verbotenes Fenster: {title}",
                )
                return None
        return observation

    def _current_observation(self) -> Observation:
        if self._observation is None:  # Programmierfehler, endet über `run` als CRASH
            msg = "Es liegt keine Beobachtung vor."
            raise RuntimeError(msg)
        return self._observation

    # --- Zustände --------------------------------------------------------------------------

    def _on_observe(self) -> None:
        self._action = None
        if self._reuse_observation:
            self._reuse_observation = False
        elif self._observe() is None:
            return
        if self._stop_requested():
            return
        limit = self._budget.check_before_step(self._deps.clock.now())
        if limit is not None:
            self._finish_budget(limit)
        else:
            self._record(RunEvent.OBSERVED)

    def _stop_requested(self) -> bool:
        """Beendet den Lauf auf Wunsch des Menschen; eine Ausnahme dort wird zu CRASH."""
        if not self._deps.stop_requested():
            return False
        self._finish(RunEvent.STOPPED, EndCause.STOPPED_BY_HUMAN, "Vom Menschen gestoppt.")
        return True

    def _on_decide(self) -> None:
        self._action = None
        if self._stop_requested():
            return  # vor `count_step`: kein offener Schritt, kein StepRecord
        self._over_budget = None
        self._pending_usage = None
        self._pending_rationale = ""
        self._step_open = True
        self._budget.count_step()
        context = DecisionContext(
            task=self._task,
            observation=self._current_observation(),
            history=tuple(self._history),
        )
        try:
            decision = self._deps.decider.decide(context)
        except DecisionError as error:
            self._on_decision_error(error)
            return
        self._budget.add_usage(decision.usage)
        self._pending_usage = decision.usage
        self._pending_rationale = decision.rationale
        self._action = decision.action
        self._over_budget = self._budget.check_after_decision(self._deps.clock.now())
        self._dispatch_decision(decision.action)

    def _on_decision_error(self, error: DecisionError) -> None:
        if error.usage is not None:
            self._budget.add_usage(error.usage)
            self._pending_usage = error.usage
        limit = self._budget.check_after_decision(self._deps.clock.now())
        if limit is not None:
            self._close_step(StepOutcome.BUDGET_EXHAUSTED, str(error))
            self._finish_budget(limit)
            return
        self._close_step(StepOutcome.DECISION_ERROR, str(error))
        self._fault(RunEvent.FAULT, str(error))

    def _dispatch_decision(self, action: Action) -> None:
        """Verzweigt nach der Aktion; Budget hat Vorrang, außer vor `Finish(success)`."""
        over = self._over_budget
        is_claim_success = isinstance(action, Finish) and action.claimed == "success"
        if over is not None and not is_claim_success:
            self._close_step(
                StepOutcome.BUDGET_EXHAUSTED, "Budget nach der Entscheidung erschöpft."
            )
            self._finish_budget(over)
        elif isinstance(action, RequestInput):
            self._on_request_input(action)
        elif isinstance(action, Finish):
            if action.claimed == "failure":
                self._close_step(StepOutcome.CLAIM_FAILURE, action.reason)
                self._finish(RunEvent.CLAIM_FAILURE, EndCause.CLAIM_FAILURE, action.reason)
            else:
                self._record(RunEvent.CLAIM_SUCCESS)
        else:
            self._record(RunEvent.DECIDED)

    def _on_request_input(self, action: RequestInput) -> None:
        """Fragt den Menschen; mit Antwort läuft der Lauf weiter (docs/SPEC-RUECKFRAGE.md, 1)."""
        before = self._deps.clock.now()
        try:
            answer = self._deps.human.ask(action.question)
        # Bewusst breit: Jede Ausnahme in human.ask gilt als keine Antwort (fail closed).
        except Exception:
            answer = None
        finally:
            self._budget.add_human_wait(self._deps.clock.now() - before)
        text = answer.strip() if answer is not None else ""
        if text:
            self._close_step(StepOutcome.HUMAN_ANSWER, text[:_MAX_ANSWER_CHARS])
            self._record(RunEvent.HUMAN_ANSWERED)
            return
        self._close_step(StepOutcome.REQUEST_INPUT, action.question)
        self._finish(
            RunEvent.REQUEST_INPUT,
            EndCause.REQUEST_INPUT,
            "Der Agent braucht eine Auskunft vom Menschen.",
            question=action.question,
        )

    def _decided_action(self) -> ExecutableAction:
        action = self._action
        if action is None or isinstance(action, RequestInput | Finish):
            msg = "Es liegt keine ausführbare Aktion vor."
            raise RuntimeError(msg)
        return action

    def _on_policy(self) -> None:
        action = self._decided_action()
        try:
            verdict = self._deps.policy(self._task, action, self._config.policy)
        # Bewusst breit (Spez. 8.7): Jede Ausnahme in der Policy gilt als Deny, die Aktion
        # wird nicht ausgeführt (fail closed); der Lauf stürzt dadurch nicht ab.
        except Exception as error:
            verdict = Deny(reason=f"Die Policy ist ausgefallen: {error!r}")
        if isinstance(verdict, Allow):
            self._record(RunEvent.ALLOW)
        elif isinstance(verdict, Confirm):
            self._confirm_reason = verdict.reason
            self._record(RunEvent.NEEDS_CONFIRM, detail=verdict.reason)
        else:
            self._close_step(StepOutcome.DENIED, verdict.reason)
            self._fault(RunEvent.DENY, verdict.reason)

    def _on_confirm(self) -> None:
        action = self._decided_action()
        before = self._deps.clock.now()
        try:
            approved = self._deps.human.confirm(action, self._confirm_reason)
        # Bewusst breit (Spez. 8.4): Jede Ausnahme in human.confirm gilt als abgelehnt,
        # die Aktion wird nicht ausgeführt (fail closed, Entscheidung des Nutzers) -> REJECTED.
        except Exception:
            approved = False
        finally:
            self._budget.add_human_wait(self._deps.clock.now() - before)
        if approved:
            self._record(RunEvent.APPROVED)
        else:
            self._close_step(StepOutcome.REJECTED, "Die Bestätigung wurde abgelehnt.")
            self._finish(
                RunEvent.REJECTED,
                EndCause.CONFIRM_REJECTED,
                "Der Mensch hat die Aktion nicht bestätigt.",
                question="Die Aktion wurde nicht bestätigt. Wie soll der Agent weitermachen?",
            )

    def _on_execute(self) -> None:
        action = self._decided_action()
        try:
            self._deps.environment.execute(action)
        except ExecutionError as error:
            self._close_step(StepOutcome.EXECUTION_ERROR, str(error))
            self._fault(RunEvent.FAULT, str(error))
            return
        self._faults = 0
        self._close_step(StepOutcome.EXECUTED, "")
        self._record(RunEvent.EXECUTED)

    def _on_verify(self) -> None:
        action = self._decided_action()
        before = self._current_observation().fingerprint
        self._observation = None  # stürzt observe ab, trägt das CRASH keinen Fingerabdruck
        after = self._observe()
        if after is None:
            return  # Bildschirmgröße weicht ab, der Lauf ist beendet
        looping = self._loops.record(action, screen_changed=before != after.fingerprint)
        if looping:
            self._replace_last_outcome(StepOutcome.LOOP_DETECTED)
            self._finish(
                RunEvent.LOOP_DETECTED,
                EndCause.LOOP,
                "Der Agent wiederholt dieselbe Aktion ohne Wirkung.",
                question="Der Agent wiederholt dieselbe Aktion ohne Wirkung. Was soll er tun?",
            )
            return
        cycle = self._cycles.record(action, before=before, after=after.fingerprint)
        if cycle is not None and cycle[1]:
            self._replace_last_outcome(StepOutcome.LOOP_DETECTED)
            self._finish(
                RunEvent.LOOP_DETECTED,
                EndCause.LOOP,
                "Der Agent kehrt wiederholt in frühere Bildschirmzustände zurück (Zyklus).",
                question="Der Agent dreht sich im Zyklus, der Bildschirm kehrt immer wieder "
                "zurück. Was soll er tun?",
            )
            return
        detail = ""
        if cycle is not None:
            detail = f"Kein Fortschritt: Der Bildschirm gleicht dem von vor {cycle[0]} Schritten."
            self._replace_last_outcome(StepOutcome.NO_PROGRESS, detail=detail, cycle_steps=cycle[0])
        limit = self._budget.check_before_step(self._deps.clock.now())
        # Der Stopp hat Vorrang vor dem Budget: Es gibt kein (VERIFY, STOPPED), also geht es
        # nach DECIDE weiter, und dort wird der Stopp wirksam (Spezifikation 2 und 13.1).
        if limit is not None and not self._deps.stop_requested():
            self._finish_budget(limit)
        elif cycle is not None:
            self._reuse_observation = True
            self._record(RunEvent.NO_PROGRESS, detail=detail)
        else:
            self._record(RunEvent.VERIFIED)

    def _replace_last_outcome(
        self, outcome: StepOutcome, *, detail: str | None = None, cycle_steps: int | None = None
    ) -> None:
        last = self._history[-1]
        update: dict[str, object] = {"outcome": outcome, "cycle_steps": cycle_steps}
        if detail is not None:
            update["detail"] = detail
        self._history[-1] = last.model_copy(update=update)

    def _ask_goal_confirmed(self) -> bool:
        """Fragt den Menschen, ob das Ziel erreicht ist (Spez. 3.4, Punkt 23); fail closed."""
        before = self._deps.clock.now()
        try:
            answer = self._deps.human.ask(_GOAL_QUESTION)
        # Bewusst breit: Jede Ausnahme in human.ask gilt als keine Antwort (fail closed).
        except Exception:
            answer = None
        finally:
            self._budget.add_human_wait(self._deps.clock.now() - before)
        return answer is not None and answer.strip().casefold() in _YES_ANSWERS

    def _goal_reached(self) -> tuple[bool, str]:
        goal_check = self._deps.goal_check
        if goal_check is None:
            return self._ask_goal_confirmed(), "Der Mensch hat das Ziel bestätigt."
        try:
            reached = goal_check.check(self._task)
        # Bewusst breit (Spez. 8.6/8.7): Jede Ausnahme in goal_check gilt als "Ziel nicht erreicht",
        # damit nie fälschlich ERFOLG gemeldet wird (fail closed).
        except Exception:
            reached = False
        return reached, "Das Ziel ist erreicht."

    def _on_goal_check(self) -> None:
        reached, detail = self._goal_reached()
        if reached:
            self._close_step(StepOutcome.GOAL_MET, detail)
            self._finish(RunEvent.GOAL_MET, EndCause.GOAL_MET, detail)
            return
        self._goal_rejections += 1
        if self._over_budget is not None:
            self._close_step(StepOutcome.BUDGET_EXHAUSTED, "Ziel nicht erreicht, Budget erschöpft.")
            self._finish_budget(self._over_budget)
        elif self._goal_rejections >= self._config.max_goal_rejections:
            self._close_step(StepOutcome.GOAL_NOT_MET, "Das Ziel ist nicht erreicht.")
            self._finish(
                RunEvent.GOAL_REJECTED_REPEATEDLY,
                EndCause.GOAL_REJECTED,
                f"Das Ziel wurde {self._goal_rejections}-mal als nicht erreicht abgelehnt.",
                question=_GOAL_REJECTED_QUESTION,
            )
        else:
            self._close_step(StepOutcome.GOAL_NOT_MET, "Das Modell meldet Erfolg, das Ziel fehlt.")
            self._fault(RunEvent.GOAL_NOT_MET, "Das Ziel ist nicht erreicht.")


def run(task: Task, deps: RunnerDeps, config: RunConfig | None = None) -> RunResult:
    """Führt eine Aufgabe aus und endet immer in genau einem Endzustand; wirft nie."""
    return _Runner(task, deps, config if config is not None else RunConfig()).run()
