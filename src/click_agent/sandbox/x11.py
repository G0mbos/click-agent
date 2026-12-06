"""X11-Umgebung mit xdotool (Spezifikation: docs/SPEC-SANDBOX.md, Abschnitt 4)."""

from __future__ import annotations

import hashlib
import io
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
                    "--sync",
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
                    "--sync",
                    str(action.start.x),
                    str(action.start.y),
                    "mousedown",
                    "1",
                    "mousemove",
                    "--sync",
                    str(action.end.x),
                    str(action.end.y),
                    "mouseup",
                    "1",
                ),
            )
        case Scroll():
            commands = [(_XDOTOOL, "mousemove", "--sync", str(action.point.x), str(action.point.y))]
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


class X11Environment:
    def __init__(
        self,
        runner: CommandRunner,
        screen: ScreenSize,
        *,
        sleep: Callable[[float], None] = time.sleep,
        command_timeout: float = 10.0,
    ) -> None:
        self._runner = runner
        self._screen = screen
        self._sleep = sleep
        self._command_timeout = command_timeout

    def observe(self) -> Observation:
        png = self._runner.run(SCREENSHOT_COMMAND, timeout=self._command_timeout)
        with Image.open(io.BytesIO(png)) as image:
            rgb = image.convert("RGB")
            width, height = rgb.size
            digest = hashlib.sha256()
            digest.update(f"{rgb.mode}:{width}x{height}:".encode("ascii"))
            digest.update(rgb.tobytes())
        return Observation(
            fingerprint=digest.hexdigest(),
            size=ScreenSize(width=width, height=height),
            image=png,
        )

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
