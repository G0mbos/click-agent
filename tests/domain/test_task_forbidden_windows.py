"""`Task.forbidden_windows` und `Observation.windows` (Auftrag „verbotene Fenster“, Punkte 1 und 2).

- `Task.forbidden_windows: tuple[str, ...] = ()`; jeder Eintrag nicht leer, höchstens 100 Zeichen,
  keine Steuerzeichen, sonst `ValidationError`. Alte Aufgaben ohne das Feld laden unverändert.
- `Observation.windows: tuple[str, ...] = ()`: Titel aller sichtbaren Fenster.

Zugriff über `model_validate`/`model_dump`, damit mypy ohne die neuen Felder grün bleibt.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from click_agent.core.protocols import Observation
from click_agent.domain.task import ScreenSize, Task
from click_agent.taskfile import load_task_file


def base_data() -> dict[str, object]:
    return {
        "id": "t",
        "goal": "Ziel",
        "screen": {"width": 1280, "height": 800},
        "allowed_kinds": ["click"],
    }


def task_with(forbidden: object) -> Task:
    return Task.model_validate({**base_data(), "forbidden_windows": forbidden})


def forbidden_of(task: Task) -> object:
    return task.model_dump()["forbidden_windows"]


# --- Task: Standard und gültige Werte ------------------------------------------------------------


def test_forbidden_windows_default_to_empty_tuple() -> None:
    task = Task(
        id="t", goal="Ziel", screen=ScreenSize(width=1, height=1), allowed_kinds=frozenset()
    )
    assert forbidden_of(task) == ()


def test_forbidden_windows_are_kept_as_tuple_in_order() -> None:
    task = task_with(["Neues Konto", "Neue Konten", "Konto bearbeiten"])
    assert forbidden_of(task) == ("Neues Konto", "Neue Konten", "Konto bearbeiten")


def test_forbidden_windows_may_be_empty_list() -> None:
    assert forbidden_of(task_with([])) == ()


def test_forbidden_window_with_exactly_100_characters_is_accepted() -> None:
    assert forbidden_of(task_with(["x" * 100])) == ("x" * 100,)


def test_forbidden_window_with_umlauts_and_punctuation_is_accepted() -> None:
    entry = "Konto bearbeiten \u2013 Ä/Ö (3) …"
    assert forbidden_of(task_with([entry])) == (entry,)


def test_forbidden_windows_survive_json_roundtrip() -> None:
    task = task_with(["Neues Konto", "Konto bearbeiten"])
    again = Task.model_validate_json(task.model_dump_json())
    assert again == task
    assert forbidden_of(again) == ("Neues Konto", "Konto bearbeiten")


def test_tasks_with_different_forbidden_windows_are_not_equal() -> None:
    assert task_with(["Neues Konto"]) != task_with(["Konto bearbeiten"])


# --- Task: ungültige Werte -----------------------------------------------------------------------


@pytest.mark.parametrize(
    "entry",
    [
        pytest.param("", id="leer"),
        pytest.param("x" * 101, id="101-zeichen"),
        pytest.param("Neues\nKonto", id="zeilenumbruch"),
        pytest.param("Neues\tKonto", id="tab"),
        pytest.param("Neues Konto\r", id="wagenruecklauf"),
        pytest.param("\x00", id="nullbyte"),
        pytest.param("Konto\x1b[31m", id="escape"),
        pytest.param("Konto\x7f", id="delete"),
    ],
)
def test_invalid_forbidden_window_entry_is_rejected(entry: str) -> None:
    with pytest.raises(ValidationError):
        task_with([entry])


def test_one_invalid_entry_rejects_the_whole_list() -> None:
    with pytest.raises(ValidationError):
        task_with(["Neues Konto", ""])


@pytest.mark.parametrize(
    "value",
    [
        pytest.param("Neues Konto", id="string-statt-liste"),
        pytest.param([1, 2], id="zahlen"),
        pytest.param([None], id="none"),
    ],
)
def test_forbidden_windows_with_wrong_type_is_rejected(value: object) -> None:
    with pytest.raises(ValidationError):
        task_with(value)


@given(st.text(min_size=1, max_size=100).filter(lambda t: all(c.isprintable() for c in t)))
def test_any_printable_entry_up_to_100_characters_is_kept_unchanged(entry: str) -> None:
    assert forbidden_of(task_with([entry])) == (entry,)


@given(
    st.text(max_size=50),
    st.sampled_from([chr(c) for c in range(0x20)] + ["\x7f"]),
    st.text(max_size=49),
)
def test_any_entry_with_a_control_character_is_rejected(
    prefix: str, control: str, suffix: str
) -> None:
    with pytest.raises(ValidationError):
        task_with([prefix + control + suffix])


# --- Laden aus der Aufgabendatei -----------------------------------------------------------------


def _taskfile_data(task_extra: dict[str, object]) -> dict[str, object]:
    return {
        "task": {**base_data(), **task_extra},
        "goal": {"kind": "file", "path": "/out/notiz.txt", "contains": ["Hallo"]},
        "launch": ["/usr/bin/true"],
    }


def test_task_file_without_field_loads_with_empty_forbidden_windows(tmp_path: Path) -> None:
    path = tmp_path / "alt.json"
    path.write_text(json.dumps(_taskfile_data({})), encoding="utf-8")
    assert forbidden_of(load_task_file(path).task) == ()


def test_task_file_loads_forbidden_windows(tmp_path: Path) -> None:
    path = tmp_path / "neu.json"
    data = _taskfile_data({"forbidden_windows": ["Neues Konto", "Konto bearbeiten"]})
    path.write_text(json.dumps(data), encoding="utf-8")
    assert forbidden_of(load_task_file(path).task) == ("Neues Konto", "Konto bearbeiten")


def test_task_file_with_invalid_forbidden_window_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "kaputt.json"
    path.write_text(json.dumps(_taskfile_data({"forbidden_windows": [""]})), encoding="utf-8")
    with pytest.raises(ValueError):  # noqa: PT011  (load_task_file meldet ValueError-Unterklassen)
        load_task_file(path)


# --- Observation.windows -------------------------------------------------------------------------


def _observation_data() -> dict[str, object]:
    return {"fingerprint": "fp", "size": {"width": 10, "height": 10}, "image": b"\x89PNG"}


def test_observation_windows_default_to_empty_tuple() -> None:
    observation = Observation(fingerprint="fp", size=ScreenSize(width=10, height=10), image=b"")
    assert observation.model_dump()["windows"] == ()


def test_observation_keeps_window_titles() -> None:
    observation = Observation.model_validate(
        {**_observation_data(), "windows": ["GnuCash", "Neues Konto"]}
    )
    assert observation.model_dump()["windows"] == ("GnuCash", "Neues Konto")


def test_observation_with_windows_survives_json_roundtrip() -> None:
    observation = Observation.model_validate(
        {**_observation_data(), "windows": ["GnuCash \u2013 Ä", "Neues Konto"]}
    )
    again = Observation.model_validate_json(observation.model_dump_json())
    assert again == observation


def test_observations_with_different_windows_are_not_equal() -> None:
    a = Observation.model_validate({**_observation_data(), "windows": ["A"]})
    b = Observation.model_validate({**_observation_data(), "windows": ["B"]})
    assert a != b
