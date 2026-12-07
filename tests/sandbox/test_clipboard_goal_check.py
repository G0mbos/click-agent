"""`ClipboardGoalCheck` und `build_goal_check` (docs/SPEC-RECHNER.md, Abschnitte 3 und 6).

Ohne Bildschirm: `Galculator` ist ein Fake-`CommandRunner`, der Zwischenablage, Anzeige und
Fensterliste als Zustand hält und nur auf die in der Spezifikation genannten argv reagiert.
`sleep` wird injiziert und nur aufgezeichnet, es wird nie echt gewartet.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from click_agent.cli import ClipboardGoal, FileGoal
from click_agent.core.protocols import GoalCheck
from click_agent.domain.actions import ActionKind
from click_agent.domain.task import ScreenSize, Task
from click_agent.sandbox.commands import CommandError
from click_agent.sandbox.goal import ClipboardGoalCheck, FileGoalCheck, build_goal_check

type Argv = tuple[str, ...]

WINDOW_ID = "4194307"
CLEAR: Argv = ("xclip", "-selection", "clipboard", "-i", "/dev/null")
COPY: Argv = ("xdotool", "key", "ctrl+c")
READ: Argv = ("xclip", "-o", "-selection", "clipboard")


def search(window_class: str = "galculator") -> Argv:
    return ("xdotool", "search", "--onlyvisible", "--class", window_class)


def focus(window_id: str = WINDOW_ID) -> Argv:
    return ("xdotool", "windowfocus", "--sync", window_id)


def attempt(window_id: str = WINDOW_ID) -> list[Argv]:
    """Schritte 3 und 4 der Spezifikation: fokussieren, kopieren, lesen."""
    return [focus(window_id), COPY, READ]


@dataclass
class Galculator:
    """Fake für xclip/xdotool mit galculator im Vordergrund.

    - `display`: Anzeigewert, den Strg+C in die Zwischenablage kopiert.
    - `clipboard`: aktueller Inhalt der Zwischenablage (Start: alter Inhalt).
    - `windows`: Ausgabe von `xdotool search`.
    - `lost_copies`: so viele Strg+C gehen verloren (Befund aus dem Smoke-Test).
    - `fail_at`: Index des Aufrufs (0-basiert), der `CommandError` wirft.
    - `events`: Befehle und Sleeps in Reihenfolge.
    """

    display: bytes = b"4862"
    clipboard: bytes = b""
    windows: bytes = WINDOW_ID.encode() + b"\n"
    lost_copies: int = 0
    fail_at: int | None = None
    # docs/SPEC-RUECKFRAGE.md, Abschnitt 3: Fenster-IDs, deren Fokus mit `CommandError` scheitert.
    broken_windows: frozenset[str] = frozenset()
    calls: list[tuple[Argv, float]] = field(default_factory=list)
    events: list[tuple[str, object]] = field(default_factory=list)
    detached: list[Argv] = field(default_factory=list)  # Aufrufe über `run_detached`

    @property
    def commands(self) -> list[Argv]:
        return [argv for argv, _ in self.calls]

    def sleep(self, seconds: float) -> None:
        self.events.append(("sleep", seconds))

    def run(self, argv: Sequence[str], *, timeout: float) -> bytes:
        command = tuple(argv)
        index = len(self.calls)
        self.calls.append((command, timeout))
        self.events.append(("run", command))
        if self.fail_at == index:
            raise CommandError(f"{command[0]}: Exit-Code 1: kaputt")
        if command[:3] == ("xdotool", "windowfocus", "--sync") and (
            command[-1] in self.broken_windows
        ):
            raise CommandError("xdotool: Exit-Code 1: BadWindow")
        if command == CLEAR:
            self.clipboard = b""
        elif command[:4] == ("xdotool", "search", "--onlyvisible", "--class"):
            return self.windows
        elif command == COPY:
            if self.lost_copies > 0:
                self.lost_copies -= 1
            else:
                self.clipboard = self.display
        elif command == READ:
            return self.clipboard
        return b""

    def run_detached(self, argv: Sequence[str], *, timeout: float) -> None:
        """Wie `run` ohne Ausgabe; zählt in `calls` mit (Reihenfolge und `fail_at` wie `run`)."""
        self.detached.append(tuple(argv))
        self.run(argv, timeout=timeout)


@pytest.fixture
def task() -> Task:
    return Task(
        id="rechner",
        goal="Berechne 127 * 48 - 1234.",
        screen=ScreenSize(width=1280, height=800),
        allowed_kinds=frozenset({ActionKind.CLICK}),
    )


def make_check(
    runner: Galculator,
    expected: str = "4862",
    window_class: str = "galculator",
    **kwargs: float,
) -> ClipboardGoalCheck:
    return ClipboardGoalCheck(runner, window_class, expected, sleep=runner.sleep, **kwargs)


# --- Protokoll und Befehlsfolge ---------------------------------------------------------------


def test_clipboard_goal_check_satisfies_protocol() -> None:
    check: GoalCheck = make_check(Galculator())
    assert check is not None


def test_commands_run_in_specified_order_with_exact_argv(task: Task) -> None:
    runner = Galculator()
    assert make_check(runner).check(task) is True
    assert runner.commands == [CLEAR, search(), *attempt()]


def test_waits_0_3_seconds_between_copy_and_read(task: Task) -> None:
    runner = Galculator()
    make_check(runner).check(task)
    assert runner.events == [
        ("run", CLEAR),
        ("run", search()),
        ("run", focus()),
        ("run", COPY),
        ("sleep", 0.3),
        ("run", READ),
    ]


def test_default_timeout_is_5_seconds_for_every_command(task: Task) -> None:
    runner = Galculator()
    make_check(runner).check(task)
    assert [timeout for _, timeout in runner.calls] == [5.0] * 5


def test_command_timeout_is_passed_to_every_command(task: Task) -> None:
    runner = Galculator(lost_copies=1)  # mit zweitem Versuch: auch dort gilt das Timeout
    make_check(runner, command_timeout=2.5).check(task)
    assert len(runner.calls) == 8
    assert all(timeout == 2.5 for _, timeout in runner.calls)


def test_window_class_is_passed_unchanged_as_one_argument(task: Task) -> None:
    runner = Galculator()
    make_check(runner, window_class="Galculator.App-1_x").check(task)
    assert runner.commands[1] == search("Galculator.App-1_x")


def test_first_line_of_search_output_is_the_window_id(task: Task) -> None:
    runner = Galculator(windows=b"111\n222\n333\n")
    assert make_check(runner).check(task) is True
    assert runner.commands[2] == focus("111")
    assert focus("222") not in runner.commands


def test_search_output_without_trailing_newline_works(task: Task) -> None:
    runner = Galculator(windows=b"98765")
    assert make_check(runner).check(task) is True
    assert runner.commands[2] == focus("98765")


def test_each_check_clears_the_clipboard_again(task: Task) -> None:
    runner = Galculator()
    check = make_check(runner)
    assert check.check(task) is True
    runner.calls.clear()
    assert check.check(task) is True
    assert runner.commands == [CLEAR, search(), *attempt()]


# --- Vergleich --------------------------------------------------------------------------------


@pytest.mark.parametrize("clip", [b"4862", b"4862\n", b"  4862  ", b"\t4862\r\n", b"\n4862"])
def test_same_value_is_true_edge_whitespace_ignored(task: Task, clip: bytes) -> None:
    assert make_check(Galculator(display=clip)).check(task) is True


@pytest.mark.parametrize(
    "clip",
    [
        pytest.param(b"48620", id="suffix"),
        pytest.param(b"14862", id="praefix"),
        pytest.param(b"4862.5", id="nachkomma"),
        pytest.param(b"4.862", id="tausenderpunkt"),
        pytest.param(b"4,862", id="tausenderkomma"),
        pytest.param(b"48 62", id="leerzeichen-innen"),
        pytest.param(b"4862\n4862", id="zwei-zeilen"),
        pytest.param(b"-4862", id="vorzeichen"),
        pytest.param(b"4863", id="anderer-wert"),
        pytest.param(b"62", id="falsche-rechnung"),
    ],
)
def test_different_value_is_false(task: Task, clip: bytes) -> None:
    assert make_check(Galculator(display=clip)).check(task) is False


def test_non_ascii_utf8_value_is_compared_exactly(task: Task) -> None:
    minus = chr(0x2212)  # MINUS SIGN, in UTF-8 drei Bytes
    runner = Galculator(display=f"{minus}4862".encode())
    assert make_check(runner, expected=f"{minus}4862").check(task) is True
    assert make_check(Galculator(display=f"{minus}4862".encode())).check(task) is False


VISIBLE = st.characters(codec="ascii", categories=["L", "N", "P", "S"])
EDGE = st.text(alphabet=" \t\r\n", max_size=4)


@settings(max_examples=150, deadline=None)
@given(expected=st.text(alphabet=VISIBLE, min_size=1, max_size=20), left=EDGE, right=EDGE)
def test_padded_expected_value_is_always_true(expected: str, left: str, right: str) -> None:
    runner = Galculator(display=f"{left}{expected}{right}".encode())
    assert make_check(runner, expected=expected).check(_task()) is True


@settings(max_examples=150, deadline=None)
@given(
    expected=st.text(alphabet=VISIBLE, min_size=1, max_size=20),
    extra=st.text(alphabet=VISIBLE, min_size=1, max_size=5),
    before=st.booleans(),
)
def test_prefix_or_suffix_always_makes_it_false(expected: str, extra: str, before: bool) -> None:
    shown = extra + expected if before else expected + extra
    runner = Galculator(display=shown.encode())
    assert make_check(runner, expected=expected).check(_task()) is False


@settings(max_examples=200, deadline=None)
@given(
    expected=st.text(alphabet=VISIBLE, min_size=1, max_size=10),
    shown=st.text(alphabet=st.one_of(VISIBLE, st.sampled_from(" \t\r\n")), max_size=14),
)
def test_result_is_exact_equality_after_trimming(expected: str, shown: str) -> None:
    runner = Galculator(display=shown.encode())
    assert make_check(runner, expected=expected).check(_task()) is (shown.strip() == expected)


def _task() -> Task:
    # Für Hypothesis-Tests (Fixtures mit Funktions-Scope sind dort nicht erlaubt).
    return Task(
        id="rechner",
        goal="Berechne.",
        screen=ScreenSize(width=1280, height=800),
        allowed_kinds=frozenset({ActionKind.CLICK}),
    )


# --- Alter Inhalt zählt nicht -----------------------------------------------------------------


def test_old_clipboard_content_does_not_count(task: Task) -> None:
    # Strg+C geht zweimal verloren: Ohne Leeren stünde noch das alte "4862" da.
    runner = Galculator(clipboard=b"4862", display=b"0", lost_copies=2)
    assert make_check(runner).check(task) is False
    assert runner.commands[0] == CLEAR


# --- Kein Fenster -----------------------------------------------------------------------------


@pytest.mark.parametrize("windows", [b"", b"\n"])
def test_no_window_is_false_without_keypress(task: Task, windows: bytes) -> None:
    runner = Galculator(windows=windows)
    assert make_check(runner).check(task) is False
    assert COPY not in runner.commands
    assert READ not in runner.commands
    assert not any(c[:2] == ("xdotool", "windowfocus") for c in runner.commands)


# --- Fehler: fail closed ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("fail_at", "step"),
    [(0, "leeren"), (1, "suchen"), (2, "fokussieren"), (3, "kopieren"), (4, "lesen")],
)
def test_command_error_in_any_step_is_false(task: Task, fail_at: int, step: str) -> None:
    runner = Galculator(fail_at=fail_at)
    assert make_check(runner).check(task) is False, step


@pytest.mark.parametrize(("fail_at", "step"), [(5, "fokussieren"), (6, "kopieren"), (7, "lesen")])
def test_command_error_in_second_attempt_is_false(task: Task, fail_at: int, step: str) -> None:
    runner = Galculator(lost_copies=1, fail_at=fail_at)
    assert make_check(runner).check(task) is False, step


def test_failed_clear_does_not_let_old_content_count(task: Task) -> None:
    runner = Galculator(clipboard=b"4862", display=b"4862", fail_at=0)
    assert make_check(runner).check(task) is False


def test_no_keypress_after_failed_search(task: Task) -> None:
    runner = Galculator(fail_at=1)
    make_check(runner).check(task)
    assert COPY not in runner.commands


@pytest.mark.parametrize("clip", [b"\xff\xfe", b"48\xff62", b"4862\xc3", b"\x80"])
def test_invalid_utf8_is_false(task: Task, clip: bytes) -> None:
    assert make_check(Galculator(display=clip)).check(task) is False


# --- Leere Zwischenablage: genau ein zweiter Versuch ------------------------------------------


def test_empty_clipboard_gets_exactly_one_retry_that_can_succeed(task: Task) -> None:
    runner = Galculator(lost_copies=1)
    assert make_check(runner).check(task) is True
    assert runner.commands == [CLEAR, search(), *attempt(), *attempt()]
    assert [e for e in runner.events if e[0] == "sleep"] == [("sleep", 0.3), ("sleep", 0.3)]


@pytest.mark.parametrize("lost", [2, 3, 10])
def test_empty_clipboard_twice_is_false_after_one_retry(task: Task, lost: int) -> None:
    runner = Galculator(lost_copies=lost)
    assert make_check(runner).check(task) is False
    assert runner.commands == [CLEAR, search(), *attempt(), *attempt()]


@pytest.mark.parametrize("blank", [b" ", b"\n", b" \t\r\n"])
def test_whitespace_only_counts_as_empty_and_is_retried(task: Task, blank: bytes) -> None:
    runner = Galculator(display=blank)
    assert make_check(runner).check(task) is False
    assert runner.commands.count(COPY) == 2
    assert runner.commands.count(READ) == 2


def test_wrong_nonempty_value_is_not_retried(task: Task) -> None:
    runner = Galculator(display=b"48620")
    assert make_check(runner).check(task) is False
    assert runner.commands.count(COPY) == 1


def test_correct_first_value_is_not_retried(task: Task) -> None:
    runner = Galculator()
    make_check(runner).check(task)
    assert runner.commands.count(COPY) == 1


# --- build_goal_check -------------------------------------------------------------------------


def test_build_goal_check_for_file_goal_checks_the_file(tmp_path: Path, task: Task) -> None:
    target = tmp_path / "notiz.txt"
    spec = FileGoal.model_validate({"path": str(target), "contains": ["Hallo BDS421"]})
    runner = Galculator()
    check = build_goal_check(spec, runner)
    assert isinstance(check, FileGoalCheck)
    assert check.check(task) is False
    target.write_text("Hallo BDS421", encoding="utf-8")
    assert check.check(task) is True
    assert runner.calls == []


def test_build_goal_check_for_clipboard_goal_uses_runner_and_values(task: Task) -> None:
    spec = ClipboardGoal.model_validate(
        {"kind": "clipboard", "window_class": "Galculator", "equals": "4862"}
    )
    runner = Galculator()
    check = build_goal_check(spec, runner)
    assert isinstance(check, ClipboardGoalCheck)
    assert check.check(task) is True
    assert search("Galculator") in runner.commands


def test_build_goal_check_clipboard_compares_with_equals(task: Task) -> None:
    spec = ClipboardGoal.model_validate(
        {"kind": "clipboard", "window_class": "galculator", "equals": "4862"}
    )
    runner = Galculator(display=b"48620")
    assert build_goal_check(spec, runner).check(task) is False


# --- docs/SPEC-RUECKFRAGE.md, Abschnitt 3: Leeren ohne Erfassung, mehrere Fenster -------------


def test_clearing_the_clipboard_runs_detached(task: Task) -> None:
    """xclip hält beim Leeren die Pipes offen; deshalb ohne Erfassung über `run_detached`."""
    runner = Galculator()
    assert make_check(runner).check(task) is True
    assert runner.detached == [CLEAR]


def test_broken_first_window_falls_back_to_the_next_window(task: Task) -> None:
    runner = Galculator(windows=b"111\n222\n", broken_windows=frozenset({"111"}))
    assert make_check(runner).check(task) is True
    assert focus("111") in runner.commands
    assert focus("222") in runner.commands
