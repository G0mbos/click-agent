"""Warten auf einen ruhigen Bildschirm nach Aktionen (docs/SPEC-ROBUSTHEIT.md 1.0, Abschnitt 2).

Fake-Runner, Fake-Sleep und Fake-Uhr: Die Zeit läuft nur durch `sleep` weiter, es wird nie echt
gewartet. Ein gemeinsames Ereignisprotokoll hält Befehle, Sleeps und Screenshots in Reihenfolge
fest.
"""

from __future__ import annotations

import math

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from sandbox_fakes import FakeClock, FakeCommandRunner, ScreenSequence, png

from click_agent.core.protocols import ExecutionError
from click_agent.domain.actions import (
    Click,
    Drag,
    ExecutableAction,
    Key,
    Point,
    Scroll,
    TypeText,
    Wait,
)
from click_agent.domain.task import ScreenSize
from click_agent.sandbox.commands import CommandError
from click_agent.sandbox.x11 import SCREENSHOT_COMMAND, X11Environment, xdotool_commands

SCREEN = ScreenSize(width=64, height=40)

type Events = list[tuple[str, object]]


def _color(index: int) -> bytes:
    return png(64, 40, ((index * 53) % 256, 30, 90))


class Rig:
    """Fake-Runner, Fake-Uhr und Screenshot-Folge mit gemeinsamem Ereignisprotokoll."""

    def __init__(self, images: list[bytes]) -> None:
        self.events: Events = []
        self.screens = ScreenSequence(images, events=self.events)
        self.clock = FakeClock(events=self.events)
        self.runner = FakeCommandRunner(screenshot=self.screens, on_command=self._command)

    def _command(self, argv: tuple[str, ...]) -> None:
        self.events.append(("command", argv))

    def env(
        self,
        *,
        settle_delay: float | None = None,
        settle_interval: float | None = None,
        settle_timeout: float | None = None,
        command_timeout: float = 10.0,
    ) -> X11Environment:
        """Nur gesetzte Werte werden übergeben, sonst gelten die Defaults des Konstruktors."""
        if settle_delay is None and settle_interval is None and settle_timeout is None:
            return X11Environment(
                self.runner,
                SCREEN,
                sleep=self.clock.sleep,
                monotonic=self.clock.monotonic,
                command_timeout=command_timeout,
            )
        return X11Environment(
            self.runner,
            SCREEN,
            sleep=self.clock.sleep,
            monotonic=self.clock.monotonic,
            command_timeout=command_timeout,
            settle_delay=0.3 if settle_delay is None else settle_delay,
            settle_interval=0.25 if settle_interval is None else settle_interval,
            settle_timeout=2.0 if settle_timeout is None else settle_timeout,
        )


def _stable() -> list[bytes]:
    return [_color(0)]


def _always_changing(count: int = 50) -> list[bytes]:
    return [_color(i) for i in range(count)]


CLICK = Click(point=Point(x=3, y=4))


# --- Normalfall und Reihenfolge --------------------------------------------------------------


def test_after_action_sleeps_default_delay_then_two_equal_screenshots_end_waiting() -> None:
    rig = Rig(_stable())
    rig.env().execute(CLICK)
    expected: Events = [("command", argv) for argv in xdotool_commands(CLICK)]
    expected += [("sleep", 0.3), ("screenshot", 0), ("sleep", 0.25), ("screenshot", 1)]
    assert rig.events == expected


@pytest.mark.parametrize(
    "action",
    [
        pytest.param(Drag(start=Point(x=1, y=2), end=Point(x=30, y=20)), id="drag"),
        pytest.param(Scroll(point=Point(x=5, y=5), dx=0, dy=3), id="scroll"),
        pytest.param(TypeText(text="Hallo"), id="type"),
        pytest.param(Key(keys=("ctrl", "s")), id="key"),
    ],
)
def test_every_executable_action_except_wait_waits_for_quiet_screen(
    action: ExecutableAction,
) -> None:
    rig = Rig(_stable())
    rig.env().execute(action)
    commands = list(xdotool_commands(action))
    assert rig.runner.commands == commands
    assert rig.events[: len(commands)] == [("command", argv) for argv in commands]
    assert rig.events[len(commands)] == ("sleep", 0.3)
    assert rig.screens.shots == 2


def test_settle_screenshots_use_screenshot_command_and_command_timeout() -> None:
    rig = Rig(_stable())
    rig.env(command_timeout=4.5).execute(CLICK)
    shots = rig.runner.screenshot_calls
    assert len(shots) == 2
    assert all(c.argv == SCREENSHOT_COMMAND and c.timeout == 4.5 for c in shots)


def test_screen_that_settles_after_changes_stops_at_first_equal_pair() -> None:
    a, b, c = _color(1), _color(2), _color(3)
    rig = Rig([a, b, c, c, a, b])
    rig.env(settle_delay=0.3, settle_interval=0.25, settle_timeout=2.0).execute(CLICK)
    assert rig.screens.shots == 4
    assert rig.clock.sleeps == [0.3, 0.25, 0.25, 0.25]


def test_same_pixels_with_different_png_bytes_count_as_quiet_screen() -> None:
    """Gleicher Fingerabdruck wie in `observe`: nur die Pixel zählen, nicht die PNG-Bytes."""
    first = png(64, 40, (9, 9, 9), compress_level=0, text={"date:modify": "10:00:00"})
    second = png(64, 40, (9, 9, 9), compress_level=9, text={"date:modify": "10:00:01"})
    assert first != second
    rig = Rig([first, second, _color(7)])
    rig.env().execute(CLICK)
    assert rig.screens.shots == 2


def test_one_changed_pixel_counts_as_change() -> None:
    base = png(64, 40, (0, 0, 0))
    rig = Rig([base, png(64, 40, (0, 0, 1)), png(64, 40, (0, 0, 1))])
    rig.env().execute(CLICK)
    assert rig.screens.shots == 3


# --- Timeout ---------------------------------------------------------------------------------


def test_constantly_changing_screen_ends_at_timeout_measured_after_fixed_delay() -> None:
    # Werte binär exakt: 0.5 + 8 * 0.25 ohne Rundungsfehler.
    rig = Rig(_always_changing())
    rig.env(settle_delay=0.5, settle_interval=0.25, settle_timeout=2.0).execute(CLICK)
    assert rig.screens.shots == 1 + 8
    assert rig.clock.sleeps == [0.5] + [0.25] * 8


def test_constantly_changing_screen_with_defaults_takes_bounded_screenshots() -> None:
    rig = Rig(_always_changing())
    rig.env().execute(CLICK)
    assert 2 <= rig.screens.shots <= 1 + math.ceil(2.0 / 0.25) + 1


def test_settle_timeout_zero_keeps_fixed_delay_and_takes_no_screenshot() -> None:
    # Klarstellung 1.1, Nr. 1: bei settle_timeout = 0 kein Screenshot.
    rig = Rig(_always_changing())
    rig.env(settle_delay=0.3, settle_interval=0.25, settle_timeout=0.0).execute(CLICK)
    assert rig.clock.sleeps == [0.3]
    assert rig.screens.shots == 0
    assert rig.runner.screenshot_calls == []


def test_settle_delay_zero_is_allowed_and_waiting_still_compares() -> None:
    rig = Rig(_stable())
    rig.env(settle_delay=0.0, settle_interval=0.25, settle_timeout=2.0).execute(CLICK)
    assert rig.screens.shots == 2
    assert [s for s in rig.clock.sleeps if s != 0.0] == [0.25]


# --- Wait und Fehlerpfade --------------------------------------------------------------------


def test_wait_only_sleeps_its_seconds_and_takes_no_screenshot() -> None:
    rig = Rig(_always_changing())
    rig.env().execute(Wait(seconds=1.5))
    assert rig.clock.sleeps == [1.5]
    assert rig.runner.calls == []


def test_failed_command_neither_sleeps_nor_takes_screenshot() -> None:
    rig = Rig(_stable())
    rig.runner.command_error = CommandError("xdotool: Exit-Code 1")
    with pytest.raises(ExecutionError):
        rig.env().execute(CLICK)
    assert rig.clock.sleeps == []
    assert rig.runner.screenshot_calls == []


def test_unexecutable_action_neither_sleeps_nor_takes_screenshot() -> None:
    rig = Rig(_stable())
    with pytest.raises(ExecutionError):
        rig.env().execute(Key(keys=("xyz",)))
    assert rig.clock.sleeps == []
    assert rig.runner.calls == []


def test_screenshot_error_while_waiting_ends_waiting_silently() -> None:
    rig = Rig(_stable())
    rig.runner.screenshot_error = CommandError("import: Exit-Code 1")
    rig.env().execute(CLICK)  # keine Ausnahme
    assert rig.runner.commands == list(xdotool_commands(CLICK))
    assert len(rig.runner.screenshot_calls) == 1


@pytest.mark.parametrize(
    "images",
    [
        pytest.param([b"kein Bild"], id="erster-unlesbar"),
        pytest.param([png(64, 40), b"\x89PNG\r\n\x1a\n\x00\x00"], id="zweiter-abgeschnitten"),
    ],
)
def test_unreadable_screenshot_while_waiting_ends_waiting_silently(images: list[bytes]) -> None:
    rig = Rig(images)
    rig.env().execute(CLICK)  # keine Ausnahme
    assert rig.screens.shots == len(images)


# --- Ungültige Parameter ---------------------------------------------------------------------


@pytest.mark.parametrize("name", ["settle_delay", "settle_interval", "settle_timeout"])
@pytest.mark.parametrize(
    "value",
    [-0.001, -1.0, math.nan, math.inf, -math.inf],
    ids=["knapp-negativ", "negativ", "nan", "inf", "minus-inf"],
)
def test_invalid_settle_parameter_is_rejected(name: str, value: float) -> None:
    rig = Rig(_stable())
    values = {"settle_delay": 0.3, "settle_interval": 0.25, "settle_timeout": 2.0, name: value}
    with pytest.raises(ValueError):  # noqa: PT011  (Spezifikation legt keinen Text fest)
        rig.env(
            settle_delay=values["settle_delay"],
            settle_interval=values["settle_interval"],
            settle_timeout=values["settle_timeout"],
        )


def test_all_settle_parameters_zero_are_valid() -> None:
    # Klarstellung 1.1, Nr. 2: interval = 0 ist bei timeout = 0 gültig.
    rig = Rig(_stable())
    rig.env(settle_delay=0.0, settle_interval=0.0, settle_timeout=0.0).execute(CLICK)
    assert rig.runner.commands == list(xdotool_commands(CLICK))
    assert rig.screens.shots == 0


@pytest.mark.parametrize("timeout", [0.001, 2.0])
def test_zero_interval_with_positive_timeout_is_rejected(timeout: float) -> None:
    # Klarstellung 1.1, Nr. 2: sonst Busy-Loop bzw. Endlosschleife.
    rig = Rig(_stable())
    with pytest.raises(ValueError):  # noqa: PT011  (Spezifikation legt keinen Text fest)
        rig.env(settle_delay=0.3, settle_interval=0.0, settle_timeout=timeout)


# --- Property: Obergrenze und Ende -----------------------------------------------------------


@settings(max_examples=150, deadline=None)
@given(
    pattern=st.lists(st.integers(min_value=0, max_value=3), min_size=1, max_size=12),
    delay=st.floats(min_value=0.0, max_value=1.0),
    interval=st.floats(min_value=0.05, max_value=1.0),
    timeout=st.floats(min_value=0.0, max_value=5.0),
)
def test_waiting_always_ends_with_bounded_number_of_screenshots(
    pattern: list[int], delay: float, interval: float, timeout: float
) -> None:
    palette = [_color(i) for i in range(4)]
    rig = Rig([palette[i] for i in pattern])
    rig.screens.max_shots = 1_000
    rig.clock.max_sleeps = 1_000
    rig.env(settle_delay=delay, settle_interval=interval, settle_timeout=timeout).execute(CLICK)
    assert rig.screens.shots <= 1 + math.ceil(timeout / interval) + 1
    assert delay == 0.0 or rig.clock.sleeps[0] == delay
