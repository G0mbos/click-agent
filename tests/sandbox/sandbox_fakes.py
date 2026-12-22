"""Fakes und Hilfen für die Sandbox-Tests (docs/SPEC-SANDBOX.md, Abschnitte 3 und 4).

- `FakeCommandRunner` erfüllt `CommandRunner` und zeichnet jeden Aufruf auf, ohne etwas zu starten.
- Testbilder entstehen nur in Funktionen, nie auf Modulebene.

Name `sandbox_fakes` statt `fakes`: Die Testverzeichnisse haben kein `__init__.py`, Modulnamen
müssen deshalb im ganzen Testbaum eindeutig sein.
"""

from __future__ import annotations

import io
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from PIL import Image
from PIL.PngImagePlugin import PngInfo

from click_agent.sandbox.commands import CommandError
from click_agent.sandbox.x11 import SCREENSHOT_COMMAND

type Argv = tuple[str, ...]


def png(
    width: int,
    height: int,
    color: tuple[int, int, int] = (40, 120, 200),
    *,
    compress_level: int = 6,
    text: dict[str, str] | None = None,
) -> bytes:
    """Ein einfarbiges RGB-PNG; Kompression und Text-Metadaten lassen sich wählen."""
    image = Image.new("RGB", (width, height), color)
    info = PngInfo()
    for key, value in (text or {}).items():
        info.add_text(key, value)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", compress_level=compress_level, pnginfo=info)
    return buffer.getvalue()


def png_with_pixel(
    width: int, height: int, xy: tuple[int, int], pixel: tuple[int, int, int]
) -> bytes:
    """Ein schwarzes RGB-PNG mit genau einem andersfarbigen Pixel."""
    image = Image.new("RGB", (width, height), (0, 0, 0))
    image.putpixel(xy, pixel)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def changing_screen(actions_done: int) -> bytes:
    """Standard-Bildschirm 64x40, dessen Farbe sich nach jedem ausgeführten Befehl ändert."""
    return png(64, 40, ((actions_done * 37) % 256, 80, 160))


def is_window_query(argv: Argv) -> bool:
    """Liest die Fenstertitel (xdotool … getwindowname); den genauen Befehl wählt der Code."""
    return bool(argv) and argv[0] == "xdotool" and "getwindowname" in argv


@dataclass(frozen=True)
class Call:
    argv: Argv
    timeout: float


@dataclass
class FakeCommandRunner:
    """Liefert Screenshots für `SCREENSHOT_COMMAND`, alle anderen Befehle liefern `b""`.

    - `screenshot(n)`: PNG-Bytes, `n` = Zahl der bisher ausgeführten Nicht-Screenshot-Befehle.
    - `screenshot_error` bzw. `command_error`: wird beim Screenshot bzw. bei jedem anderen
      Befehl geworfen.
    - `on_command`: wird für jeden Nicht-Screenshot-Befehl aufgerufen (simuliert das Programm).
    - Fenstertitel-Abfragen (`is_window_query`: xdotool mit `getwindowname`) liefern
      `window_names` bzw. werfen `window_error`. Sie zählen nicht als Befehl (`commands`), ändern
      den Bildschirm nicht und gehen nicht an `on_command`; sie stehen in `window_queries`.
    """

    screenshot: Callable[[int], bytes] = changing_screen
    screenshot_error: CommandError | None = None
    command_error: CommandError | None = None
    on_command: Callable[[Argv], None] | None = None
    window_names: bytes = b""
    window_error: CommandError | None = None
    calls: list[Call] = field(default_factory=list)

    @property
    def commands(self) -> list[Argv]:
        """Alle Aufrufe außer Screenshots und Fenstertitel-Abfragen, in Reihenfolge."""
        return [
            c.argv
            for c in self.calls
            if c.argv != SCREENSHOT_COMMAND and not is_window_query(c.argv)
        ]

    @property
    def window_queries(self) -> list[Call]:
        return [c for c in self.calls if is_window_query(c.argv)]

    @property
    def screenshot_calls(self) -> list[Call]:
        return [c for c in self.calls if c.argv == SCREENSHOT_COMMAND]

    def run(self, argv: Sequence[str], *, timeout: float) -> bytes:
        argv_tuple = tuple(argv)
        done = len(self.commands)
        self.calls.append(Call(argv_tuple, timeout))
        if argv_tuple == SCREENSHOT_COMMAND:
            if self.screenshot_error is not None:
                raise self.screenshot_error
            return self.screenshot(done)
        if is_window_query(argv_tuple):
            if self.window_error is not None:
                raise self.window_error
            return self.window_names
        if self.on_command is not None:
            self.on_command(argv_tuple)
        if self.command_error is not None:
            raise self.command_error
        return b""

    def run_detached(self, argv: Sequence[str], *, timeout: float) -> None:
        """Wie `run` ohne Ausgabe (docs/SPEC-RUECKFRAGE.md, Abschnitt 3)."""
        argv_tuple = tuple(argv)
        self.calls.append(Call(argv_tuple, timeout))
        if self.on_command is not None:
            self.on_command(argv_tuple)
        if self.command_error is not None:
            raise self.command_error


@dataclass
class RecordingSleep:
    """Ersatz für `time.sleep`, der nur aufzeichnet."""

    calls: list[float] = field(default_factory=list)

    def __call__(self, seconds: float) -> None:
        self.calls.append(seconds)


@dataclass
class FakeClock:
    """Fake-Uhr für das Warten nach Aktionen (docs/SPEC-ROBUSTHEIT.md, Abschnitt 2).

    Die Zeit läuft nur durch `sleep` weiter. `sleep` und `monotonic` werden als Callables an
    `X11Environment` übergeben. Jeder Sleep landet in `sleeps` und, falls gesetzt, in `events`.
    Nach `max_sleeps` Aufrufen bricht `sleep` mit `AssertionError` ab, damit eine Endlosschleife
    den Test scheitern lässt statt ihn hängen zu lassen.
    """

    now: float = 0.0
    sleeps: list[float] = field(default_factory=list)
    events: list[tuple[str, object]] | None = None
    max_sleeps: int = 10_000

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        if self.events is not None:
            self.events.append(("sleep", seconds))
        if len(self.sleeps) > self.max_sleeps:
            raise AssertionError("zu viele Sleeps: Warten endet nicht")
        self.now += seconds

    def monotonic(self) -> float:
        return self.now


@dataclass
class ScreenSequence:
    """Screenshot-Quelle für `FakeCommandRunner`: liefert `images` der Reihe nach, zyklisch.

    Zählt die Screenshots, protokolliert sie in `events` (falls gesetzt) und bricht nach
    `max_shots` mit `AssertionError` ab (Schutz gegen Endlosschleifen).
    """

    images: Sequence[bytes]
    events: list[tuple[str, object]] | None = None
    max_shots: int = 10_000
    shots: int = 0

    def __call__(self, _commands_done: int) -> bytes:
        index = self.shots
        self.shots += 1
        if self.events is not None:
            self.events.append(("screenshot", index))
        if self.shots > self.max_shots:
            raise AssertionError("zu viele Screenshots: Warten endet nicht")
        return self.images[index % len(self.images)]
