"""`FileGoalCheck` (Spezifikation: docs/SPEC-SANDBOX.md, Abschnitt 6).

`True` genau dann, wenn die Datei existiert, als UTF-8 lesbar ist und jede Zeichenkette aus
`contains` enthält; jeder Lesefehler ergibt `False`.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from click_agent.core.protocols import GoalCheck
from click_agent.domain.actions import ActionKind
from click_agent.domain.task import ScreenSize, Task
from click_agent.sandbox.goal import FileGoalCheck

CONTAINS = ("name=Max Muster", "menge=2")


@pytest.fixture
def task() -> Task:
    return Task(
        id="web",
        goal="Bestellung absenden",
        screen=ScreenSize(width=1280, height=800),
        allowed_kinds=frozenset({ActionKind.CLICK}),
    )


def test_file_goal_check_satisfies_protocol(tmp_path: Path) -> None:
    check: GoalCheck = FileGoalCheck(tmp_path / "x.txt", ("a",))
    assert check is not None


def test_all_substrings_present_is_true(tmp_path: Path, task: Task) -> None:
    path = tmp_path / "bestellung.txt"
    path.write_bytes(b"name=Max Muster\nemail=max@example.com\nmenge=2\n")
    assert FileGoalCheck(path, CONTAINS).check(task) is True


def test_umlauts_are_read_as_utf8(tmp_path: Path, task: Task) -> None:
    path = tmp_path / "notiz.txt"
    path.write_bytes("Grüße aus Köln".encode())
    assert FileGoalCheck(path, ("Grüße", "Köln")).check(task) is True


def test_one_missing_substring_is_false(tmp_path: Path, task: Task) -> None:
    path = tmp_path / "bestellung.txt"
    path.write_bytes(b"name=Max Muster\nmenge=3\n")
    assert FileGoalCheck(path, CONTAINS).check(task) is False


def test_missing_file_is_false(tmp_path: Path, task: Task) -> None:
    assert FileGoalCheck(tmp_path / "fehlt.txt", CONTAINS).check(task) is False


def test_invalid_utf8_is_false_even_if_ascii_parts_match(tmp_path: Path, task: Task) -> None:
    path = tmp_path / "kaputt.txt"
    path.write_bytes(b"name=Max Muster\xff\xfe\nmenge=2\n")
    assert FileGoalCheck(path, CONTAINS).check(task) is False


def test_directory_instead_of_file_is_false(tmp_path: Path, task: Task) -> None:
    assert FileGoalCheck(tmp_path, CONTAINS).check(task) is False


def test_check_reads_current_content_each_time(tmp_path: Path, task: Task) -> None:
    path = tmp_path / "notiz.txt"
    goal = FileGoalCheck(path, ("Hallo BDS421",))
    assert goal.check(task) is False
    path.write_bytes(b"Hallo BDS421")
    assert goal.check(task) is True


def test_empty_contains_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ValueError):  # noqa: PT011
        FileGoalCheck(tmp_path / "x.txt", ())
