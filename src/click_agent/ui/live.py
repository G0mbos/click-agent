"""Echte Verdrahtung der Demo-Oberfläche (nur im Container lauffähig, Spezifikation Abschnitt 8).

Analog zu `cli._run_task`: startet das Programm, wartet, lässt den Agenten laufen, beendet das
Programm. Nicht testbar ohne Bildschirm und Modell, deshalb ohne Abdeckung.
"""

from __future__ import annotations

import subprocess
import time
from pathlib import Path

import uvicorn

from click_agent.cli import _MonotonicClock, _stop
from click_agent.core.protocols import GoalCheck, RecordedEvent, Recorder
from click_agent.core.runner import RunConfig, RunnerDeps, RunResult, run
from click_agent.deciders.claude import ClaudeConfig, ClaudeDecider
from click_agent.deciders.claude_client import (
    AnthropicMessagesClient,
    ClaudeSettings,
    build_anthropic,
)
from click_agent.deciders.image_scaler import PillowImageScaler
from click_agent.record.jsonl import JsonlRecorder
from click_agent.sandbox.commands import SubprocessRunner
from click_agent.sandbox.goal import FileGoalCheck
from click_agent.sandbox.x11 import X11Environment
from click_agent.ui.app import create_app
from click_agent.ui.plan import ClaimedGoalCheck, RunPlan, load_templates
from click_agent.ui.session import RunnerFactory, RunnerHooks, RunSession


class _Tee:
    """Schreibt jedes Ereignis in die JSONL-Datei und gibt es an die Sitzung weiter."""

    def __init__(self, first: Recorder, second: Recorder) -> None:
        self._first = first
        self._second = second

    def append(self, event: RecordedEvent) -> None:
        self._first.append(event)
        self._second.append(event)


def _make_runner(settings: ClaudeSettings, out: Path) -> RunnerFactory:
    def factory(plan: RunPlan, hooks: RunnerHooks) -> RunResult:
        config = ClaudeConfig(model="claude-haiku-5-5")
        goal_check: GoalCheck = (
            FileGoalCheck(plan.goal_file, plan.goal_contains)
            if plan.goal_file is not None
            else ClaimedGoalCheck()
        )
        deps = RunnerDeps(
            decider=ClaudeDecider(
                config,
                AnthropicMessagesClient(build_anthropic(settings, config)),
                PillowImageScaler(),
            ),
            environment=X11Environment(SubprocessRunner(), plan.task.screen),
            human=hooks.human,
            goal_check=goal_check,
            recorder=_Tee(JsonlRecorder(out / "events.jsonl"), hooks.recorder),
            clock=_MonotonicClock(),
            stop_requested=hooks.stop_requested,
        )
        process = subprocess.Popen(list(plan.launch))  # noqa: S603  (ohne Shell)
        try:
            time.sleep(plan.startup_seconds)
            return run(plan.task, deps, RunConfig(budget=plan.budget))
        finally:
            _stop(process)

    return factory


def serve(
    settings: ClaudeSettings, *, host: str, port: int, tasks: Path, out: Path, novnc: Path
) -> int:
    out.mkdir(parents=True, exist_ok=True)
    session = RunSession(_make_runner(settings, out), _MonotonicClock())
    app = create_app(
        session,
        load_templates(tasks),
        allowed_hosts=["localhost", "127.0.0.1"],
        allowed_origins=[f"http://localhost:{port}", f"http://127.0.0.1:{port}"],
        novnc_dir=novnc,
        vnc_address="127.0.0.1:5900",
    )
    uvicorn.run(app, host=host, port=port, log_level="warning")
    return 0
