"""Fenstertitel in `X11Environment.observe` (Auftrag „verbotene Fenster“, Punkt 3).

- `observe` liest zusätzlich die Titel aller sichtbaren Fenster über xdotool (Befehl als Tupel über
  den `CommandRunner`, nie über eine Shell), eine Zeile pro Titel, leere Zeilen werden ignoriert.
- Findet xdotool kein Fenster (Exit 1 ohne Ausgabe), ist `windows == ()`.
- Jeder andere Fehler beim Lesen der Titel verhält sich wie ein Fehler beim Screenshot: die
  `CommandError` geht durch, kein stilles Überspringen.

Den genauen Befehl legt der Code fest. Der Fake erkennt die Abfrage an `xdotool … getwindowname`
(`sandbox_fakes.is_window_query`). „Exit 1 ohne Ausgabe“ simuliert der Fake mit genau der Meldung,
die `SubprocessRunner` dafür erzeugt: `xdotool: Exit-Code 1: ` (leeres stderr).
"""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st
from sandbox_fakes import FakeCommandRunner, RecordingSleep, png

from click_agent.core.protocols import Observation
from click_agent.domain.task import ScreenSize
from click_agent.sandbox.commands import CommandError
from click_agent.sandbox.x11 import SCREENSHOT_COMMAND, X11Environment

SCREEN = ScreenSize(width=64, height=40)

# Meldung von SubprocessRunner bei Exit-Code 1 und leerem stderr (xdotool: nichts gefunden).
NOTHING_FOUND = "xdotool: Exit-Code 1: "


def env_with(runner: FakeCommandRunner, *, timeout: float = 10.0) -> X11Environment:
    return X11Environment(runner, SCREEN, sleep=RecordingSleep(), command_timeout=timeout)


def runner_with(names: bytes = b"", error: CommandError | None = None) -> FakeCommandRunner:
    return FakeCommandRunner(
        screenshot=lambda _n: png(64, 40), window_names=names, window_error=error
    )


def windows_of(observation: Observation) -> tuple[str, ...]:
    value = observation.model_dump()["windows"]
    assert isinstance(value, tuple)
    return value


# --- Titel landen in observation.windows ---------------------------------------------------------


def test_observe_reads_window_titles_into_observation() -> None:
    runner = runner_with(b"GnuCash - mandant.gnucash\nNeues Konto\n")
    observation = env_with(runner).observe()
    assert sorted(windows_of(observation)) == ["GnuCash - mandant.gnucash", "Neues Konto"]


def test_observe_ignores_empty_lines_in_window_titles() -> None:
    runner = runner_with(b"\nGnuCash\n\n\nKonto bearbeiten\n\n")
    assert sorted(windows_of(env_with(runner).observe())) == ["GnuCash", "Konto bearbeiten"]


def test_observe_without_trailing_newline_keeps_last_title() -> None:
    runner = runner_with(b"GnuCash\nNeue Konten")
    assert sorted(windows_of(env_with(runner).observe())) == ["GnuCash", "Neue Konten"]


def test_observe_decodes_window_titles_as_utf8() -> None:
    title = "(3) Neue Konten - 2Aufwendungen 2/4 … Bürobedarf"
    runner = runner_with((title + "\n").encode("utf-8"))
    assert windows_of(env_with(runner).observe()) == (title,)


def test_observe_keeps_title_text_inside_the_line_unchanged() -> None:
    title = "Konto bearbeiten - 4910 Porto:  Aufwand"
    runner = runner_with((title + "\n").encode("utf-8"))
    assert windows_of(env_with(runner).observe()) == (title,)


def test_observe_with_empty_output_gives_no_windows() -> None:
    assert windows_of(env_with(runner_with(b"")).observe()) == ()


def test_observe_still_returns_screenshot_with_window_titles() -> None:
    image = png(64, 40)
    runner = FakeCommandRunner(screenshot=lambda _n: image, window_names=b"GnuCash\n")
    observation = env_with(runner).observe()
    assert observation.image == image
    assert observation.size == SCREEN


@given(
    st.lists(
        st.text(
            alphabet=st.characters(blacklist_categories=("Cc", "Cs", "Zl", "Zp")), min_size=1
        ).filter(lambda t: t.strip() == t and t != ""),
        max_size=6,
        unique=True,  # doppelte Titel: Verhalten nicht festgelegt
    )
)
def test_every_non_empty_line_becomes_one_window_title(titles: list[str]) -> None:
    output = "\n".join(titles).encode("utf-8") + b"\n"
    observation = env_with(runner_with(output)).observe()
    assert sorted(windows_of(observation)) == sorted(titles)


# --- Befehl: xdotool als Tupel, kein Shell-String, gleicher Timeout ------------------------------


def test_observe_queries_window_titles_with_xdotool_once() -> None:
    runner = runner_with(b"GnuCash\n")
    env_with(runner).observe()
    assert len(runner.window_queries) == 1
    assert len(runner.screenshot_calls) == 1


def test_window_query_is_an_argv_tuple_without_shell() -> None:
    runner = runner_with(b"GnuCash\n")
    env_with(runner).observe()
    (query,) = runner.window_queries
    assert query.argv[0] == "xdotool"
    assert all(isinstance(arg, str) for arg in query.argv)
    assert len(query.argv) > 1
    assert not {"sh", "bash", "-c", "/bin/sh", "/bin/bash"} & set(query.argv)


def test_window_query_uses_the_command_timeout() -> None:
    runner = runner_with(b"GnuCash\n")
    env_with(runner, timeout=3.5).observe()
    assert [call.timeout for call in runner.window_queries] == [3.5]


def test_window_query_does_not_count_as_action_command() -> None:
    runner = runner_with(b"GnuCash\n")
    env_with(runner).observe()
    assert runner.commands == []
    assert [c.argv for c in runner.screenshot_calls] == [SCREENSHOT_COMMAND]


# --- Fehler -------------------------------------------------------------------------------------


def test_nothing_found_exit_1_without_output_gives_empty_windows() -> None:
    runner = runner_with(error=CommandError(NOTHING_FOUND))
    observation = env_with(runner).observe()
    assert windows_of(observation) == ()
    assert len(runner.window_queries) == 1


@pytest.mark.parametrize(
    "message",
    [
        pytest.param("xdotool: Exit-Code 1: Error: Can't open display: :99", id="exit1-mit-stderr"),
        pytest.param("xdotool: Exit-Code 2: ", id="exit2"),
        pytest.param("xdotool: Zeitüberschreitung nach 10.0 s", id="timeout"),
        pytest.param("xdotool: konnte nicht gestartet werden (FileNotFoundError)", id="fehlt"),
    ],
)
def test_other_window_query_errors_raise_like_screenshot_errors(message: str) -> None:
    runner = runner_with(error=CommandError(message))
    with pytest.raises(CommandError):
        env_with(runner).observe()
    assert len(runner.window_queries) == 1


def test_screenshot_error_still_raises_when_titles_are_readable() -> None:
    runner = FakeCommandRunner(
        screenshot_error=CommandError("import: Exit-Code 1"), window_names=b"GnuCash\n"
    )
    with pytest.raises(CommandError):
        env_with(runner).observe()
