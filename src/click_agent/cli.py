"""Startbefehl `python -m click_agent run` (Spezifikation: docs/SPEC-SANDBOX.md, Abschnitt 8)."""

from __future__ import annotations

import argparse
import contextlib
import io
import logging
import subprocess
import sys
import time
from collections.abc import Mapping, Sequence
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import IO, get_args

from openai.types.chat import ChatCompletion
from pydantic import (
    ValidationError,
)

from click_agent.core.protocols import Decider, Environment, RecordedEvent
from click_agent.core.runner import RunConfig, RunnerDeps, RunResult, run
from click_agent.core.state_machine import RunState
from click_agent.deciders.align import AlignDecider
from click_agent.deciders.claude import ClaudeConfig, ClaudeDecider, ClaudeModel
from click_agent.deciders.claude_client import (
    AnthropicMessagesClient,
    ClaudeSettings,
    build_anthropic,
)
from click_agent.deciders.gui_owl import GuiOwlConfig, GuiOwlDecider
from click_agent.deciders.gui_owl_client import GuiOwlSettings, OpenAIChatClient, build_openai
from click_agent.deciders.image_scaler import PillowImageScaler
from click_agent.deciders.plan import WAECHTER_TEMPERATURE, WAECHTER_VERSUCHE, PlanDecider
from click_agent.domain.actions import ClickRef, FillRef, TypeText
from click_agent.domain.task import ScreenSize
from click_agent.eval.aggregate import aggregate
from click_agent.eval.report import write_report
from click_agent.eval.series import (
    DEFAULT_IMAGE,
    GUI_OWL_PROBE_URL,
    PreflightError,
    SeriesConfig,
    SubprocessDocker,
    collect_runs,
    probe_endpoint,
    run_series,
)
from click_agent.export import ExportError, export_runs
from click_agent.fromrecording import (
    PlanSpeicherError,
    SchritteError,
    build_plan,
    load_vorlage,
    parse_schritte,
    save_recorded_plan,
)
from click_agent.generator import STARTZUSTAENDE, GeneratorError, Split, erzeuge
from click_agent.model_choice import (
    DEFAULT_MODEL,
    KEY_VARIABLES,
)
from click_agent.model_choice import (
    ModelChoice as ModelChoice,
)
from click_agent.plancreate import PROGRAMS, CreateDeps, DockerProber, create_flow
from click_agent.planfile import GroundStep, ResolvedPlan
from click_agent.record.jsonl import JsonlRecorder, events_path
from click_agent.recording import (
    DEFAULT_RECORD_PORT,
    DockerRecordingSandbox,
    RecordDeps,
    record_flow,
)
from click_agent.sandbox.browser import BrowserEnvironment, CdpPageDriver
from click_agent.sandbox.commands import SubprocessRunner
from click_agent.sandbox.goal import build_goal_check
from click_agent.sandbox.human import ConsoleHumanGate
from click_agent.sandbox.x11 import X11Environment
from click_agent.taskfile import (
    ClipboardGoal as ClipboardGoal,
)
from click_agent.taskfile import (
    DomGoal as DomGoal,
)
from click_agent.taskfile import (
    FileGoal as FileGoal,
)
from click_agent.taskfile import (
    GoalSpec as GoalSpec,
)
from click_agent.taskfile import (
    SqliteCheck as SqliteCheck,
)
from click_agent.taskfile import (
    SqliteGoal as SqliteGoal,
)
from click_agent.taskfile import (
    TaskFile as TaskFile,
)
from click_agent.taskfile import (
    Toolset as Toolset,
)
from click_agent.taskfile import (
    load_task_file as load_task_file,
)
from click_agent.taskfile import plan_for, task_for_run
from click_agent.trace import TraceDecider

_MAX_TEXT = 60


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
    run_parser.add_argument("--trace", type=Path, default=None)
    run_parser.add_argument("--waechter", action="store_true")
    run_parser.add_argument("--ohne-plan", action="store_true")
    run_parser.add_argument(
        "--model", choices=get_args(ModelChoice.__value__), default=DEFAULT_MODEL
    )
    ui_parser = sub.add_parser("ui", help="Demo-Oberfläche mit Live-Bildschirm starten")
    ui_parser.add_argument("--port", type=int, default=8080)
    ui_parser.add_argument("--host", default="0.0.0.0")  # noqa: S104  (im Container, Port nur lokal)
    ui_parser.add_argument("--tasks", type=Path, default=Path("/app/sandbox/tasks"))
    ui_parser.add_argument("--out", type=Path, default=Path("/out"))
    ui_parser.add_argument("--novnc", type=Path, default=Path("/opt/novnc"))
    eval_parser = sub.add_parser("eval", help="Messreihe über mehrere Aufgaben und Modelle")
    eval_sub = eval_parser.add_subparsers(dest="eval_command", required=True)
    series_parser = eval_sub.add_parser("run", help="Messreihe starten oder fortsetzen")
    series_parser.add_argument("--tasks", type=_id_list, required=True)
    series_parser.add_argument("--models", type=_model_list, required=True)
    series_parser.add_argument("--repeat", type=_positive_int, required=True)
    series_parser.add_argument("--max-total-cost", type=_cost, required=True)
    series_parser.add_argument("--out", type=Path, required=True)
    series_parser.add_argument("--env-file", type=Path, default=None)
    series_parser.add_argument("--image", default=DEFAULT_IMAGE)
    report_parser = eval_sub.add_parser("report", help="Bericht aus einem Serienordner erzeugen")
    report_parser.add_argument("directory", type=Path)
    record_parser = sub.add_parser("record", help="Eine Vorführung in der Sandbox aufzeichnen")
    record_parser.add_argument("--task", required=True)
    record_parser.add_argument("--out", type=Path, required=True)
    record_parser.add_argument("--image", default=DEFAULT_IMAGE)
    record_parser.add_argument("--startzustand", choices=STARTZUSTAENDE, default=None)
    record_parser.add_argument("--port", type=int, default=DEFAULT_RECORD_PORT)
    plan_parser = sub.add_parser("plan", help="Pläne verwalten")
    plan_sub = plan_parser.add_subparsers(dest="plan_command", required=True)
    create_parser = plan_sub.add_parser("create", help="Plan aus einer Aufgabe erstellen")
    create_parser.add_argument("--program", choices=sorted(PROGRAMS), required=True)
    create_parser.add_argument("--model", choices=sorted(_PLAN_MODELS), default="sonnet")
    create_parser.add_argument("--testdaten", action="store_true")
    create_parser.add_argument("--out", type=Path, default=Path("out"))
    create_parser.add_argument("text")
    recorded_parser = plan_sub.add_parser(
        "from-recording", help="Plan aus einer korrigierten Vorführung (schritte.txt) erzeugen"
    )
    recorded_parser.add_argument("--schritte", type=Path, required=True)
    recorded_parser.add_argument("--vorlage", type=Path, required=True)
    recorded_parser.add_argument("--name", required=True)
    recorded_parser.add_argument("--plans-dir", type=Path, default=Path("sandbox/plans"))
    data_parser = sub.add_parser("trainingsdaten", help="Trainingsdaten für das Nachtraining")
    data_sub = data_parser.add_subparsers(dest="data_command", required=True)
    generate_parser = data_sub.add_parser("erzeugen", help="Aufgaben mit Zufallswerten erzeugen")
    generate_parser.add_argument("--aufgabe", type=Path, required=True)
    generate_parser.add_argument("--auftraege", type=Path, required=True)
    generate_parser.add_argument("--konten", type=Path, required=True)
    generate_parser.add_argument("--split", choices=get_args(Split.__value__), required=True)
    generate_parser.add_argument("--anzahl", type=int, required=True)
    generate_parser.add_argument("--seed", type=int, required=True)
    generate_parser.add_argument("--startzustaende", default=None)
    generate_parser.add_argument("--ein-plan", action="store_true")
    generate_parser.add_argument("--out", type=Path, required=True)
    export_parser = data_sub.add_parser(
        "exportieren", help="Lauf-Aufzeichnungen ins Trainingsformat (ms-swift) exportieren"
    )
    export_parser.add_argument("--laeufe", type=Path, required=True)
    export_parser.add_argument("--aufgaben", type=Path, required=True)
    export_parser.add_argument("--plaene", type=Path, required=True)
    export_parser.add_argument("--out", type=Path, required=True)
    return parser.parse_args(argv)


def _export_main(args: argparse.Namespace) -> int:
    try:
        report = export_runs(args.laeufe, args.aufgaben, args.plaene, args.out)
    except ExportError as error:
        print(f"Fehler: {error}", file=sys.stderr)
        return 2
    print(
        f"{len(report.verwendet)} Läufe verwendet, {len(report.verworfen)} verworfen, "
        f"{report.beispiele} Beispiele in {args.out}"
    )
    for run_id, reason in report.verworfen.items():
        print(f"  verworfen: {run_id}: {reason}")
    return 0


def _trainingsdaten_main(args: argparse.Namespace) -> int:
    """`trainingsdaten erzeugen` und `exportieren` (docs/SPEC-TRAININGSDATEN.md, Abschnitt 6)."""
    if args.data_command == "exportieren":
        return _export_main(args)
    try:
        ids = erzeuge(
            aufgabe=args.aufgabe,
            auftraege=args.auftraege,
            konten=args.konten,
            split=args.split,
            anzahl=args.anzahl,
            seed=args.seed,
            out=args.out,
            startzustaende=args.startzustaende.split(",") if args.startzustaende else (),
            ein_plan=args.ein_plan,
        )
    except GeneratorError as error:
        print(f"Fehler: {error}", file=sys.stderr)
        return 2
    print(f"{len(ids)} Aufgaben erzeugt in {args.out}")
    return 0


_PLAN_MODELS: dict[str, ClaudeModel] = {
    "sonnet": "claude-sonnet-5-5",
    "haiku": "claude-haiku-5-5",
}


class _LazyChat:  # pragma: no cover  (nur mit echten Einstellungen und Netz)
    """GUI-Owl-Client, der erst beim ersten Aufruf gebaut wird.

    So entsteht beim Start keine Verbindung und ungültige Einstellungen melden sich mit einem
    klaren Hinweis (ohne Key) statt mit einem Abbruch vor dem Ablauf; der Ablauf scheitert dann
    geschlossen in der Anonymisierung.
    """

    def __init__(self, config: GuiOwlConfig) -> None:
        self._config = config
        self._client: OpenAIChatClient | None = None

    def create(self, params: Mapping[str, object]) -> ChatCompletion:
        if self._client is None:
            settings = _gui_owl_settings()
            if settings is None:
                print(
                    "Fehler: GUI_OWL_API_KEY fehlt oder ist ungültig, oder GUI_OWL_BASE_URL "
                    "ist nicht erlaubt (Umgebungsvariablen prüfen).",
                    file=sys.stderr,
                )
                raise RuntimeError("GUI-Owl-Einstellungen ungültig")
            self._client = OpenAIChatClient(build_openai(settings, self._config))
        return self._client.create(params)


def _plan_main(args: argparse.Namespace) -> int:
    claude = _claude_settings()
    if claude is None:
        print(
            "Fehler: ANTHROPIC_API_KEY fehlt oder ist ungültig (Umgebungsvariable prüfen).",
            file=sys.stderr,
        )
        return 2
    model = _PLAN_MODELS[args.model]
    claude_config = ClaudeConfig(model=model)
    owl_config = GuiOwlConfig()
    env_file = Path(".env")
    deps = CreateDeps(
        gui_owl=_LazyChat(owl_config),
        gui_owl_model=owl_config.model,
        claude=AnthropicMessagesClient(build_anthropic(claude, claude_config)),
        claude_model=model,
        prober=DockerProber(args.out, args.program, env_file if env_file.exists() else None),
        confirm=lambda prompt: input(prompt).strip().lower() in ("j", "ja", "y", "yes"),
        show=print,
        plans_dir=Path("sandbox/plans"),
        tasks_dir=Path("sandbox/tasks"),
        out=args.out,
    )
    return create_flow(args.text, args.program, deps, testdaten=args.testdaten)


def _plan_from_recording_main(args: argparse.Namespace) -> int:
    try:
        text = args.schritte.read_text(encoding="utf-8")
    except (OSError, ValueError):
        print(f"Fehler: schritte-Datei nicht lesbar: {args.schritte.name}", file=sys.stderr)
        return 2
    try:
        plan = build_plan(parse_schritte(text), load_vorlage(args.vorlage))
        path = save_recorded_plan(args.name, plan, args.plans_dir)
    except (SchritteError, PlanSpeicherError) as error:
        print(f"Fehler: {error}", file=sys.stderr)
        return 2
    except OSError as error:
        print(
            f"Fehler: Plan nicht gespeichert ({error.strerror or type(error).__name__})",
            file=sys.stderr,
        )
        return 1
    print(path)
    return 0


def _record_main(args: argparse.Namespace) -> int:
    deps = RecordDeps(
        sandbox=DockerRecordingSandbox(
            container_name="click-agent-record", image=args.image, port=args.port
        ),
        wait=input,
        show=lambda text: print(text, file=sys.stderr),
        tasks_dir=Path("sandbox/tasks"),
    )
    return record_flow(args.task, args.out, deps, args.startzustand)


def _id_list(text: str) -> tuple[str, ...]:
    items = tuple(item.strip() for item in text.split(",") if item.strip())
    if not items:
        msg = "mindestens eine Aufgabe nötig"
        raise argparse.ArgumentTypeError(msg)
    return items


def _model_list(text: str) -> tuple[ModelChoice, ...]:
    allowed: tuple[ModelChoice, ...] = get_args(ModelChoice.__value__)
    models: list[ModelChoice] = []
    for item in (part.strip() for part in text.split(",") if part.strip()):
        known = next((model for model in allowed if model == item), None)
        if known is None or known in models:
            msg = f"Modelle aus {', '.join(allowed)} nötig (Komma getrennt, ohne Wiederholung)"
            raise argparse.ArgumentTypeError(msg)
        models.append(known)
    if not models:
        msg = "mindestens ein Modell nötig"
        raise argparse.ArgumentTypeError(msg)
    return tuple(models)


def _positive_int(text: str) -> int:
    try:
        value = int(text)
    except ValueError:
        value = 0
    if value < 1:
        msg = "ganze Zahl ab 1 nötig"
        raise argparse.ArgumentTypeError(msg)
    return value


def _cost(text: str) -> Decimal:
    try:
        value = Decimal(text)
    except InvalidOperation:
        value = Decimal(-1)
    if not value.is_finite() or value < 0:
        msg = "Dezimalzahl ab 0 nötig"
        raise argparse.ArgumentTypeError(msg)
    return value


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


def _save_final_screenshot(path: Path) -> None:  # pragma: no cover  (braucht X11 im Container)
    """Schlussbild des Bildschirms für den Probelauf; Fehler brechen den Lauf nie ab."""
    with contextlib.suppress(OSError, subprocess.SubprocessError):
        subprocess.run(  # noqa: S603  (feste Argumentliste, keine Shell)
            ["import", "-window", "root", f"png:{path}"],  # noqa: S607  (ImageMagick im Image)
            timeout=15,
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )


def _claude_settings() -> ClaudeSettings | None:
    try:
        return ClaudeSettings(_env_file=None)
    except ValidationError:
        return None


def _gui_owl_settings() -> GuiOwlSettings | None:
    try:
        return GuiOwlSettings(_env_file=None)
    except ValidationError:
        return None


def available_models(
    claude: ClaudeSettings | None, gui_owl: GuiOwlSettings | None
) -> tuple[ModelChoice, ...]:
    """Modelle, deren Einstellungen gültig sind (für die Demo-Oberfläche)."""
    models: list[ModelChoice] = []
    if claude is not None:
        models += ["claude-haiku-5-5", "claude-sonnet-5-5"]
    if gui_owl is not None:
        models.append("gui-owl")
    return tuple(models)


def build_decider(
    model: ModelChoice,
    toolset: Toolset,
    claude: ClaudeSettings | None,
    gui_owl: GuiOwlSettings | None,
    *,
    plan: ResolvedPlan | None = None,
    waechter: bool = False,
) -> Decider:
    """Neuer Decider für genau einen Lauf; wirft `ValueError`, wenn die Einstellungen fehlen.

    Mit `plan` umhüllt ein `PlanDecider` den gebauten Decider (docs/SPEC-PLANER.md, Abschnitt 9).
    """
    executor = _build_executor(model, toolset, claude, gui_owl, waechter=waechter)
    if plan is None:
        return executor
    return PlanDecider(plan, executor, versuche=WAECHTER_VERSUCHE if waechter else None)


def _build_executor(
    model: ModelChoice,
    toolset: Toolset,
    claude: ClaudeSettings | None,
    gui_owl: GuiOwlSettings | None,
    *,
    waechter: bool = False,
) -> Decider:
    if model == "gui-owl":
        if gui_owl is None:
            msg = f"{KEY_VARIABLES[model]} fehlt oder ist ungültig"
            raise ValueError(msg)
        owl_config = (
            GuiOwlConfig(model=gui_owl.gui_owl_model, temperature=WAECHTER_TEMPERATURE)
            if waechter
            else GuiOwlConfig(model=gui_owl.gui_owl_model)
        )
        return GuiOwlDecider(
            owl_config, OpenAIChatClient(build_openai(gui_owl, owl_config)), PillowImageScaler()
        )
    if claude is None:
        msg = f"{KEY_VARIABLES[model]} fehlt oder ist ungültig"
        raise ValueError(msg)
    config = ClaudeConfig(model=model, toolset=toolset)
    return ClaudeDecider(
        config, AnthropicMessagesClient(build_anthropic(claude, config)), PillowImageScaler()
    )


def decider_for_task(
    model: ModelChoice,
    taskfile: TaskFile,
    task_path: Path,
    claude: ClaudeSettings | None,
    gui_owl: GuiOwlSettings | None,
    *,
    trace: Path | None = None,
    waechter: bool = False,
    ohne_plan: bool = False,
) -> Decider:
    """Decider für den CLI-Lauf einer Aufgabendatei, mit ihrem Plan (docs/SPEC-PLANER.md, 9).

    Mit `ohne_plan` werden die Plan-Schritte ignoriert: reiner Executor mit dem Aufgabenziel.
    Nur die Werte zum Angleichen des getippten Texts gelten dann noch (SPEC-PLANER, 16).
    """
    resolved = plan_for(taskfile, task_path)
    plan = None if ohne_plan else resolved
    decider = build_decider(model, taskfile.toolset, claude, gui_owl, plan=plan, waechter=waechter)
    if ohne_plan and resolved is not None and resolved.angleichen:
        decider = AlignDecider(decider, resolved.angleichen)
    return decider if trace is None else TraceDecider(decider, trace)


def _eval_main(args: argparse.Namespace) -> int:
    if args.eval_command == "report":
        directory: Path = args.directory
        if not directory.is_dir():
            print(f"Fehler: Ordner nicht gefunden: {directory}", file=sys.stderr)
            return 2
        runs = collect_runs(directory)
        write_report(runs, aggregate(runs), directory)
        return 0
    try:
        config = SeriesConfig(
            tasks=args.tasks,
            models=args.models,
            repeat=args.repeat,
            max_total_cost=args.max_total_cost,
            out=args.out,
            image=args.image,
            env_file=args.env_file,
        )
        run_series(
            config,
            docker=SubprocessDocker(),
            probe=lambda: probe_endpoint(GUI_OWL_PROBE_URL, timeout_s=5.0),
        )
    except PreflightError as error:
        print(f"Fehler: {error}", file=sys.stderr)
        return 1
    except ValueError as error:
        print(f"Fehler: {error}", file=sys.stderr)
        return 2
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    args = _parse(argv)
    if args.command == "eval":
        return _eval_main(args)
    if args.command == "plan":
        if args.plan_command == "from-recording":
            return _plan_from_recording_main(args)
        return _plan_main(args)
    if args.command == "record":
        return _record_main(args)
    if args.command == "trainingsdaten":
        return _trainingsdaten_main(args)
    if args.command == "ui":
        from click_agent.ui.live import serve

        claude = _claude_settings()
        gui_owl = _gui_owl_settings()
        return serve(  # pragma: no cover
            claude,
            gui_owl,
            models=available_models(claude, gui_owl),
            host=args.host,
            port=args.port,
            tasks=args.tasks,
            out=args.out,
            novnc=args.novnc,
        )
    model: ModelChoice = args.model
    claude = None
    gui_owl = None
    if model == "gui-owl":
        gui_owl = _gui_owl_settings()
        valid = gui_owl is not None
        hint = "GUI_OWL_API_KEY fehlt oder ist ungültig, oder GUI_OWL_BASE_URL ist nicht erlaubt"
    else:
        claude = _claude_settings()
        valid = claude is not None
        hint = f"{KEY_VARIABLES[model]} fehlt oder ist ungültig"
    if not valid:
        print(f"Fehler: {hint} (Umgebungsvariable prüfen).", file=sys.stderr)
        return 2
    try:
        taskfile = load_task_file(args.task_file)
    except ValueError as error:
        print(f"Fehler: {error}", file=sys.stderr)
        return 2
    if args.ohne_plan and args.waechter:
        print("Fehler: --ohne-plan und --waechter schließen sich aus.", file=sys.stderr)
        return 2
    if args.waechter:
        plan = plan_for(taskfile, args.task_file)
        if plan is None:
            print("Fehler: --waechter braucht eine Aufgabe mit Plan.", file=sys.stderr)
            return 2
        if not any(isinstance(s, GroundStep) and s.bereich is not None for s in plan.steps):
            print("Fehler: --waechter braucht im Plan mindestens einen bereich.", file=sys.stderr)
            return 2
    return _run_task(  # pragma: no cover
        args.out,
        model,
        claude,
        gui_owl,
        taskfile,
        args.task_file,
        args.trace,
        waechter=args.waechter,
        ohne_plan=args.ohne_plan,
    )


def make_environment(
    toolset: Toolset, cdp_url: str | None, screen: ScreenSize
) -> Environment:  # pragma: no cover  (verbindet echte Prozesse; läuft nur im Container)
    """Computer: X11. Browser: X11 für Eingaben und Bild, dazu der Baum über CDP (Abschnitt 8)."""
    x11 = X11Environment(SubprocessRunner(), screen)
    if toolset == "browser" and cdp_url is not None:
        return BrowserEnvironment(x11, CdpPageDriver(cdp_url))
    return x11


class _LfFileHandler(logging.FileHandler):
    """Schreibt Zeilen immer mit LF (auch unter Windows)."""

    def _open(self) -> io.TextIOWrapper:
        return open(
            self.baseFilename, "w", encoding=self.encoding, errors=self.errors, newline="\n"
        )


# Nicht testbar: startet ein Programm, nutzt Netzwerk und wartet; läuft nur im Container (e2e).
def _run_task(  # pragma: no cover
    out: Path,
    model: ModelChoice,
    claude: ClaudeSettings | None,
    gui_owl: GuiOwlSettings | None,
    taskfile: TaskFile,
    task_path: Path,
    trace: Path | None = None,
    waechter: bool = False,
    ohne_plan: bool = False,
) -> int:
    out.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("click_agent")
    previous_level = logger.level
    handler = _LfFileHandler(out / f"{taskfile.task.id}-agent.log", mode="w", encoding="utf-8")
    handler.setLevel(logging.INFO)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    try:
        return _run_task_logged(
            out, model, claude, gui_owl, taskfile, task_path, trace, waechter, ohne_plan
        )
    finally:
        logger.removeHandler(handler)
        handler.close()
        logger.setLevel(previous_level)


def _run_task_logged(  # pragma: no cover
    out: Path,
    model: ModelChoice,
    claude: ClaudeSettings | None,
    gui_owl: GuiOwlSettings | None,
    taskfile: TaskFile,
    task_path: Path,
    trace: Path | None,
    waechter: bool,
    ohne_plan: bool,
) -> int:
    cdp_url = taskfile.goal.cdp_url if isinstance(taskfile.goal, DomGoal) else None
    deps = RunnerDeps(
        decider=decider_for_task(
            model,
            taskfile,
            task_path,
            claude,
            gui_owl,
            trace=trace,
            waechter=waechter,
            ohne_plan=ohne_plan,
        ),
        environment=make_environment(taskfile.toolset, cdp_url, taskfile.task.screen),
        human=ConsoleHumanGate(),
        goal_check=build_goal_check(taskfile.goal, SubprocessRunner()),
        recorder=_LiveRecorder(JsonlRecorder(events_path(out, taskfile.task.id, datetime.now()))),
        clock=_MonotonicClock(),
    )
    task = task_for_run(taskfile, task_path, ohne_plan=ohne_plan)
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
            result = run(task, deps, RunConfig(budget=taskfile.budget))
        finally:
            _save_final_screenshot(out / f"{taskfile.task.id}-ende.png")
            _stop(process)
    print(format_summary(result))
    return 0 if result.state is RunState.ERFOLG else 1
