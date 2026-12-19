"""X11-Umgebung mit xdotool (Spezifikation: docs/SPEC-SANDBOX.md, Abschnitt 4)."""

from __future__ import annotations

import hashlib
import io
import math
import time
from collections.abc import Callable

from PIL import Image

from click_agent.core.protocols import ExecutionError, Observation
from click_agent.domain.actions import (
    Click,
    Drag,
    ExecutableAction,
    Key,
    Scroll,
    TypeText,
    Wait,
)
from click_agent.domain.task import ScreenSize
from click_agent.sandbox.commands import CommandError, CommandRunner

SCREENSHOT_COMMAND: tuple[str, ...] = ("import", "-window", "root", "png:-")

WINDOW_TITLES_COMMAND: tuple[str, ...] = (
    "xdotool",
    "search",
    "--onlyvisible",
    "--name",
    ".",
    "getwindowname",
    "%@",
)
# Meldung von SubprocessRunner bei Exit-Code 1 und leerem stderr (xdotool: kein Fenster gefunden).
_NOTHING_FOUND = "xdotool: Exit-Code 1: "

_LETTERS_DIGITS = "abcdefghijklmnopqrstuvwxyz0123456789"

XDOTOOL_KEYS: dict[str, str] = {
    **{c: c for c in _LETTERS_DIGITS},
    **{f"f{n}": f"F{n}" for n in range(1, 25)},
    "enter": "Return",
    "tab": "Tab",
    "space": "space",
    "backspace": "BackSpace",
    "delete": "Delete",
    "escape": "Escape",
    "insert": "Insert",
    "home": "Home",
    "end": "End",
    "pageup": "Prior",
    "pagedown": "Next",
    "up": "Up",
    "down": "Down",
    "left": "Left",
    "right": "Right",
    "ctrl": "ctrl",
    "alt": "alt",
    "shift": "shift",
    "super": "super",
    "capslock": "Caps_Lock",
    "printscreen": "Print",
    "menu": "Menu",
    "plus": "plus",
    "minus": "minus",
    "comma": "comma",
    "period": "period",
    "slash": "slash",
}


_BUTTONS = {"left": "1", "middle": "2", "right": "3"}
_MODIFIERS = ("ctrl", "alt", "shift", "super")
_XDOTOOL = "xdotool"


def _chord(keys: tuple[str, ...]) -> str:
    unknown = [k for k in keys if k not in XDOTOOL_KEYS]
    if unknown:
        raise ValueError(f"Unbekannte Taste: {unknown[0]!r}")
    modifiers = [m for m in _MODIFIERS if m in keys]
    others = [k for k in keys if k not in _MODIFIERS]
    return "+".join(XDOTOOL_KEYS[k] for k in (*modifiers, *others))


def xdotool_commands(action: ExecutableAction) -> tuple[tuple[str, ...], ...]:
    """Übersetzt eine Aktion in xdotool-Befehle (reine Funktion, nie über eine Shell)."""
    match action:
        case Click():
            x, y = str(action.point.x), str(action.point.y)
            return (
                (
                    _XDOTOOL,
                    "mousemove",
                    x,
                    y,
                    "click",
                    "--repeat",
                    str(action.count),
                    _BUTTONS[action.button],
                ),
            )
        case Drag():
            return (
                (
                    _XDOTOOL,
                    "mousemove",
                    str(action.start.x),
                    str(action.start.y),
                    "mousedown",
                    "1",
                    "mousemove",
                    str(action.end.x),
                    str(action.end.y),
                    "mouseup",
                    "1",
                ),
            )
        case Scroll():
            commands: list[tuple[str, ...]] = [
                (_XDOTOOL, "mousemove", str(action.point.x), str(action.point.y))
            ]
            for amount, negative, positive in ((action.dy, "4", "5"), (action.dx, "6", "7")):
                if amount != 0:
                    button = negative if amount < 0 else positive
                    commands.append((_XDOTOOL, "click", "--repeat", str(abs(amount)), button))
            return tuple(commands)
        case TypeText():
            return ((_XDOTOOL, "type", "--delay", "20", "--", action.text),)
        case Key():
            return ((_XDOTOOL, "key", "--", _chord(action.keys)),)
        case Wait():
            return ()
        case _:
            raise ValueError(f"Aktion nicht ausführbar: {action.kind}")


def _check_settle(name: str, value: float) -> None:
    if not math.isfinite(value) or value < 0:
        raise ValueError(f"{name} muss endlich und >= 0 sein, ist aber {value!r}")


def _screen_state(png: bytes) -> tuple[str, ScreenSize]:
    """Fingerabdruck der Pixel (nicht der PNG-Bytes) und Bildgröße; gemeinsam für beide Zwecke."""
    with Image.open(io.BytesIO(png)) as image:
        rgb = image.convert("RGB")
        width, height = rgb.size
        digest = hashlib.sha256()
        digest.update(f"{rgb.mode}:{width}x{height}:".encode("ascii"))
        digest.update(rgb.tobytes())
    return digest.hexdigest(), ScreenSize(width=width, height=height)


class X11Environment:
    def __init__(
        self,
        runner: CommandRunner,
        screen: ScreenSize,
        *,
        sleep: Callable[[float], None] = time.sleep,
        command_timeout: float = 10.0,
        settle_delay: float = 0.3,
        settle_interval: float = 0.25,
        settle_timeout: float = 2.0,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        _check_settle("settle_delay", settle_delay)
        _check_settle("settle_interval", settle_interval)
        _check_settle("settle_timeout", settle_timeout)
        if settle_timeout > 0 and settle_interval <= 0:
            raise ValueError("settle_interval muss > 0 sein, wenn settle_timeout > 0 ist")
        self._runner = runner
        self._screen = screen
        self._sleep = sleep
        self._command_timeout = command_timeout
        self._settle_delay = settle_delay
        self._settle_interval = settle_interval
        self._settle_timeout = settle_timeout
        self._monotonic = monotonic

    def observe(self) -> Observation:
        png = self._runner.run(SCREENSHOT_COMMAND, timeout=self._command_timeout)
        fingerprint, size = _screen_state(png)
        return Observation(
            fingerprint=fingerprint, size=size, image=png, windows=self._window_titles()
        )

    def _window_titles(self) -> tuple[str, ...]:
        """Titel sichtbarer Fenster; „nichts gefunden“ (Exit 1 ohne Ausgabe) ergibt ()."""
        try:
            raw = self._runner.run(WINDOW_TITLES_COMMAND, timeout=self._command_timeout)
        except CommandError as error:
            if str(error) == _NOTHING_FOUND:
                return ()
            raise
        lines = raw.decode("utf-8", errors="replace").splitlines()
        return tuple(line for line in lines if line.strip())

    def _fingerprint(self) -> str:
        png = self._runner.run(SCREENSHOT_COMMAND, timeout=self._command_timeout)
        return _screen_state(png)[0]

    def settle(self) -> None:
        """Wartet auf einen ruhigen Bildschirm (Spezifikation Robustheit, Abschnitt 2)."""
        self._sleep(self._settle_delay)
        if self._settle_timeout <= 0:
            return
        try:
            start = self._monotonic()
            previous = self._fingerprint()
            while self._monotonic() - start < self._settle_timeout:
                self._sleep(self._settle_interval)
                current = self._fingerprint()
                if current == previous:
                    return
                previous = current
        except (CommandError, OSError, ValueError):
            # Die Beobachtung in VERIFY macht ohnehin einen Screenshot und meldet echte Fehler.
            return

    def execute(self, action: ExecutableAction) -> None:
        if isinstance(action, Wait):
            self._sleep(action.seconds)
            return
        try:
            commands = xdotool_commands(action)
        except ValueError as error:
            raise ExecutionError(str(error)) from error
        for argv in commands:
            try:
                self._runner.run(argv, timeout=self._command_timeout)
            except CommandError as error:
                raise ExecutionError(str(error)) from error
        self.settle()
