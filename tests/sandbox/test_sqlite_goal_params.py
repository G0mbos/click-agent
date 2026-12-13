"""Gebundene Parameter in `SqliteCheck` (docs/SPEC-ZUORDNEN.md, Abschnitt 5).

- `SqliteCheck.params: dict[str, str]`, Vorgabe leer; leere `params` erscheinen nicht im Dump
  (bestehende Aufgabendateien bleiben unverändert serialisierbar).
- `SqliteGoalCheck` bzw. `build_goal_check` binden `params` als benannte SQLite-Parameter
  (`:name`); Werte stehen nie im SQL-Text, Hochkommas und `; DROP TABLE` sind harmlos.
- Fehlt ein Parameter, den die Abfrage braucht, ist das Ergebnis `False` (fail closed).

Echte SQLite-Dateien in `tmp_path`, ohne Netz und ohne Modell.
"""

from __future__ import annotations

import sqlite3
import tempfile
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from sandbox_fakes import FakeCommandRunner

from click_agent.domain.actions import ActionKind
from click_agent.domain.task import ScreenSize, Task
from click_agent.sandbox.goal import build_goal_check
from click_agent.taskfile import SqliteCheck, SqliteGoal

TASK = Task(
    id="gnucash-porto-plan",
    goal="Porto bar buchen",
    screen=ScreenSize(width=1280, height=800),
    allowed_kinds=frozenset({ActionKind.CLICK}),
)


def make_db(path: Path) -> Path:
    conn = sqlite3.connect(path)
    try:
        conn.execute("CREATE TABLE t (num TEXT, description TEXT)")
        conn.execute("INSERT INTO t VALUES ('K-0815', 'Briefmarken')")
        conn.execute("INSERT INTO t VALUES ('K-0816', 'Miete')")
        conn.commit()
    finally:
        conn.close()
    return path


def add_row(path: Path, num: str, description: str) -> None:
    conn = sqlite3.connect(path)
    try:
        conn.execute("INSERT INTO t VALUES (?, ?)", (num, description))
        conn.commit()
    finally:
        conn.close()


def table_names(path: Path) -> list[str]:
    conn = sqlite3.connect(path)
    try:
        rows = conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    finally:
        conn.close()
    return sorted(str(row[0]) for row in rows)


def goal(path: Path, query: str, equals: str, params: dict[str, str] | None) -> SqliteGoal:
    check: dict[str, object] = {"query": query, "equals": equals}
    if params is not None:
        check["params"] = params
    return SqliteGoal.model_validate({"kind": "sqlite", "path": str(path), "checks": [check]})


def run(spec: SqliteGoal) -> bool:
    return build_goal_check(spec, FakeCommandRunner()).check(TASK)


@pytest.fixture
def db(tmp_path: Path) -> Path:
    return make_db(tmp_path / "buch.gnucash")


# --- Modell ---------------------------------------------------------------------------------------


def test_params_default_to_empty() -> None:
    assert SqliteCheck(query="SELECT 1", equals="1").params == {}


def test_empty_params_are_not_dumped() -> None:
    assert "params" not in SqliteCheck(query="SELECT 1", equals="1").model_dump()


def test_given_params_are_dumped() -> None:
    check = SqliteCheck(query="SELECT :a", equals="x", params={"a": "x"})
    assert check.model_dump()["params"] == {"a": "x"}


# --- Bindung --------------------------------------------------------------------------------------


def test_named_parameter_is_bound(db: Path) -> None:
    query = "SELECT description FROM t WHERE num = :beleg"
    assert run(goal(db, query, "Briefmarken", {"beleg": "K-0815"})) is True
    assert run(goal(db, query, "Briefmarken", {"beleg": "K-0816"})) is False


def test_parameter_may_be_used_twice(db: Path) -> None:
    query = "SELECT count(*) FROM t WHERE num = :beleg OR description = :beleg"
    assert run(goal(db, query, "1", {"beleg": "K-0815"})) is True


def test_unused_parameters_are_harmless(db: Path) -> None:
    query = "SELECT description FROM t WHERE num = :beleg"
    params = {"beleg": "K-0815", "betrag": "8,50"}
    assert run(goal(db, query, "Briefmarken", params)) is True


def test_missing_parameter_fails_closed(db: Path) -> None:
    query = "SELECT description FROM t WHERE num = :beleg"
    assert run(goal(db, query, "Briefmarken", {"anderer": "K-0815"})) is False
    assert run(goal(db, query, "Briefmarken", None)) is False


@pytest.mark.parametrize(
    "value",
    [
        "O'Brien",
        "K'1; DROP TABLE t; --",
        "'; DELETE FROM t; --",
        '" OR 1=1 --',
    ],
)
def test_values_with_quotes_are_data_not_sql(db: Path, value: str) -> None:
    add_row(db, value, "eingeschleust")
    query = "SELECT description FROM t WHERE num = :beleg"
    assert run(goal(db, query, "eingeschleust", {"beleg": value})) is True
    assert table_names(db) == ["t"]
    conn = sqlite3.connect(db)
    try:
        assert conn.execute("SELECT count(*) FROM t").fetchone()[0] == 3
    finally:
        conn.close()


def test_injection_value_does_not_match_other_rows(db: Path) -> None:
    query = "SELECT count(*) FROM t WHERE num = :beleg"
    assert run(goal(db, query, "0", {"beleg": "x' OR '1'='1"})) is True


@settings(max_examples=40, deadline=None)
@given(
    value=st.text(
        alphabet=st.characters(categories=("L", "N", "P", "S", "Zs")), min_size=1, max_size=40
    )
)
def test_any_text_value_round_trips_through_binding(value: str) -> None:
    """Invariante: `SELECT :v` liefert genau den gebundenen Text zurück (eigene Datei je Fall)."""
    with tempfile.TemporaryDirectory() as directory:
        path = make_db(Path(directory) / "buch.gnucash")
        assert run(goal(path, "SELECT :v", value, {"v": value})) is True
