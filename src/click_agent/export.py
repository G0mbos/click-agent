"""Export der Lauf-Aufzeichnungen ins ms-swift-Trainingsformat (docs/SPEC-TRAININGSDATEN.md, 6).

Liest je Lauf `trace/` und die Ereignisdatei, prüft den Lauf gegen Aufgabe und Plan (Filter B)
und schreibt `train.jsonl`, `images/<id>/NNN.png` und `bericht.json`. Ein Lauf, der den Filter
nicht besteht, wird mit Grund verworfen; die übrigen laufen weiter. Die Nachrichten baut dieselbe
Funktion wie der GUI-Owl-Adapter (`build_messages`), damit Training und Einsatz übereinstimmen.
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from itertools import pairwise
from pathlib import Path
from typing import Final

from pydantic import BaseModel, ConfigDict, TypeAdapter, ValidationError

from click_agent.core.protocols import StepOutcome, StepRecord
from click_agent.deciders.gui_owl import (
    GuiOwlConfig,
    StepMemory,
    _map_action,
    build_messages,
    parse_reply,
    to_coordinate,
    wait_reply,
    wait_text,
)
from click_agent.deciders.image_scaler import ImageScaleError, PillowImageScaler
from click_agent.domain.actions import (
    MODIFIERS,
    Action,
    Click,
    Finish,
    Key,
    TypeText,
    Wait,
)
from click_agent.domain.geometry import ScreenGeometry
from click_agent.domain.task import ScreenSize
from click_agent.planfile import (
    ClickStep,
    DoubleClickStep,
    KeyStep,
    Plan,
    PlanError,
    TypeTextStep,
    WaitStep,
    load_plan_file,
)
from click_agent.taskfile import TaskFile
from click_agent.trace import one_line

_IMAGE_TAG: Final = "<image>"
_IMAGE_NAME: Final = re.compile(r"[0-9]{3,}\.png")
_ACTION: Final[TypeAdapter[Action]] = TypeAdapter(Action)


class ExportError(ValueError):
    """Eingabeordner fehlen oder sind ungültig, oder der Ausgabeordner ist nicht leer."""


class ExportReport(BaseModel):
    """Ergebnis des Exports: verwendete Läufe (sortiert), verworfene mit Grund, Anzahl Beispiele."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    verwendet: list[str]
    verworfen: dict[str, str]
    beispiele: int


class _RejectedError(Exception):
    """Der Lauf besteht den Filter nicht; die Meldung ist der Grund im Bericht."""


class _TraceLine(BaseModel):
    model_config = ConfigDict(extra="ignore")

    step: int
    image: str
    goal: str
    action: Action
    rationale: str


class _EventLine(BaseModel):
    model_config = ConfigDict(extra="ignore")

    event: str
    to_state: str


class _Example(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    messages: list[dict[str, str | bool]]
    images: list[str]


class _Run(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    examples: list[_Example]
    pictures: dict[str, bytes]  # Pfad relativ zu `out` -> PNG


# --- Einlesen und Filter -----------------------------------------------------------------------


def _check_goal_met(run_dir: Path) -> None:
    files = sorted(run_dir.glob("events-*.jsonl"))
    if len(files) != 1:
        raise _RejectedError(f"genau eine Ereignisdatei erwartet, gefunden: {len(files)}")
    lines = [line for line in files[0].read_text(encoding="utf-8").splitlines() if line.strip()]
    if not lines:
        raise _RejectedError("Ereignisdatei ist leer")
    last = _EventLine.model_validate_json(lines[-1])
    for line in lines[:-1]:
        _EventLine.model_validate_json(line)
    if last.event != "goal_met" or last.to_state != "erfolg":
        raise _RejectedError("letztes Ereignis ist nicht goal_met/erfolg")


def _read_trace(trace_dir: Path) -> list[_TraceLine]:
    lines = (trace_dir / "trace.jsonl").read_text(encoding="utf-8").splitlines()
    trace = [_TraceLine.model_validate_json(line) for line in lines if line.strip()]
    if not trace:
        raise _RejectedError("trace.jsonl ist leer")
    numbers = [line.step for line in trace]
    if any(a >= b for a, b in pairwise(numbers)):
        raise _RejectedError("Schrittnummern im Trace steigen nicht streng")
    for line in trace:
        if _IMAGE_NAME.fullmatch(line.image) is None:
            raise _RejectedError("ungültiger Bildname im Trace")
    return trace


def _load_plan(task: TaskFile, plaene: Path) -> tuple[str, Plan]:
    if task.plan is None:
        raise _RejectedError("Aufgabe hat keinen Plan")
    plan = load_plan_file(plaene / task.plan.file).plans.get(task.plan.name)
    if plan is None:
        raise _RejectedError("Plan nicht in der Plandatei")
    if plan.quelle != "nutzer":
        raise _RejectedError("Plan hat nicht die Herkunft quelle: nutzer")
    return task.plan.name, plan


def _action_text(rationale: str, prefix: str) -> str:
    """Text hinter `prefix` (ohne `: `); `_RejectedError`, wenn der Präfix nicht stimmt."""
    if not rationale.startswith(prefix):
        raise _RejectedError("rationale folgt nicht dem Plan")
    rest = rationale[len(prefix) :]
    if not rest:
        return ""
    if not rest.startswith(":"):
        raise _RejectedError("rationale folgt nicht dem Plan")
    return rest[1:].strip()


def _kind_matches(step: object, action: Action) -> bool:
    match step:
        case ClickStep() | DoubleClickStep():
            count = 1 if isinstance(step, ClickStep) else 2
            if not (
                isinstance(action, Click) and action.button == "left" and action.count == count
            ):
                return False
            if step.bereich is None:
                return True
            x1, y1, x2, y2 = step.bereich
            return x1 <= action.point.x <= x2 and y1 <= action.point.y <= y2
        case TypeTextStep():
            return isinstance(action, TypeText)
        case KeyStep():
            return isinstance(action, Key)
        case WaitStep():
            return isinstance(action, Wait)
        case _:
            return isinstance(action, Finish) and action.claimed == "success"


def _reply(action: Action, text: str, screen: ScreenSize) -> str:
    """Mechanische Antwort `Action: …` + `<tool_call>` zu einer aufgezeichneten Aktion."""
    arguments: dict[str, object]
    if isinstance(action, Wait):
        return wait_reply(action)
    if isinstance(action, Click):
        x, y = to_coordinate(action.point, screen)
        name = "double_click" if action.count == 2 else "left_click"
        arguments = {"action": name, "coordinate": [x, y]}
    elif isinstance(action, TypeText):
        arguments = {"action": "type", "text": action.text}
    elif isinstance(action, Key):
        # Modifier zuerst wie beim Drücken; `Key` selbst sortiert alphabetisch.
        keys = [m for m in MODIFIERS if m in action.keys]
        keys += [k for k in action.keys if k not in MODIFIERS]
        arguments = {"action": "key", "keys": keys}
    else:
        arguments = {"action": "terminate", "status": "success"}
    call = {"name": "computer_use", "arguments": arguments}
    return f"Action: {text}\n<tool_call>\n{json.dumps(call, ensure_ascii=False)}\n</tool_call>"


def _check_roundtrip(reply: str, text: str, action: Action, screen: ScreenSize) -> None:
    """Die Antwort muss mit dem Adapter genau die aufgezeichnete Aktion ergeben."""
    try:
        parsed = parse_reply(reply)
        mapped, _ = _map_action(parsed, screen, None)
    except ValueError:
        raise _RejectedError("Antwort ergibt nicht die aufgezeichnete Aktion") from None
    same = (
        mapped.claimed == action.claimed
        if isinstance(mapped, Finish) and isinstance(action, Finish)
        else mapped == action
    )
    if parsed.action_text != text or parsed.extra_calls or not same:
        raise _RejectedError("Antwort ergibt nicht die aufgezeichnete Aktion")


def _steps_of(
    trace: Sequence[_TraceLine], task: TaskFile, plan_name: str, plan: Plan
) -> list[tuple[_TraceLine, str, str]]:
    """Prüft Trace gegen Plan; liefert je Schritt (Zeile, Action-Text, Antwort)."""
    count = len(plan.steps)
    if len(trace) != count + 1:
        raise _RejectedError("Schrittzahl passt nicht zum Plan")
    screen = task.task.screen
    result: list[tuple[_TraceLine, str, str]] = []
    for index, line in enumerate(trace):
        if line.goal != task.task.goal:
            raise _RejectedError("Ziel im Trace weicht von der Aufgabe ab")
        if index < count:
            step: object = plan.steps[index]
            prefix = f"Plan {plan_name}, Schritt {index + 1}/{count}"
        else:
            step = None
            prefix = f"Plan {plan_name}, Ende"
        text = _action_text(line.rationale, prefix)
        if not _kind_matches(step, line.action):
            raise _RejectedError(f"Aktion passt nicht zum Plan-Schritt {index + 1}")
        if isinstance(line.action, Wait):
            text = wait_text(line.action)
        if not text:
            raise _RejectedError(f"leerer Action-Text bei Schritt {index + 1}")
        try:
            reply = _reply(line.action, text, screen)
        except ValueError:
            raise _RejectedError(
                f"Klickpunkt bei Schritt {index + 1} nicht exakt erreichbar"
            ) from None
        _check_roundtrip(reply, text, line.action, screen)
        result.append((line, text, reply))
    return result


# --- Format ------------------------------------------------------------------------------------


def _swift(message: dict[str, object]) -> dict[str, str | bool]:
    """Eine Nachricht des Adapters ins ms-swift-Format: Inhalt als String, Bild als `<image>`."""
    content = message["content"]
    role = str(message["role"])
    if isinstance(content, str):
        return {"role": role, "content": content}
    text = ""
    assert isinstance(content, list)  # noqa: S101  (Aufbau von build_messages)
    for part in content:
        text += _IMAGE_TAG if part["type"] == "image_url" else str(part["text"])
    return {"role": role, "content": text}


def _examples(
    run_id: str,
    steps: Sequence[_TraceLine],
    goal: str,
    scaled: list[bytes],
    texts: list[str],
    replies: list[str],
) -> list[_Example]:
    config = GuiOwlConfig()
    names = [f"images/{run_id}/{line.image}" for line in steps]
    examples: list[_Example] = []
    for k in range(len(steps)):
        memory = [
            StepMemory(image=scaled[i], raw=replies[i], action_text=texts[i]) for i in range(k)
        ]
        history = [
            StepRecord(step=i + 1, action=steps[i].action, outcome=StepOutcome.EXECUTED, detail="")
            for i in range(k)
        ]
        built = build_messages(
            goal=goal,
            steps=memory,
            history=history,
            png=scaled[k],
            hint=None,
            image_window=config.image_window,
        )
        messages = [_swift(m) for m in built]
        for original, converted in zip(built, messages, strict=True):
            if original["role"] == "assistant":
                converted["loss"] = False
        messages.append({"role": "assistant", "content": replies[k], "loss": True})
        used = sum(str(m["content"]).count(_IMAGE_TAG) for m in messages)
        examples.append(_Example(messages=messages, images=names[k + 1 - used : k + 1]))
    return examples


def _process(run_dir: Path, aufgaben: Path, plaene: Path) -> _Run:
    run_id = run_dir.name
    _check_goal_met(run_dir)
    task = TaskFile.model_validate_json((aufgaben / f"{run_id}.json").read_text(encoding="utf-8"))
    plan_name, plan = _load_plan(task, plaene)
    trace = _read_trace(run_dir / "trace")
    steps = _steps_of(trace, task, plan_name, plan)
    geometry = ScreenGeometry.for_screen(task.task.screen)
    scaler = PillowImageScaler()
    scaled = [
        scaler.scale((run_dir / "trace" / line.image).read_bytes(), geometry.image)
        for line, _, _ in steps
    ]
    examples = _examples(
        run_id,
        trace,
        task.task.goal,
        scaled,
        [text for _, text, _ in steps],
        [reply for _, _, reply in steps],
    )
    pictures = {
        f"images/{run_id}/{line.image}": png for line, png in zip(trace, scaled, strict=True)
    }
    return _Run(examples=examples, pictures=pictures)


# --- Öffentliche Schnittstelle -----------------------------------------------------------------


def _check_folders(laeufe: Path, aufgaben: Path, plaene: Path, out: Path) -> None:
    for name, folder in (("laeufe", laeufe), ("aufgaben", aufgaben), ("plaene", plaene)):
        if not folder.is_dir():
            msg = f"Eingabeordner {name} ist kein Ordner: {folder}"
            raise ExportError(msg)
    if out.is_file():
        msg = f"Ausgabeordner ist eine Datei: {out}"
        raise ExportError(msg)
    if out.is_dir() and any(out.iterdir()):
        msg = f"Ausgabeordner ist nicht leer: {out}"
        raise ExportError(msg)


def export_runs(laeufe: Path, aufgaben: Path, plaene: Path, out: Path) -> ExportReport:
    """Schreibt `train.jsonl`, `images/<id>/NNN.png` und `bericht.json` nach `out`."""
    _check_folders(laeufe, aufgaben, plaene, out)
    used: dict[str, _Run] = {}
    dropped: dict[str, str] = {}
    for run_dir in sorted(p for p in laeufe.iterdir() if p.is_dir()):
        try:
            used[run_dir.name] = _process(run_dir, aufgaben, plaene)
        except _RejectedError as error:
            dropped[run_dir.name] = str(error)
        except (OSError, ValueError, ValidationError, PlanError, ImageScaleError) as error:
            dropped[run_dir.name] = f"Datei fehlt oder ist ungültig ({type(error).__name__})"
    report = ExportReport(
        verwendet=list(used),
        verworfen=dropped,
        beispiele=sum(len(run.examples) for run in used.values()),
    )
    out.mkdir(parents=True, exist_ok=True)
    lines: list[str] = []
    for run in used.values():
        for path, data in run.pictures.items():
            target = out / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        lines.extend(
            one_line(json.dumps(example.model_dump(), ensure_ascii=False))
            for example in run.examples
        )
    with (out / "train.jsonl").open("w", encoding="utf-8", newline="\n") as train:
        train.writelines(f"{line}\n" for line in lines)
    (out / "bericht.json").write_text(
        json.dumps(report.model_dump(mode="json"), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return report
