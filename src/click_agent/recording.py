"""Gerüst Vorführung aufzeichnen (Recorder für menschliche Eingaben): nur Signaturen.

Ein Mensch führt eine Aufgabe in der Sandbox über interaktives noVNC vor. Aus seinen rohen
Maus- und Tastatureingaben entstehen rein mechanisch nummerierte Schritte als Text zum
Korrigieren. Kein Modellaufruf.
"""

from __future__ import annotations

import json
import re
import subprocess
import tempfile
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from click_agent.generator import STARTZUSTAENDE
from click_agent.taskfile import load_task_file

DEFAULT_RECORD_PORT = 6080
CONTAINER_PORT = 6080  # noVNC-Server im Container (sandbox/tools/record_server.py)

_TASK_ID = re.compile(r"[a-z0-9-]+")
_IMAGE_NAME = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9_.-]*\.png")
_MODIFIERS = ("ctrl", "alt", "shift", "super")  # Reihenfolge im Text, z. B. ctrl+alt+shift+x
_DOUBLE_CLICK_SECONDS = 0.5
_DOUBLE_CLICK_PIXELS = 4
_SCROLL_PIXELS = 20

HEADER = (
    "# Vorführung barbuchung \u2013 automatisch aus Eingaben erzeugt, bitte prüfen und ergänzen\n"
    "# Platzhalter: {datum} {betrag} {text} {beleg} {gegenkonto}\n"
    "\n"
)


class RawEvent(BaseModel):
    """Ein rohes Eingabeereignis des Recorders (eine Zeile in `events.jsonl`)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    t: float = Field(ge=0, allow_inf_nan=False)
    kind: Literal["press", "key"]
    x: int | None = Field(default=None, ge=0)
    y: int | None = Field(default=None, ge=0)
    button: int | None = None
    bild: str | None = None
    keysym: str | None = None
    modifiers: frozenset[str] | None = None

    @field_validator("modifiers")
    @classmethod
    def _known_modifiers(cls, value: frozenset[str] | None) -> frozenset[str] | None:
        if value is not None and not value <= set(_MODIFIERS):
            msg = "unbekannter Modifier"
            raise ValueError(msg)
        return value

    @model_validator(mode="after")
    def _fields_match_kind(self) -> Self:
        press = (self.x, self.y, self.button)
        key = (self.keysym, self.modifiers)
        if self.kind == "press":
            if any(v is None for v in press) or any(v is not None for v in key):
                msg = "press braucht x, y, button und kein keysym/modifiers"
                raise ValueError(msg)
        elif any(v is None for v in key) or any(v is not None for v in (*press, self.bild)):
            msg = "key braucht keysym und modifiers und keine Mausfelder"
            raise ValueError(msg)
        return self


class Step(BaseModel):
    """Ein Schritt der Vorführung, wie er im Text zum Korrigieren erscheint."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: Literal["click", "double_click", "right_click", "scroll", "key", "type"]
    x: int | None = None
    y: int | None = None
    bild: str | None = None
    richtung: Literal["up", "down"] | None = None
    anzahl: int | None = None
    keys: str | None = None
    text: str | None = None


# --- Tasten ---------------------------------------------------------------------------------------

_MODIFIER_KEYSYMS = frozenset(
    {
        "Control_L",
        "Control_R",
        "Shift_L",
        "Shift_R",
        "Alt_L",
        "Alt_R",
        "Super_L",
        "Super_R",
        "Meta_L",
        "Meta_R",
        "Hyper_L",
        "Hyper_R",
        "ISO_Level3_Shift",
        "ISO_Level5_Shift",
        "Mode_switch",
        "Caps_Lock",
        "Shift_Lock",
        "Num_Lock",
        "Scroll_Lock",
    }
)

_NAMED_CHARS: dict[str, str] = {
    "space": " ",
    "exclam": "!",
    "quotedbl": '"',
    "numbersign": "#",
    "dollar": "$",
    "percent": "%",
    "ampersand": "&",
    "apostrophe": "'",
    "parenleft": "(",
    "parenright": ")",
    "asterisk": "*",
    "plus": "+",
    "comma": ",",
    "minus": "-",
    "period": ".",
    "slash": "/",
    "colon": ":",
    "semicolon": ";",
    "less": "<",
    "equal": "=",
    "greater": ">",
    "question": "?",
    "at": "@",
    "bracketleft": "[",
    "backslash": "\\",
    "bracketright": "]",
    "asciicircum": "^",
    "underscore": "_",
    "grave": "`",
    "braceleft": "{",
    "bar": "|",
    "braceright": "}",
    "asciitilde": "~",
    "section": "\u00a7",
    "degree": "\u00b0",
    "acute": "\u00b4",
    "EuroSign": "\u20ac",
    "adiaeresis": "\u00e4",
    "Adiaeresis": "\u00c4",
    "odiaeresis": "\u00f6",
    "Odiaeresis": "\u00d6",
    "udiaeresis": "\u00fc",
    "Udiaeresis": "\u00dc",
    "ssharp": "\u00df",
    "eacute": "\u00e9",
    "egrave": "\u00e8",
    "agrave": "\u00e0",
    "aacute": "\u00e1",
    "ccedilla": "\u00e7",
    "KP_Decimal": ".",
    "KP_Add": "+",
    "KP_Subtract": "-",
    "KP_Multiply": "*",
    "KP_Divide": "/",
    **{f"KP_{digit}": str(digit) for digit in range(10)},
}


def _printable(keysym: str) -> str | None:
    """Das Zeichen, das die Taste tippt; `None` bei Tasten wie Tab oder F4."""
    if len(keysym) == 1 and keysym.isascii() and keysym.isalnum():
        return keysym
    return _NAMED_CHARS.get(keysym)


def _key_name(keysym: str, modifiers: frozenset[str]) -> str:
    mods = set(modifiers)
    if keysym == "ISO_Left_Tab":
        keysym = "Tab"
        mods.add("shift")
    if len(keysym) == 1 and keysym.isalpha():
        keysym = keysym.lower()
    return "+".join([*(m for m in _MODIFIERS if m in mods), keysym])


# --- Schritte -------------------------------------------------------------------------------------


class _Builder:
    """Sammelt Schritte; merkt sich Text und letztes Mausereignis zum Zusammenfassen."""

    def __init__(self) -> None:
        self.steps: list[Step] = []
        self.text = ""
        self._click: tuple[float, int, int] | None = None  # letzter einzelner Linksklick
        self._scroll: tuple[int, int] | None = None  # Ankerposition des letzten Scrollens

    def _break(self) -> None:
        self._click = None
        self._scroll = None

    def flush(self) -> None:
        if self.text:
            self.steps.append(Step(kind="type", text=self.text))
            self.text = ""

    def add_step(self, step: Step) -> None:
        self.flush()
        self._break()
        self.steps.append(step)

    def key(self, event: RawEvent) -> None:
        keysym = event.keysym or ""
        modifiers = event.modifiers or frozenset()
        if keysym in _MODIFIER_KEYSYMS:
            return
        self._break()
        char = _printable(keysym)
        plain = not (modifiers - {"shift"})
        if char is not None and plain:
            self.text += char
        elif keysym == "BackSpace" and plain and self.text:
            self.text = self.text[:-1]
        else:
            self.add_step(Step(kind="key", keys=_key_name(keysym, modifiers)))

    def press(self, event: RawEvent) -> None:
        x, y, button = event.x or 0, event.y or 0, event.button
        if button in (4, 5):
            direction: Literal["up", "down"] = "up" if button == 4 else "down"
            anchor = self._scroll
            if (
                anchor is not None
                and self.steps[-1].richtung == direction
                and abs(x - anchor[0]) <= _SCROLL_PIXELS
                and abs(y - anchor[1]) <= _SCROLL_PIXELS
            ):
                last = self.steps[-1]
                self.steps[-1] = last.model_copy(update={"anzahl": (last.anzahl or 0) + 1})
                return
            self.add_step(
                Step(kind="scroll", x=x, y=y, bild=event.bild, richtung=direction, anzahl=1)
            )
            self._scroll = (x, y)
        elif button == 3:
            self.add_step(Step(kind="right_click", x=x, y=y, bild=event.bild))
        elif button == 1:
            previous = self._click
            if (
                previous is not None
                and event.t - previous[0] <= _DOUBLE_CLICK_SECONDS
                and abs(x - previous[1]) <= _DOUBLE_CLICK_PIXELS
                and abs(y - previous[2]) <= _DOUBLE_CLICK_PIXELS
            ):
                self.steps[-1] = self.steps[-1].model_copy(update={"kind": "double_click"})
                self._break()
                return
            self.add_step(Step(kind="click", x=x, y=y, bild=event.bild))
            self._click = (event.t, x, y)
        else:
            self._break()  # mittlere Taste und Seitentasten: kein Schritt


def to_steps(events: Sequence[RawEvent]) -> list[Step]:
    """Wandelt rohe Eingaben rein mechanisch in Schritte um (kein Modell beteiligt)."""
    builder = _Builder()
    last_t = 0.0
    for event in events:
        if event.t < last_t:
            msg = "Ereignisse sind nicht nach Zeit sortiert"
            raise ValueError(msg)
        last_t = event.t
        if event.kind == "key":
            builder.key(event)
        else:
            builder.press(event)
    builder.flush()
    return builder.steps


# --- Text zum Korrigieren -------------------------------------------------------------------------

_ACTION_NAMES = {
    "click": "Klick",
    "double_click": "Doppelklick",
    "right_click": "Rechtsklick",
    "scroll": "Scrollen",
    "key": "Taste",
    "type": "Text",
}


def _target(step: Step, number: int, width: int, height: int) -> str:
    if step.kind in ("key", "type"):
        if step.kind == "key":
            if not step.keys:
                msg = f"Schritt {number}: Taste fehlt"
                raise ValueError(msg)
            return step.keys
        if step.text is None or any(ord(char) < 0x20 for char in step.text):
            msg = f"Schritt {number}: Text fehlt oder enthält Steuerzeichen"
            raise ValueError(msg)
        return json.dumps(step.text, ensure_ascii=False)
    if step.x is None or step.y is None or not (0 <= step.x < width and 0 <= step.y < height):
        msg = f"Schritt {number}: Koordinaten liegen außerhalb des Bildes ({width}x{height})"
        raise ValueError(msg)
    place = f"(x={step.x}, y={step.y})"
    if step.kind == "scroll":
        word = "hoch" if step.richtung == "up" else "runter"
        return f"{word} \u00d7{step.anzahl} bei {place}"
    if step.bild is not None:
        return f"{place} \u2013 Bild {step.bild}"
    return place


def render_text(steps: Sequence[Step], *, bildbreite: int, bildhoehe: int) -> str:
    lines = [HEADER]
    for number, step in enumerate(steps, start=1):
        target = _target(step, number, bildbreite, bildhoehe)
        lines.append(f"{number}. Aktion: {_ACTION_NAMES[step.kind]}\n")
        lines.append(f"   Ziel: {target}\n")
        lines.append("   Action:\n")
    return "".join(lines)


def parse_events_jsonl(text: str) -> list[RawEvent]:
    """Liest `events.jsonl`; Fehler nennen nur die Zeilennummer, nie den Inhalt."""
    events: list[RawEvent] = []
    for number, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            events.append(RawEvent.model_validate_json(line))
        except ValueError:
            msg = f"events.jsonl: Zeile {number} ist kein gültiges Ereignis"
            raise ValueError(msg) from None
    return events


# --- Ablauf ---------------------------------------------------------------------------------------


class RecordingSandbox(Protocol):
    """Sandbox mit interaktivem noVNC und laufendem Recorder."""

    def start(self, task_id: str, startzustand: str | None = None) -> str:
        """Startet die Sandbox (optional mit benanntem Startzustand); gibt die noVNC-URL zurück."""
        ...

    def stop_recording(self) -> tuple[str, dict[str, bytes]]:
        """Stoppt den Recorder; gibt `events.jsonl` als Text und die Bilder (Name → Bytes)."""
        ...

    def close(self) -> None:
        """Stoppt den Container (auch mehrfach aufrufbar)."""
        ...


@dataclass(frozen=True)
class RecordDeps:
    sandbox: RecordingSandbox
    wait: Callable[[str], object]
    show: Callable[[str], None]
    tasks_dir: Path


def _collect(
    sandbox: RecordingSandbox, deps: RecordDeps, task_id: str, startzustand: str | None
) -> tuple[str, dict[str, bytes]] | int:
    """Startet, wartet auf Enter und holt die Aufnahme; schließt den Container immer."""
    try:
        url = sandbox.start(task_id, startzustand)
        deps.show(f"Vorführung im Browser öffnen: {url}")
        deps.wait("Wenn du fertig bist, hier Enter drücken (stoppt die Aufnahme): ")
        return sandbox.stop_recording()
    except KeyboardInterrupt:
        deps.show("Abgebrochen; es wird nichts gespeichert.")
        return 130
    except Exception as error:  # Docker, Netz, Eingabe: Typ nennen, keine Details
        deps.show(f"Fehler bei der Aufnahme ({type(error).__name__}); es wird nichts gespeichert.")
        return 1
    finally:
        sandbox.close()


def record_flow(task_id: str, out: Path, deps: RecordDeps, startzustand: str | None = None) -> int:
    """`click-agent record`: 0 bei Erfolg, 2 bei ungültiger Eingabe, sonst ungleich 0."""
    if _TASK_ID.fullmatch(task_id) is None:
        deps.show("Fehler: Aufgaben-ID ungültig (erlaubt: a-z, 0-9, -).")
        return 2
    if startzustand is not None and startzustand not in STARTZUSTAENDE:
        deps.show("Fehler: Startzustand ungültig (aufgeklappt, kasse-offen, fremdes-konto).")
        return 2
    try:
        taskfile = load_task_file(deps.tasks_dir / f"{task_id}.json")
    except ValueError as error:
        deps.show(f"Fehler: Aufgabe {task_id} nicht nutzbar: {error}")
        return 2
    if out.exists() or out.is_symlink():
        deps.show(f"Fehler: {out} existiert schon (wird nie überschrieben).")
        return 2
    collected = _collect(deps.sandbox, deps, task_id, startzustand)
    if isinstance(collected, int):
        return collected
    events_text, bilder = collected
    out.mkdir(parents=True)
    (out / "events.jsonl").write_text(events_text, encoding="utf-8")  # die Rohdaten bleiben immer
    if any(_IMAGE_NAME.fullmatch(name) is None for name in bilder):
        deps.show("Fehler: Bildname ungültig; Bilder wurden nicht gespeichert.")
        return 1
    for name, data in bilder.items():
        (out / name).write_bytes(data)
    try:
        text = render_text(
            to_steps(parse_events_jsonl(events_text)),
            bildbreite=taskfile.task.screen.width,
            bildhoehe=taskfile.task.screen.height,
        )
    except ValueError as error:
        deps.show(f"Fehler: {error} (events.jsonl bleibt erhalten).")
        return 1
    (out / "schritte.txt").write_text(text, encoding="utf-8")
    deps.show(f"Fertig: {out / 'schritte.txt'} prüfen und korrigieren.")
    return 0


def record_docker_argv(
    task_id: str,
    *,
    image: str,
    container_name: str,
    port: int,
    startzustand: str | None = None,
) -> list[str]:
    """Container im Hintergrund; Port nur auf 127.0.0.1, keine Keys, keine Rechte."""
    return [
        "docker",
        "run",
        "--rm",
        "-d",
        "--name",
        container_name,
        "--security-opt",
        "no-new-privileges",
        "-p",
        f"127.0.0.1:{port}:{CONTAINER_PORT}",
        image,
        "record",
        task_id,
        *([] if startzustand is None else [startzustand]),
    ]


def _docker(
    *args: str, timeout: float = 60.0
) -> subprocess.CompletedProcess[str]:  # pragma: no cover
    return subprocess.run(  # noqa: S603  (feste Argumentliste, keine Shell)
        ["docker", *args],  # noqa: S607  (docker aus dem PATH)
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


class DockerRecordingSandbox:  # pragma: no cover  (echte Container)
    def __init__(self, *, container_name: str, image: str, port: int = DEFAULT_RECORD_PORT) -> None:
        self.container_name = container_name
        self.image = image
        self.port = port

    def _exec(self, *command: str) -> subprocess.CompletedProcess[str]:
        return _docker("exec", self.container_name, *command)

    def _wait_for(self, marker: str, seconds: float) -> bool:
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if self._exec("test", "-f", marker).returncode == 0:
                return True
            time.sleep(1.0)
        return False

    def start(self, task_id: str, startzustand: str | None = None) -> str:
        argv = record_docker_argv(
            task_id,
            image=self.image,
            container_name=self.container_name,
            port=self.port,
            startzustand=startzustand,
        )
        started = _docker(*argv[1:], timeout=120.0)
        if started.returncode != 0:
            msg = "docker run ist fehlgeschlagen"
            raise RuntimeError(msg)
        if not self._wait_for("/tmp/record_ready", 90.0):  # noqa: S108  (Pfad im Container)
            msg = "Recorder im Container wurde nicht bereit"
            raise RuntimeError(msg)
        return f"http://127.0.0.1:{self.port}/vnc.html?autoconnect=1"

    def stop_recording(self) -> tuple[str, dict[str, bytes]]:
        self._exec("sh", "-c", 'kill -TERM "$(cat /tmp/record_input.pid)"')
        if not self._wait_for("/out/record/done", 30.0):
            msg = "Recorder hat nicht sauber beendet"
            raise RuntimeError(msg)
        with tempfile.TemporaryDirectory() as tmp:
            copied = _docker("cp", f"{self.container_name}:/out/record/.", tmp)
            if copied.returncode != 0:
                msg = "docker cp ist fehlgeschlagen"
                raise RuntimeError(msg)
            folder = Path(tmp)
            events = (folder / "events.jsonl").read_text(encoding="utf-8")
            bilder = {path.name: path.read_bytes() for path in sorted(folder.glob("*.png"))}
        return events, bilder

    def close(self) -> None:
        _docker("rm", "-f", self.container_name, timeout=30.0)
