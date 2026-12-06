"""Ziel in der Aufgabendatei: `FileGoal | ClipboardGoal` (docs/SPEC-RECHNER.md, Abschnitte 2 und 6).

- Ohne `kind` ist das Ziel ein `FileGoal` (alte Dateien bleiben gültig).
- `ClipboardGoal`: `kind` Pflicht, `window_class` nach `^[A-Za-z0-9_.-]{1,64}$` (keine Optionen
  einschleusbar), `equals` 1 bis 100 Zeichen nach dem Trimmen.
- Unbekanntes `kind` oder fremde Felder: Validierungsfehler (`ValueError` aus `load_task_file`).

Annahme des test-writer: Das Muster aus Abschnitt 2 allein ließe `--sync` zu, Abschnitt 6 verlangt
aber, dass `--sync` abgelehnt wird (Zweck: keine Optionen). Deshalb gilt hier zusätzlich: kein
führender Bindestrich. Siehe offene Frage im Bericht.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from click_agent.cli import ClipboardGoal, FileGoal, TaskFile, load_task_file

WINDOW_CLASS = re.compile(r"[A-Za-z0-9_.-]{1,64}")


def valid_window_class(value: str) -> bool:
    return WINDOW_CLASS.fullmatch(value) is not None and not value.startswith("-")


def task_data(goal: object) -> dict[str, object]:
    return {
        "task": {
            "id": "rechner",
            "goal": "Berechne 127 * 48 - 1234.",
            "screen": {"width": 1280, "height": 800},
            "allowed_kinds": ["click", "type_text", "key", "wait"],
        },
        "goal": goal,
        "launch": ["galculator"],
    }


def clipboard(**overrides: object) -> dict[str, object]:
    data: dict[str, object] = {
        "kind": "clipboard",
        "window_class": "galculator",
        "equals": "4862",
    }
    data.update(overrides)
    return data


def load(goal: object) -> TaskFile:
    return TaskFile.model_validate(task_data(goal))


# --- FileGoal -------------------------------------------------------------------------------------


def test_goal_without_kind_is_file_goal() -> None:
    loaded = load({"path": "/out/notiz.txt", "contains": ["Hallo BDS421"]})
    assert isinstance(loaded.goal, FileGoal)
    assert loaded.goal.kind == "file"
    assert loaded.goal.path == "/out/notiz.txt"
    assert loaded.goal.contains == ("Hallo BDS421",)


def test_goal_with_kind_file_is_file_goal() -> None:
    loaded = load({"kind": "file", "path": "/out/a.txt", "contains": ["a", "b"]})
    assert isinstance(loaded.goal, FileGoal)
    assert loaded.goal.contains == ("a", "b")


def test_old_task_file_without_kind_loads_from_disk(tmp_path: Path) -> None:
    path = tmp_path / "alt.json"
    data = task_data({"path": "/out/bestellung.txt", "contains": ["menge=2"]})
    path.write_text(json.dumps(data), encoding="utf-8")
    loaded = load_task_file(path)
    assert isinstance(loaded.goal, FileGoal)
    assert loaded.goal.path == "/out/bestellung.txt"


@pytest.mark.parametrize(
    "goal",
    [
        pytest.param({"path": "/out/a.txt", "contains": []}, id="contains-leer"),
        pytest.param({"path": "/out/a.txt"}, id="contains-fehlt"),
        pytest.param({"contains": ["a"]}, id="path-fehlt"),
        pytest.param({"path": "/out/a.txt", "contains": ["a"], "x": 1}, id="fremdes-feld"),
        pytest.param(
            {"kind": "file", "path": "/out/a.txt", "contains": ["a"], "equals": "a"},
            id="feld-von-clipboard",
        ),
    ],
)
def test_invalid_file_goal_is_rejected(goal: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        load(goal)


def test_file_goal_is_frozen() -> None:
    goal = FileGoal.model_validate({"path": "/out/a.txt", "contains": ["a"]})
    with pytest.raises(ValidationError):
        goal.path = "/out/b.txt"  # type: ignore[misc]  # frozen: Zuweisung muss scheitern


# --- ClipboardGoal --------------------------------------------------------------------------------


def test_clipboard_goal_loads() -> None:
    loaded = load(clipboard())
    assert isinstance(loaded.goal, ClipboardGoal)
    assert loaded.goal.kind == "clipboard"
    assert loaded.goal.window_class == "galculator"
    assert loaded.goal.equals == "4862"


def test_clipboard_goal_from_disk(tmp_path: Path) -> None:
    path = tmp_path / "rechner.json"
    path.write_text(json.dumps(task_data(clipboard())), encoding="utf-8")
    loaded = load_task_file(path)
    assert isinstance(loaded.goal, ClipboardGoal)


@pytest.mark.parametrize(
    "window_class",
    [
        pytest.param("--sync", id="option"),
        pytest.param("-", id="nur-strich"),
        pytest.param("-galculator", id="fuehrender-strich"),
        pytest.param("gal culator", id="leerzeichen-innen"),
        pytest.param(" galculator", id="leerzeichen-vorn"),
        pytest.param("galculator ", id="leerzeichen-hinten"),
        pytest.param("", id="leer"),
        pytest.param("galculator\n", id="zeilenumbruch-hinten"),
        pytest.param("a;rm -rf /", id="shell"),
        pytest.param("gal$(id)", id="substitution"),
        pytest.param("galcülator", id="umlaut"),
        pytest.param("a" * 65, id="65-zeichen"),
    ],
)
def test_clipboard_window_class_outside_pattern_is_rejected(window_class: str) -> None:
    with pytest.raises(ValidationError):
        load(clipboard(window_class=window_class))


@pytest.mark.parametrize(
    "window_class",
    ["galculator", "Galculator", "a", "a" * 64, "org.gnome.Calc-2_x", "galculator-", ".x", "_"],
)
def test_window_class_matching_pattern_is_accepted(window_class: str) -> None:
    loaded = load(clipboard(window_class=window_class))
    assert isinstance(loaded.goal, ClipboardGoal)
    assert loaded.goal.window_class == window_class


@settings(max_examples=150, deadline=None)
@given(st.from_regex(WINDOW_CLASS, fullmatch=True).filter(valid_window_class))
def test_every_window_class_matching_the_pattern_is_kept_unchanged(window_class: str) -> None:
    loaded = load(clipboard(window_class=window_class))
    assert isinstance(loaded.goal, ClipboardGoal)
    assert loaded.goal.window_class == window_class


@settings(max_examples=200, deadline=None, suppress_health_check=[HealthCheck.filter_too_much])
@given(
    st.one_of(
        st.text(max_size=70),
        st.from_regex(WINDOW_CLASS, fullmatch=True).map(lambda t: "-" + t[:63]),
    ).filter(lambda t: not valid_window_class(t))
)
def test_every_window_class_outside_the_pattern_is_rejected(window_class: str) -> None:
    with pytest.raises(ValidationError):
        load(clipboard(window_class=window_class))


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("4862", "4862"), ("  4862 ", "4862"), ("\t4862\n", "4862"), ("x" * 100, "x" * 100)],
)
def test_clipboard_equals_is_trimmed(raw: str, expected: str) -> None:
    loaded = load(clipboard(equals=raw))
    assert isinstance(loaded.goal, ClipboardGoal)
    assert loaded.goal.equals == expected


@pytest.mark.parametrize(
    "equals",
    [
        pytest.param("", id="leer"),
        pytest.param("   ", id="nur-leerzeichen"),
        pytest.param("\n\t", id="nur-umbruch"),
        pytest.param("x" * 101, id="101-zeichen"),
    ],
)
def test_clipboard_equals_outside_limits_is_rejected(equals: str) -> None:
    with pytest.raises(ValidationError):
        load(clipboard(equals=equals))


@settings(max_examples=100, deadline=None)
@given(
    core=st.text(
        alphabet=st.characters(codec="ascii", categories=["L", "N", "P", "S"]),
        min_size=1,
        max_size=100,
    ),
    left=st.text(alphabet=" \t\n", max_size=5),
    right=st.text(alphabet=" \t\n", max_size=5),
)
def test_equals_keeps_inner_text_and_drops_edge_whitespace(
    core: str, left: str, right: str
) -> None:
    loaded = load(clipboard(equals=f"{left}{core}{right}"))
    assert isinstance(loaded.goal, ClipboardGoal)
    assert loaded.goal.equals == core


@pytest.mark.parametrize(
    "goal",
    [
        pytest.param({k: v for k, v in clipboard().items() if k != "kind"}, id="kind-fehlt"),
        pytest.param(clipboard(kind="screen"), id="kind-unbekannt"),
        pytest.param(clipboard(kind="Clipboard"), id="kind-gross"),
        pytest.param(clipboard(extra="x"), id="fremdes-feld"),
        pytest.param(clipboard(path="/out/a.txt"), id="feld-von-file"),
        pytest.param({"kind": "clipboard", "equals": "4862"}, id="window-class-fehlt"),
        pytest.param({"kind": "clipboard", "window_class": "galculator"}, id="equals-fehlt"),
    ],
)
def test_invalid_clipboard_goal_is_rejected(goal: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        load(goal)


def test_unknown_kind_in_file_is_value_error(tmp_path: Path) -> None:
    path = tmp_path / "aufgabe.json"
    path.write_text(json.dumps(task_data(clipboard(kind="registry"))), encoding="utf-8")
    with pytest.raises(ValueError):  # noqa: PT011  (load_task_file meldet ValueError)
        load_task_file(path)


def test_clipboard_goal_is_frozen() -> None:
    goal = ClipboardGoal.model_validate(clipboard())
    with pytest.raises(ValidationError):
        goal.equals = "1"  # type: ignore[misc]  # frozen: Zuweisung muss scheitern
