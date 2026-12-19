"""`X11Environment` mit Fake-`CommandRunner` (Spezifikation: docs/SPEC-SANDBOX.md, Abschnitt 4).

Fingerabdruck nur über die Pixel, Fehlerumwandlung in `ExecutionError`, `Wait` ohne Befehl.
Es wird kein echter Befehl gestartet. Das Warten nach Aktionen (SPEC-ROBUSTHEIT.md, Abschnitt 2)
prüft `test_x11_settle.py`.
"""

from __future__ import annotations

import re

import pytest
from sandbox_fakes import FakeCommandRunner, RecordingSleep, png, png_with_pixel

from click_agent.core.protocols import Environment, ExecutionError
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
from click_agent.sandbox.commands import CommandError, CommandRunner
from click_agent.sandbox.x11 import SCREENSHOT_COMMAND, X11Environment, xdotool_commands

SCREEN = ScreenSize(width=64, height=40)


def env_with(
    runner: FakeCommandRunner, *, sleep: RecordingSleep | None = None, timeout: float = 10.0
) -> X11Environment:
    return X11Environment(
        runner,
        SCREEN,
        sleep=sleep if sleep is not None else RecordingSleep(),
        command_timeout=timeout,
    )


def fixed(image: bytes) -> FakeCommandRunner:
    return FakeCommandRunner(screenshot=lambda _n: image)


def test_fakes_and_environment_satisfy_protocols() -> None:
    runner: CommandRunner = FakeCommandRunner()
    environment: Environment = X11Environment(runner, SCREEN)
    assert environment is not None


# --- observe ---------------------------------------------------------------------------------


def test_observe_takes_screenshot_with_import_and_timeout() -> None:
    runner = FakeCommandRunner()
    env_with(runner, timeout=7.5).observe()
    assert SCREENSHOT_COMMAND == ("import", "-window", "root", "png:-")
    # Seit „verbotene Fenster“ liest observe zusätzlich die Fenstertitel (eigene Tests in
    # test_x11_windows.py); hier zählt: genau ein Screenshot mit diesem Befehl und Timeout.
    assert [(c.argv, c.timeout) for c in runner.screenshot_calls] == [(SCREENSHOT_COMMAND, 7.5)]


def test_observe_returns_png_bytes_unchanged_and_image_size() -> None:
    image = png(64, 40, (1, 2, 3))
    observation = env_with(fixed(image)).observe()
    assert observation.image == image
    assert observation.size == ScreenSize(width=64, height=40)


def test_observe_reports_actual_image_size_even_if_it_differs_from_screen() -> None:
    observation = env_with(fixed(png(50, 30))).observe()
    assert observation.size == ScreenSize(width=50, height=30)


def test_fingerprint_is_sha256_hex() -> None:
    observation = env_with(fixed(png(64, 40))).observe()
    assert re.fullmatch(r"[0-9a-f]{64}", observation.fingerprint)


def test_same_pixels_with_different_png_bytes_give_same_fingerprint() -> None:
    a = png(64, 40, (9, 9, 9), compress_level=0)
    b = png(64, 40, (9, 9, 9), compress_level=9, text={"date:modify": "2026-12-06T10:00:00"})
    c = png(64, 40, (9, 9, 9), text={"date:modify": "2026-12-06T10:00:01"})
    assert len({a, b, c}) == 3  # wirklich unterschiedliche Dateien
    fingerprints = {env_with(fixed(img)).observe().fingerprint for img in (a, b, c)}
    assert len(fingerprints) == 1


def test_one_different_pixel_gives_different_fingerprint() -> None:
    a = png_with_pixel(64, 40, (10, 10), (0, 0, 0))
    b = png_with_pixel(64, 40, (10, 10), (0, 0, 1))
    assert env_with(fixed(a)).observe().fingerprint != env_with(fixed(b)).observe().fingerprint


def test_same_pixel_bytes_but_different_size_give_different_fingerprint() -> None:
    # 2x1 und 1x2 schwarz haben identische tobytes(); die Größe gehört zum Fingerabdruck.
    a = png(2, 1, (0, 0, 0))
    b = png(1, 2, (0, 0, 0))
    assert env_with(fixed(a)).observe().fingerprint != env_with(fixed(b)).observe().fingerprint


def test_observe_passes_command_error_through() -> None:
    runner = FakeCommandRunner(screenshot_error=CommandError("import: Exit-Code 1"))
    with pytest.raises(CommandError):
        env_with(runner).observe()


@pytest.mark.parametrize(
    "data",
    [
        pytest.param(b"kein Bild", id="text"),
        pytest.param(b"\x89PNG\r\n\x1a\n\x00\x00", id="abgeschnitten"),
    ],
)
def test_observe_with_unreadable_image_raises(data: bytes) -> None:
    with pytest.raises(Exception) as info:  # noqa: PT011  (Spezifikation: irgendeine Ausnahme)
        env_with(fixed(data)).observe()
    assert not isinstance(info.value, NotImplementedError)


# --- execute ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "action",
    [
        pytest.param(Click(point=Point(x=3, y=4), button="right", count=2), id="click"),
        pytest.param(Drag(start=Point(x=1, y=2), end=Point(x=30, y=20)), id="drag"),
        pytest.param(Scroll(point=Point(x=5, y=5), dx=-2, dy=3), id="scroll-zwei-richtungen"),
        pytest.param(TypeText(text="-x; $(id) Grüße"), id="type"),
        pytest.param(Key(keys=("shift", "ctrl", "s")), id="key"),
    ],
)
def test_execute_runs_exactly_the_xdotool_commands_with_timeout(action: ExecutableAction) -> None:
    runner = FakeCommandRunner()
    env_with(runner, timeout=3.0).execute(action)
    assert runner.commands == list(xdotool_commands(action))
    # Seit SPEC-ROBUSTHEIT 1.0 folgen Screenshots zum Warten; auch sie nutzen den Timeout.
    assert all(c.timeout == 3.0 for c in runner.calls)


def test_execute_wait_only_sleeps_without_command() -> None:
    runner = FakeCommandRunner()
    sleep = RecordingSleep()
    env_with(runner, sleep=sleep).execute(Wait(seconds=1.5))
    assert sleep.calls == [1.5]
    assert runner.calls == []


def test_execute_turns_command_error_into_chained_execution_error() -> None:
    cause = CommandError("xdotool: Exit-Code 1")
    runner = FakeCommandRunner(command_error=cause)
    with pytest.raises(ExecutionError) as info:
        env_with(runner).execute(Click(point=Point(x=1, y=1)))
    assert info.value.__cause__ is cause


def test_execute_turns_unknown_key_into_execution_error_without_running_anything() -> None:
    runner = FakeCommandRunner()
    with pytest.raises(ExecutionError):
        env_with(runner).execute(Key(keys=("xyz",)))
    assert runner.commands == []
