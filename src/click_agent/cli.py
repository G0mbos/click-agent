"""Startbefehl `python -m click_agent run` (Spezifikation: docs/SPEC-SANDBOX.md, Abschnitt 8)."""

from __future__ import annotations

import argparse
import subprocess
import sys
import time
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import IO, Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    model_validator,
)

from click_agent.core.budget import BudgetLimits
from click_agent.core.protocols import Environment, RecordedEvent
from click_agent.core.runner import RunConfig, RunnerDeps, RunResult, run
from click_agent.core.state_machine import RunState
from click_agent.deciders.claude import ClaudeConfig, ClaudeDecider
from click_agent.deciders.claude_client import (
    AnthropicMessagesClient,
    ClaudeSettings,
    build_anthropic,
)
from click_agent.deciders.image_scaler import PillowImageScaler
from click_agent.domain.actions import ClickRef, FillRef, TypeText
from click_agent.domain.task import ScreenSize, Task
from click_agent.model_choice import ModelChoice as ModelChoice
from click_agent.record.jsonl import JsonlRecorder, events_path
from click_agent.sandbox.browser import BrowserEnvironment, CdpPageDriver
from click_agent.sandbox.commands import SubprocessRunner
from click_agent.sandbox.goal import build_goal_check
from click_agent.sandbox.human import ConsoleHumanGate
from click_agent.sandbox.x11 import X11Environment

_MAX_TEXT = 60


class FileGoal(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: Literal["file"] = "file"
    path: str
    contains: tuple[str, ...] = Field(min_length=1)


class ClipboardGoal(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: Literal["clipboard"]
    # Kein führender Bindestrich: So lässt sich keine Option an xdotool einschleusen.
    # (Pydantic nutzt Rust-Regex, daher kein Lookahead.)
    window_class: str = Field(pattern=r"^[A-Za-z0-9_.][A-Za-z0-9_.-]{0,63}$")
    equals: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class DomGoal(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: Literal["dom"]
    # Nur localhost: So lässt sich keine fremde Adresse eintragen (SPEC-WEB-DOM, Abschnitt 2).
    cdp_url: str = Field(pattern=r"^http://127\.0\.0\.1:[0-9]{2,5}$")
    heading: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    lines: tuple[
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)], ...
    ] = Field(min_length=1)


GoalSpec = FileGoal | ClipboardGoal | DomGoal

type Toolset = Literal["computer", "browser"]


class TaskFile(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    title: str | None = None  # Anzeigename in der Demo-Oberfläche; sonst gilt `task.id`
    task: Task
    goal: GoalSpec
    toolset: Toolset = "computer"  # "browser": Baum und Refs im Web (docs/SPEC-BROWSER-TOOLSET.md)
    launch: tuple[str, ...] = Field(min_length=1)
    startup_seconds: float = Field(default=5.0, gt=0, le=60)
    budget: BudgetLimits = Field(default_factory=BudgetLimits)

    @model_validator(mode="after")
    def _browser_needs_dom_goal(self) -> TaskFile:
        if self.toolset == "browser" and not isinstance(self.goal, DomGoal):
            msg = "toolset 'browser' verlangt ein Ziel vom Typ 'dom'."
            raise ValueError(msg)
        return self


def load_task_file(path: Path) -> TaskFile:
    try:
        raw = path.read_text(encoding="utf-8")
    except (OSError, ValueError) as error:
        raise ValueError(f"Aufgabendatei nicht lesbar: {path} ({type(error).__name__})") from error
    try:
        return TaskFile.model_validate_json(raw)
    except ValidationError as error:
        problems = "; ".join(
            f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in error.errors()
        )
        raise ValueError(f"Aufgabendatei ungültig: {problems}") from error


def _shorten(text: str) -> str:
    return text if len(text) <= _MAX_TEXT else text[:_MAX_TEXT] + "…"


def describe_element(action: ClickRef | FillRef) -> str:
    """Darstellung für Ablauf und UI; den Wert eines `FillRef` zeigt sie nie (Abschnitt 12.12)."""
    target = f'{action.ref} ({action.role} "{_shorten(action.name)}")'
    return f"Klick auf {target}" if isinstance(action, ClickRef) else f"Wert für {target}"


def _describe(action: object) -> str:
    if isinstance(action, ClickRef | FillRef):
        return describe_element(action)
    kind = getattr(action, "kind", None)
    name = str(kind.value) if kind is not None else "-"
    if isinstance(action, TypeText):
        return f"{name} {_shorten(action.text)!r}"
    return name


def format_summary(result: RunResult) -> str:
    lines = [
        f"Endzustand: {result.state.value}",
        f"Ursache: {result.cause.value}",
        f"Grund: {result.reason}",
        f"Schritte: {result.steps}",
        f"Tokens: {result.usage.input_tokens} Eingabe, {result.usage.output_tokens} Ausgabe",
        f"Kosten: ${result.usage.cost_usd:.4f}",
    ]
    for record in result.history:
        lines.append(
            f"  Schritt {record.step}: {_describe(record.action)} -> "
            f"{record.outcome.value} {record.detail}".rstrip()
        )
    return "\n".join(lines)


class _MonotonicClock:
    def now(self) -> float:
        return time.monotonic()


class _LiveRecorder:
    """Schreibt jedes Ereignis als kurze Zeile auf stderr und gibt es an die JSONL-Datei weiter."""

    def __init__(self, inner: JsonlRecorder) -> None:
        self._inner = inner

    def append(self, event: RecordedEvent) -> None:
        action = _describe(event.action) if event.action is not None else event.event.value
        print(
            f"Schritt {event.step}: {action} → {event.to_state.value}", file=sys.stderr, flush=True
        )
        self._inner.append(event)


def _parse(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="click_agent")
    sub = parser.add_subparsers(dest="command", required=True)
    run_parser = sub.add_parser("run", help="Eine Aufgabe ausführen")
    run_parser.add_argument("task_file", type=Path)
    run_parser.add_argument("--out", type=Path, required=True)
    ui_parser = sub.add_parser("ui", help="Demo-Oberfläche mit Live-Bildschirm starten")
    ui_parser.add_argument("--port", type=int, default=8080)
    ui_parser.add_argument("--host", default="0.0.0.0")  # noqa: S104  (im Container, Port nur lokal)
    ui_parser.add_argument("--tasks", type=Path, default=Path("/app/sandbox/tasks"))
    ui_parser.add_argument("--out", type=Path, default=Path("/out"))
    ui_parser.add_argument("--novnc", type=Path, default=Path("/opt/novnc"))
    return parser.parse_args(argv)


def launch_logged(argv: Sequence[str], log: IO[bytes]) -> subprocess.Popen[bytes]:
    """Startet das Programm; stdout und stderr gehen in die Logdatei statt ins Terminal."""
    return subprocess.Popen(  # noqa: S603  (ohne Shell)
        list(argv), stdout=log, stderr=subprocess.STDOUT
    )


def _stop(process: subprocess.Popen[bytes]) -> None:
    process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


def main(argv: Sequence[str] | None = None) -> int:
    args = _parse(argv)
    try:
        settings = ClaudeSettings(_env_file=None)
    except ValidationError:
        print(
            "Fehler: ANTHROPIC_API_KEY fehlt oder ist ungültig (Umgebungsvariable prüfen).",
            file=sys.stderr,
        )
        return 2
    if args.command == "ui":
        from click_agent.ui.live import serve

        return serve(  # pragma: no cover
            settings,
            host=args.host,
            port=args.port,
            tasks=args.tasks,
            out=args.out,
            novnc=args.novnc,
        )
    try:
        taskfile = load_task_file(args.task_file)
    except ValueError as error:
        print(f"Fehler: {error}", file=sys.stderr)
        return 2
    return _run_task(args.out, settings, taskfile)  # pragma: no cover


def make_environment(
    toolset: Toolset, cdp_url: str | None, screen: ScreenSize
) -> Environment:  # pragma: no cover  (verbindet echte Prozesse; läuft nur im Container)
    """Computer: X11. Browser: X11 für Eingaben und Bild, dazu der Baum über CDP (Abschnitt 8)."""
    x11 = X11Environment(SubprocessRunner(), screen)
    if toolset == "browser" and cdp_url is not None:
        return BrowserEnvironment(x11, CdpPageDriver(cdp_url))
    return x11


# Nicht testbar: startet ein Programm, nutzt Netzwerk und wartet; läuft nur im Container (e2e).
def _run_task(  # pragma: no cover
    out: Path, settings: ClaudeSettings, taskfile: TaskFile
) -> int:
    out.mkdir(parents=True, exist_ok=True)
    config = ClaudeConfig(model="claude-haiku-5-5", toolset=taskfile.toolset)
    cdp_url = taskfile.goal.cdp_url if isinstance(taskfile.goal, DomGoal) else None
    deps = RunnerDeps(
        decider=ClaudeDecider(
            config, AnthropicMessagesClient(build_anthropic(settings, config)), PillowImageScaler()
        ),
        environment=make_environment(taskfile.toolset, cdp_url, taskfile.task.screen),
        human=ConsoleHumanGate(),
        goal_check=build_goal_check(taskfile.goal, SubprocessRunner()),
        recorder=_LiveRecorder(JsonlRecorder(events_path(out, taskfile.task.id, datetime.now()))),
        clock=_MonotonicClock(),
    )
    try:
        app_log = (out / f"{taskfile.task.id}-app.log").open("wb")
    except OSError as error:
        print(f"Fehler: Logdatei nicht beschreibbar ({type(error).__name__})", file=sys.stderr)
        return 2
    with app_log:
        try:
            process = launch_logged(taskfile.launch, app_log)
        except OSError as error:
            print(f"Fehler: Programmstart fehlgeschlagen ({type(error).__name__})", file=sys.stderr)
            return 2
        try:
            time.sleep(taskfile.startup_seconds)
            result = run(taskfile.task, deps, RunConfig(budget=taskfile.budget))
        finally:
            _stop(process)
    print(format_summary(result))
    return 0 if result.state is RunState.ERFOLG else 1
