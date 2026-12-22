"""Ziel `SqliteGoal` in der Aufgabendatei (docs/SPEC-GNUCASH.md, Abschnitte 2 und 11).

- `kind: "sqlite"` Pflicht; ohne `kind` bleibt das Ziel ein `FileGoal`.
- `path: str` (die Regel „unter /out/“ erzwingt erst `load_templates`, nicht das Modell).
- `checks`: nicht leere Liste von `{query: str (nicht leer), equals: str}`.
- `frozen`, fremde Felder verboten (wie `ClipboardGoal` und `DomGoal`).
- `GoalSpec = FileGoal | ClipboardGoal | DomGoal | SqliteGoal`.

Annahmen des test-writer:
- `equals` wird nicht getrimmt (Abschnitt 3: „Der Text muss genau `equals` sein“).
- Auch ein einzelner Check verbietet fremde Felder (Tippfehler wie `equal` fallen sonst nicht auf).
"""

from __future__ import annotations

import json
import typing
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from click_agent.cli import (
    ClipboardGoal,
    DomGoal,
    FileGoal,
    GoalSpec,
    SqliteGoal,
    TaskFile,
    load_task_file,
)

COUNT_QUERY = "SELECT count(*) FROM transactions WHERE num='K-0815'"
ROWS_QUERY = "SELECT id, name, active FROM vendors"


def task_data(goal: object, **extra: object) -> dict[str, object]:
    data: dict[str, object] = {
        "task": {
            "id": "gnucash-porto",
            "goal": "Buche in GnuCash eine Barzahlung für Porto.",
            "screen": {"width": 1280, "height": 800},
            "allowed_kinds": ["click", "type_text", "key", "wait"],
        },
        "goal": goal,
        "launch": ["/app/sandbox/gnucash/start.sh", "gnucash-porto"],
    }
    data.update(extra)
    return data


def sqlite(**overrides: object) -> dict[str, object]:
    data: dict[str, object] = {
        "kind": "sqlite",
        "path": "/out/gnucash/gnucash-porto.gnucash",
        "checks": [
            {"query": COUNT_QUERY, "equals": "1"},
            {"query": ROWS_QUERY, "equals": "70001|Bürobedarf Müller GmbH|1"},
        ],
    }
    data.update(overrides)
    return data


def without(data: dict[str, object], key: str) -> dict[str, object]:
    return {k: v for k, v in data.items() if k != key}


def load(goal: object) -> SqliteGoal:
    loaded = TaskFile.model_validate(task_data(goal))
    assert isinstance(loaded.goal, SqliteGoal)
    return loaded.goal


def pairs(goal: SqliteGoal) -> list[tuple[str, str]]:
    return [(c.query, c.equals) for c in goal.checks]


def test_goal_spec_union_contains_sqlite_goal() -> None:
    assert set(typing.get_args(GoalSpec)) == {FileGoal, ClipboardGoal, DomGoal, SqliteGoal}


# --- gültige Werte --------------------------------------------------------------------------------


def test_sqlite_goal_loads_with_all_values() -> None:
    goal = load(sqlite())
    assert goal.kind == "sqlite"
    assert goal.path == "/out/gnucash/gnucash-porto.gnucash"
    assert pairs(goal) == [
        (COUNT_QUERY, "1"),
        (ROWS_QUERY, "70001|Bürobedarf Müller GmbH|1"),
    ]


def test_sqlite_goal_loads_from_disk(tmp_path: Path) -> None:
    path = tmp_path / "gnucash-porto.json"
    path.write_text(json.dumps(task_data(sqlite())), encoding="utf-8")
    loaded = load_task_file(path)
    assert isinstance(loaded.goal, SqliteGoal)
    assert pairs(loaded.goal)[0] == (COUNT_QUERY, "1")


def test_single_check_is_enough() -> None:
    goal = load(sqlite(checks=[{"query": "SELECT 1", "equals": "1"}]))
    assert pairs(goal) == [("SELECT 1", "1")]


def test_check_order_is_kept() -> None:
    checks = [{"query": f"SELECT {i}", "equals": str(i)} for i in range(5)]
    assert [q for q, _ in pairs(load(sqlite(checks=checks)))] == [f"SELECT {i}" for i in range(5)]


def test_equals_is_kept_exactly_without_trimming() -> None:
    goal = load(sqlite(checks=[{"query": "SELECT 1", "equals": " 1 \n"}]))
    assert pairs(goal) == [("SELECT 1", " 1 \n")]


def test_empty_equals_is_allowed() -> None:
    # Abschnitt 2 verlangt nur für `query` einen nicht leeren Text.
    goal = load(sqlite(checks=[{"query": "SELECT ''", "equals": ""}]))
    assert pairs(goal) == [("SELECT ''", "")]


def test_goal_without_kind_stays_file_goal() -> None:
    loaded = TaskFile.model_validate(task_data({"path": "/out/notiz.txt", "contains": ["Hallo"]}))
    assert isinstance(loaded.goal, FileGoal)


@settings(max_examples=100, deadline=None)
@given(
    query=st.text(min_size=1, max_size=200),
    equals=st.text(max_size=200),
)
def test_every_nonempty_query_and_any_equals_are_kept(query: str, equals: str) -> None:
    goal = load(sqlite(checks=[{"query": query, "equals": equals}]))
    assert pairs(goal) == [(query, equals)]


# --- abgelehnte Werte -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "goal",
    [
        pytest.param(without(sqlite(), "kind"), id="kind-fehlt"),
        pytest.param(sqlite(kind="SQLITE"), id="kind-gross"),
        pytest.param(sqlite(kind="sql"), id="kind-unbekannt"),
        pytest.param(without(sqlite(), "path"), id="path-fehlt"),
        pytest.param(without(sqlite(), "checks"), id="checks-fehlt"),
        pytest.param(sqlite(checks=[]), id="checks-leer"),
        pytest.param(sqlite(checks="SELECT 1"), id="checks-text"),
        pytest.param(sqlite(checks=[{"query": "", "equals": "1"}]), id="query-leer"),
        pytest.param(sqlite(checks=[{"equals": "1"}]), id="query-fehlt"),
        pytest.param(sqlite(checks=[{"query": "SELECT 1"}]), id="equals-fehlt"),
        pytest.param(sqlite(checks=[{"query": "SELECT 1", "equals": 1}]), id="equals-zahl"),
        pytest.param(sqlite(checks=[{"query": "SELECT 1", "equals": None}]), id="equals-null"),
        pytest.param(sqlite(checks=[{"query": 1, "equals": "1"}]), id="query-zahl"),
        pytest.param(sqlite(checks=[["SELECT 1", "1"]]), id="check-als-liste"),
        pytest.param(
            sqlite(checks=[{"query": "SELECT 1", "equals": "1", "equal": "2"}]),
            id="check-fremdes-feld",
        ),
        pytest.param(sqlite(extra="x"), id="fremdes-feld"),
        pytest.param(sqlite(contains=["x"]), id="feld-von-file"),
        pytest.param(sqlite(equals="1"), id="feld-von-clipboard"),
        pytest.param(sqlite(window_class="gnucash"), id="feld-window-class"),
        pytest.param(sqlite(cdp_url="http://127.0.0.1:9222"), id="feld-von-dom"),
        pytest.param(sqlite(query="SELECT 1"), id="query-auf-oberster-ebene"),
    ],
)
def test_invalid_sqlite_goal_is_rejected(goal: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        TaskFile.model_validate(task_data(goal))


def test_sqlite_goal_with_browser_toolset_is_rejected() -> None:
    # Bestehende Regel: toolset "browser" verlangt ein DOM-Ziel.
    with pytest.raises(ValidationError):
        TaskFile.model_validate(task_data(sqlite(), toolset="browser"))


def test_invalid_sqlite_goal_in_file_is_value_error(tmp_path: Path) -> None:
    path = tmp_path / "gnucash-porto.json"
    path.write_text(json.dumps(task_data(sqlite(checks=[]))), encoding="utf-8")
    with pytest.raises(ValueError):  # noqa: PT011  (load_task_file meldet ValueError)
        load_task_file(path)


def test_sqlite_goal_is_frozen() -> None:
    goal = SqliteGoal.model_validate(sqlite())
    with pytest.raises(ValidationError):
        goal.path = "/out/anders.gnucash"  # type: ignore[misc]  # frozen: Zuweisung muss scheitern


def test_sqlite_goal_model_validates_directly() -> None:
    goal = SqliteGoal.model_validate(sqlite())
    assert goal.kind == "sqlite"
    with pytest.raises(ValidationError):
        SqliteGoal.model_validate(without(sqlite(), "kind"))
