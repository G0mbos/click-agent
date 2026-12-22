"""Echte Verdrahtung der Demo-Oberfläche (nur im Container lauffähig, Spezifikation Abschnitt 8).

Analog zu `cli._run_task`: startet das Programm, wartet, lässt den Agenten laufen, beendet das
Programm. Nicht testbar ohne Bildschirm und Modell, deshalb ohne Abdeckung.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence
from datetime import datetime
from pathlib import Path

import uvicorn

from click_agent.assign import Assignment, assign, build_catalog
from click_agent.cli import (
    _MonotonicClock,
    _stop,
    launch_logged,
    make_environment,
)
from click_agent.core.protocols import RecordedEvent, Recorder
from click_agent.core.runner import RunConfig, RunnerDeps, RunResult, run
from click_agent.deciders.claude_client import ClaudeSettings
from click_agent.deciders.gui_owl import GuiOwlConfig
from click_agent.deciders.gui_owl_client import GuiOwlSettings, OpenAIChatClient, build_openai
from click_agent.model_choice import ModelChoice
from click_agent.record.jsonl import JsonlRecorder, events_path
from click_agent.sandbox.commands import SubprocessRunner
from click_agent.ui.app import create_app
from click_agent.ui.plan import RunPlan, decider_for_run, goal_check_for, load_templates
from click_agent.ui.session import RunnerFactory, RunnerHooks, RunSession


class _Tee:
    """Schreibt jedes Ereignis in die JSONL-Datei und gibt es an die Sitzung weiter."""

    def __init__(self, first: Recorder, second: Recorder) -> None:
        self._first = first
        self._second = second

    def append(self, event: RecordedEvent) -> None:
        self._first.append(event)
        self._second.append(event)


def _make_runner(
    claude: ClaudeSettings | None, gui_owl: GuiOwlSettings | None, out: Path, tasks: Path
) -> RunnerFactory:
    def factory(plan: RunPlan, hooks: RunnerHooks) -> RunResult:
        deps = RunnerDeps(
            decider=decider_for_run(plan, tasks, claude, gui_owl),
            environment=make_environment(plan.toolset, plan.cdp_url, plan.task.screen),
            human=hooks.human,
            goal_check=goal_check_for(plan, SubprocessRunner()),
            recorder=_Tee(
                JsonlRecorder(events_path(out, plan.task.id, datetime.now())), hooks.recorder
            ),
            clock=_MonotonicClock(),
            stop_requested=hooks.stop_requested,
        )
        with (out / f"{plan.task.id}-app.log").open("wb") as app_log:
            process = launch_logged(plan.launch, app_log)
            try:
                time.sleep(plan.startup_seconds)
                return run(plan.task, deps, RunConfig(budget=plan.budget))
            finally:
                _stop(process)

    return factory


def serve(
    claude: ClaudeSettings | None,
    gui_owl: GuiOwlSettings | None,
    *,
    models: Sequence[ModelChoice],
    host: str,
    port: int,
    tasks: Path,
    out: Path,
    novnc: Path,
) -> int:
    out.mkdir(parents=True, exist_ok=True)
    session = RunSession(_make_runner(claude, gui_owl, out, tasks), _MonotonicClock())
    templates = load_templates(tasks)
    catalog = build_catalog(templates, tasks)
    assigner: Callable[[str], Assignment] | None = None
    if gui_owl is not None:  # Zuordnen läuft immer lokal mit GUI-Owl (SPEC-ZUORDNEN, 3)
        owl_config = GuiOwlConfig()
        chat = OpenAIChatClient(build_openai(gui_owl, owl_config))

        def assigner(text: str) -> Assignment:
            return assign(text, catalog, chat, owl_config.model)

    app = create_app(
        session,
        templates,
        allowed_hosts=["localhost", "127.0.0.1"],
        allowed_origins=[f"http://localhost:{port}", f"http://127.0.0.1:{port}"],
        novnc_dir=novnc,
        vnc_address="127.0.0.1:5900",
        models=models,
        catalog=catalog,
        assigner=assigner,
    )
    uvicorn.run(app, host=host, port=port, log_level="warning")
    return 0
