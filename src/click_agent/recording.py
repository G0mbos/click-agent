"""Gerüst Vorführung aufzeichnen (Recorder für menschliche Eingaben): nur Signaturen.

Ein Mensch führt eine Aufgabe in der Sandbox über interaktives noVNC vor. Aus seinen rohen
Maus- und Tastatureingaben entstehen rein mechanisch nummerierte Schritte als Text zum
Korrigieren. Kein Modellaufruf.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict

DEFAULT_RECORD_PORT = 6080


class RawEvent(BaseModel):
    """Ein rohes Eingabeereignis des Recorders (eine Zeile in `events.jsonl`)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    t: float
    kind: Literal["press", "key"]
    x: int | None = None
    y: int | None = None
    button: int | None = None
    bild: str | None = None
    keysym: str | None = None
    modifiers: frozenset[str] | None = None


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


def to_steps(events: Sequence[RawEvent]) -> list[Step]:
    raise NotImplementedError


def render_text(steps: Sequence[Step], *, bildbreite: int, bildhoehe: int) -> str:
    raise NotImplementedError


def parse_events_jsonl(text: str) -> list[RawEvent]:
    raise NotImplementedError


class RecordingSandbox(Protocol):
    """Sandbox mit interaktivem noVNC und laufendem Recorder."""

    def start(self, task_id: str) -> str:
        """Startet die Sandbox mit dem Startzustand der Aufgabe; gibt die noVNC-URL zurück."""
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


def record_flow(task_id: str, out: Path, deps: RecordDeps) -> int:
    """`click-agent record`: 0 bei Erfolg, 2 bei ungültiger Eingabe, sonst ungleich 0."""
    raise NotImplementedError


def record_docker_argv(task_id: str, *, image: str, container_name: str, port: int) -> list[str]:
    raise NotImplementedError


class DockerRecordingSandbox:  # pragma: no cover  (echte Container)
    def __init__(self, *, container_name: str, image: str, port: int = DEFAULT_RECORD_PORT) -> None:
        self.container_name = container_name
        self.image = image
        self.port = port

    def start(self, task_id: str) -> str:
        raise NotImplementedError

    def stop_recording(self) -> tuple[str, dict[str, bytes]]:
        raise NotImplementedError

    def close(self) -> None:
        raise NotImplementedError
