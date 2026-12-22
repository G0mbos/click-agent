"""`SqliteGoalCheck` und `build_goal_check` für `SqliteGoal` (docs/SPEC-GNUCASH.md, 1, 3, 11).

- Nur lesend (`file:…?mode=ro`, `uri=True`, `PRAGMA query_only=ON`), neue Verbindung je Prüfung,
  die Verbindung wird immer geschlossen.
- Ergebniszeilen → Text: Spalten mit `|`, Zeilen mit `;`, Werte per `str()`, NULL → leerer Text.
- `True` nur, wenn alle Checks genau passen. Jede Ausnahme → `False` (fail closed).
- Die Datei bleibt byte-gleich; eine schreibende Abfrage scheitert.

Alle Tests arbeiten mit echten SQLite-Dateien in `tmp_path`, ohne Netz und ohne Modell.
"""

from __future__ import annotations

import inspect
import sqlite3
import tempfile
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any, ClassVar

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from click_agent.cli import SqliteGoal
from click_agent.core.protocols import GoalCheck
from click_agent.domain.actions import ActionKind
from click_agent.domain.task import ScreenSize, Task
from click_agent.sandbox.commands import CommandError
from click_agent.sandbox.dom import PageText
from click_agent.sandbox.goal import FileGoalCheck, SqliteGoalCheck, build_goal_check
from click_agent.taskfile import ClipboardGoal, DomGoal, FileGoal


@pytest.fixture
def task() -> Task:
    return Task(
        id="gnucash-porto",
        goal="Porto bar buchen",
        screen=ScreenSize(width=1280, height=800),
        allowed_kinds=frozenset({ActionKind.CLICK}),
    )


def make_db(path: Path, *statements: str) -> Path:
    """Legt eine SQLite-Datei an und führt die Anweisungen aus (Rollback-Journal, wie GnuCash)."""
    conn = sqlite3.connect(path)
    try:
        for statement in statements:
            conn.execute(statement)
        conn.commit()
    finally:
        conn.close()
    return path


@pytest.fixture
def db(tmp_path: Path) -> Path:
    return make_db(
        tmp_path / "buch.gnucash",
        "CREATE TABLE t (a INTEGER, b TEXT, c TEXT)",
        "INSERT INTO t VALUES (1, 'eins', NULL)",
        "INSERT INTO t VALUES (2, 'zwei', 'x')",
    )


def row_count(path: Path) -> int:
    conn = sqlite3.connect(path)
    try:
        value = conn.execute("SELECT count(*) FROM t").fetchone()[0]
    finally:
        conn.close()
    assert isinstance(value, int)
    return value


# --- Schnittstelle --------------------------------------------------------------------------------


def test_sqlite_goal_check_satisfies_protocol(db: Path) -> None:
    check: GoalCheck = SqliteGoalCheck(db, (("SELECT 1", "1"),))
    assert check is not None


def test_default_timeout_is_two_seconds() -> None:
    parameter = inspect.signature(SqliteGoalCheck).parameters["timeout"]
    assert parameter.kind is inspect.Parameter.KEYWORD_ONLY
    assert parameter.default == 2.0


def test_empty_checks_never_count_as_success(db: Path, task: Task) -> None:
    # Fail closed: Ohne Checks darf es kein ERFOLG geben (Ablehnen beim Bau oder False).
    try:
        check = SqliteGoalCheck(db, ())
    except ValueError:
        return
    assert check.check(task) is False


# --- Treffer und Abweichung -----------------------------------------------------------------------


def test_matching_single_value_is_true(db: Path, task: Task) -> None:
    assert SqliteGoalCheck(db, (("SELECT count(*) FROM t", "2"),)).check(task) is True


def test_different_value_is_false(db: Path, task: Task) -> None:
    assert SqliteGoalCheck(db, (("SELECT count(*) FROM t", "3"),)).check(task) is False


@pytest.mark.parametrize(
    "equals",
    [
        pytest.param("2 ", id="leerzeichen-hinten"),
        pytest.param(" 2", id="leerzeichen-vorn"),
        pytest.param("2\n", id="zeilenumbruch"),
        pytest.param("02", id="fuehrende-null"),
        pytest.param("2.0", id="als-kommazahl"),
        pytest.param("", id="leer"),
    ],
)
def test_match_must_be_exact(db: Path, task: Task, equals: str) -> None:
    assert SqliteGoalCheck(db, (("SELECT count(*) FROM t", equals),)).check(task) is False


def test_text_comparison_is_case_sensitive(db: Path, task: Task) -> None:
    query = "SELECT b FROM t WHERE a = 1"
    assert SqliteGoalCheck(db, ((query, "eins"),)).check(task) is True
    assert SqliteGoalCheck(db, ((query, "Eins"),)).check(task) is False


def test_all_checks_matching_is_true(db: Path, task: Task) -> None:
    checks = (("SELECT count(*) FROM t", "2"), ("SELECT b FROM t WHERE a = 2", "zwei"))
    assert SqliteGoalCheck(db, checks).check(task) is True


@pytest.mark.parametrize("wrong", [0, 1, 2])
def test_one_failing_check_among_several_is_false(db: Path, task: Task, wrong: int) -> None:
    checks = [
        ("SELECT count(*) FROM t", "2"),
        ("SELECT b FROM t WHERE a = 2", "zwei"),
        ("SELECT max(a) FROM t", "2"),
    ]
    query, _ = checks[wrong]
    checks[wrong] = (query, "falsch")
    assert SqliteGoalCheck(db, tuple(checks)).check(task) is False


# --- Format: Spalten, Zeilen, NULL ----------------------------------------------------------------


def test_columns_are_joined_with_pipe(db: Path, task: Task) -> None:
    query = "SELECT a, b FROM t WHERE a = 2"
    assert SqliteGoalCheck(db, ((query, "2|zwei"),)).check(task) is True


def test_rows_are_joined_with_semicolon(db: Path, task: Task) -> None:
    query = "SELECT a, b FROM t ORDER BY a"
    assert SqliteGoalCheck(db, ((query, "1|eins;2|zwei"),)).check(task) is True


def test_row_order_matters(db: Path, task: Task) -> None:
    query = "SELECT a, b FROM t ORDER BY a DESC"
    assert SqliteGoalCheck(db, ((query, "1|eins;2|zwei"),)).check(task) is False


def test_null_becomes_empty_text(db: Path, task: Task) -> None:
    query = "SELECT a, c, b FROM t ORDER BY a"
    assert SqliteGoalCheck(db, ((query, "1||eins;2|x|zwei"),)).check(task) is True


def test_null_is_not_the_word_none(db: Path, task: Task) -> None:
    query = "SELECT c FROM t WHERE a = 1"
    assert SqliteGoalCheck(db, ((query, "None"),)).check(task) is False
    assert SqliteGoalCheck(db, ((query, "NULL"),)).check(task) is False
    assert SqliteGoalCheck(db, ((query, ""),)).check(task) is True


def test_values_use_str(db: Path, task: Task) -> None:
    checks = (
        ("SELECT -850", "-850"),
        ("SELECT 2.5", "2.5"),
        ("SELECT 7 * 100 / 100", "7"),
        ("SELECT 'Bürobedarf Müller GmbH'", "Bürobedarf Müller GmbH"),
    )
    assert SqliteGoalCheck(db, checks).check(task) is True


def test_empty_result_is_empty_text(db: Path, task: Task) -> None:
    query = "SELECT a FROM t WHERE a > 99"
    assert SqliteGoalCheck(db, ((query, ""),)).check(task) is True
    assert SqliteGoalCheck(db, ((query, "0"),)).check(task) is False


cell = st.one_of(
    st.none(),
    st.integers(min_value=-(2**63), max_value=2**63 - 1),
    st.text(
        alphabet=st.characters(codec="utf-8", exclude_characters="\x00|;"),
        max_size=20,
    ),
)


def expected_text(rows: Sequence[tuple[object, object]]) -> str:
    return ";".join("|".join("" if v is None else str(v) for v in row) for row in rows)


@settings(max_examples=60, deadline=None)
@given(rows=st.lists(st.tuples(cell, cell), max_size=6))
def test_any_rows_are_formatted_as_specified(rows: list[tuple[object, object]]) -> None:
    task = Task(
        id="x",
        goal="x",
        screen=ScreenSize(width=1280, height=800),
        allowed_kinds=frozenset({ActionKind.CLICK}),
    )
    with tempfile.TemporaryDirectory() as tmp:
        path = make_db(Path(tmp) / "p.db", "CREATE TABLE r (x, y)")
        conn = sqlite3.connect(path)
        try:
            conn.executemany("INSERT INTO r VALUES (?, ?)", rows)
            conn.commit()
        finally:
            conn.close()
        query = "SELECT x, y FROM r ORDER BY rowid"
        text = expected_text(rows)
        assert SqliteGoalCheck(path, ((query, text),)).check(task) is True
        assert SqliteGoalCheck(path, ((query, text + "x"),)).check(task) is False


# --- Fehlerpfade: fail closed ---------------------------------------------------------------------


def test_missing_file_is_false_and_not_created(tmp_path: Path, task: Task) -> None:
    path = tmp_path / "fehlt.gnucash"
    assert SqliteGoalCheck(path, (("SELECT 1", "1"),)).check(task) is False
    assert not path.exists()


def test_missing_folder_is_false(tmp_path: Path, task: Task) -> None:
    path = tmp_path / "gnucash" / "fehlt.gnucash"
    assert SqliteGoalCheck(path, (("SELECT 1", "1"),)).check(task) is False
    assert not path.exists()


def test_file_that_is_not_sqlite_is_false(tmp_path: Path, task: Task) -> None:
    path = tmp_path / "kaputt.gnucash"
    path.write_bytes(b"<?xml version='1.0'?><gnc-v2>kein SQLite</gnc-v2>" * 50)
    assert SqliteGoalCheck(path, (("SELECT count(*) FROM t", "0"),)).check(task) is False


def test_empty_file_without_tables_is_false(tmp_path: Path, task: Task) -> None:
    path = tmp_path / "leer.gnucash"
    path.write_bytes(b"")
    assert SqliteGoalCheck(path, (("SELECT count(*) FROM t", "0"),)).check(task) is False


def test_directory_instead_of_file_is_false(tmp_path: Path, task: Task) -> None:
    assert SqliteGoalCheck(tmp_path, (("SELECT 1", "1"),)).check(task) is False


@pytest.mark.parametrize(
    "query",
    [
        pytest.param("SELECT * FROM fehlt", id="tabelle-fehlt"),
        pytest.param("SELECT gibtsnicht FROM t", id="spalte-fehlt"),
        pytest.param("SELEKT 1", id="syntaxfehler"),
        pytest.param("SELECT 1; SELECT 2", id="zwei-anweisungen"),
    ],
)
def test_sql_error_is_false(db: Path, task: Task, query: str) -> None:
    assert SqliteGoalCheck(db, ((query, "1"),)).check(task) is False


def test_sql_error_in_later_check_is_false(db: Path, task: Task) -> None:
    checks = (("SELECT count(*) FROM t", "2"), ("SELECT * FROM fehlt", ""))
    assert SqliteGoalCheck(db, checks).check(task) is False


def test_exclusively_locked_file_is_false_within_timeout(db: Path, task: Task) -> None:
    writer = sqlite3.connect(db, isolation_level=None)
    try:
        writer.execute("BEGIN EXCLUSIVE")
        start = time.monotonic()
        result = SqliteGoalCheck(db, (("SELECT count(*) FROM t", "2"),), timeout=0.2).check(task)
        elapsed = time.monotonic() - start
        writer.execute("ROLLBACK")
    finally:
        writer.close()
    assert result is False
    assert elapsed < 1.5


# --- Nur lesen ------------------------------------------------------------------------------------


def test_file_is_byte_identical_after_checks(db: Path, task: Task) -> None:
    before = db.read_bytes()
    files_before = sorted(p.name for p in db.parent.iterdir())
    goal = SqliteGoalCheck(db, (("SELECT count(*) FROM t", "2"), ("SELECT a, b, c FROM t", "x")))
    goal.check(task)
    SqliteGoalCheck(db, (("SELECT count(*) FROM t", "2"),)).check(task)
    assert db.read_bytes() == before
    assert sorted(p.name for p in db.parent.iterdir()) == files_before


@pytest.mark.parametrize(
    "query",
    [
        pytest.param("INSERT INTO t VALUES (3, 'drei', NULL)", id="insert"),
        pytest.param("DELETE FROM t", id="delete"),
        pytest.param("UPDATE t SET b = 'geaendert'", id="update"),
        pytest.param("DROP TABLE t", id="drop"),
        pytest.param("CREATE TABLE neu (x)", id="create"),
        pytest.param("PRAGMA user_version = 7", id="pragma-schreibt"),
        pytest.param("INSERT INTO t VALUES (3, 'drei', NULL) RETURNING a", id="insert-returning"),
    ],
)
def test_writing_query_fails_and_leaves_file_unchanged(db: Path, task: Task, query: str) -> None:
    before = db.read_bytes()
    # Ohne Nur-Lese-Schutz ergäbe die Abfrage leeren Text bzw. "3" und damit einen Treffer.
    equals = "3" if "RETURNING" in query else ""
    assert SqliteGoalCheck(db, ((query, equals),)).check(task) is False
    assert db.read_bytes() == before
    assert row_count(db) == 2


def test_writing_query_after_matching_checks_changes_nothing(db: Path, task: Task) -> None:
    before = db.read_bytes()
    checks = (("SELECT count(*) FROM t", "2"), ("DELETE FROM t", ""))
    assert SqliteGoalCheck(db, checks).check(task) is False
    assert db.read_bytes() == before


class SpyConnection(sqlite3.Connection):
    closed: ClassVar[list[bool]] = []

    def close(self) -> None:
        SpyConnection.closed.append(True)
        super().close()


@pytest.fixture
def connect_calls(
    monkeypatch: pytest.MonkeyPatch,
) -> list[tuple[tuple[Any, ...], dict[str, Any]]]:
    """Zeichnet `sqlite3.connect` auf (Abschnitt 3 legt den Aufruf wörtlich fest)."""
    calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []
    real_connect = sqlite3.connect
    SpyConnection.closed = []

    # Any: reicht die Argumente unverändert an das echte `sqlite3.connect` durch.
    def spy(*args: Any, **kwargs: Any) -> sqlite3.Connection:  # noqa: ANN401
        calls.append((args, dict(kwargs)))
        kwargs.setdefault("factory", SpyConnection)
        conn: sqlite3.Connection = real_connect(*args, **kwargs)
        return conn

    monkeypatch.setattr(sqlite3, "connect", spy)
    return calls


def test_connection_is_read_only_uri_with_timeout(
    db: Path, task: Task, connect_calls: list[tuple[tuple[Any, ...], dict[str, Any]]]
) -> None:
    SqliteGoalCheck(db, (("SELECT 1", "1"),), timeout=0.7).check(task)
    assert len(connect_calls) == 1
    args, kwargs = connect_calls[0]
    target = str(args[0]) if args else str(kwargs.get("database"))
    assert target.startswith("file:")
    assert "mode=ro" in target
    assert kwargs.get("uri") is True
    assert kwargs.get("timeout") == 0.7


@pytest.mark.parametrize(
    "query", [pytest.param("SELECT 1", id="treffer"), pytest.param("SELEKT", id="sql-fehler")]
)
def test_each_check_opens_and_closes_its_own_connection(
    db: Path,
    task: Task,
    connect_calls: list[tuple[tuple[Any, ...], dict[str, Any]]],
    query: str,
) -> None:
    goal = SqliteGoalCheck(db, ((query, "1"),))
    goal.check(task)
    goal.check(task)
    assert len(connect_calls) == 2
    assert len(SpyConnection.closed) == 2


def test_file_can_be_removed_after_check(db: Path, task: Task) -> None:
    # Unter Windows ließe sich eine noch offene SQLite-Datei nicht löschen.
    SqliteGoalCheck(db, (("SELECT count(*) FROM t", "2"),)).check(task)
    db.unlink()
    assert not db.exists()


# --- aktueller Stand ------------------------------------------------------------------------------


def test_each_check_reads_the_current_state(db: Path, task: Task) -> None:
    goal = SqliteGoalCheck(db, (("SELECT count(*) FROM t", "3"),))
    assert goal.check(task) is False
    make_db(db, "INSERT INTO t VALUES (3, 'drei', NULL)")
    assert goal.check(task) is True
    make_db(db, "DELETE FROM t WHERE a = 3")
    assert goal.check(task) is False


def test_check_sees_file_created_later(tmp_path: Path, task: Task) -> None:
    path = tmp_path / "spaeter.gnucash"
    goal = SqliteGoalCheck(path, (("SELECT count(*) FROM t", "0"),))
    assert goal.check(task) is False
    make_db(path, "CREATE TABLE t (a)")
    assert goal.check(task) is True


def test_uncommitted_change_is_not_seen(db: Path, task: Task) -> None:
    # Abschnitt 1: Eine nicht abgeschlossene Buchung steht nicht in der Datei.
    writer = sqlite3.connect(db, isolation_level=None)
    try:
        writer.execute("BEGIN IMMEDIATE")
        writer.execute("INSERT INTO t VALUES (3, 'drei', NULL)")
        goal = SqliteGoalCheck(db, (("SELECT count(*) FROM t", "2"),), timeout=0.5)
        assert goal.check(task) is True
        writer.execute("COMMIT")
    finally:
        writer.close()
    assert SqliteGoalCheck(db, (("SELECT count(*) FROM t", "3"),)).check(task) is True


def test_gnucash_lock_table_does_not_block_reading(tmp_path: Path, task: Task) -> None:
    # Abschnitt 1: Die GnuCash-Sperre ist nur eine Zeile in `gnclock`, kein SQLite-Lock.
    path = make_db(
        tmp_path / "offen.gnucash",
        "CREATE TABLE gnclock (Hostname varchar(255), PID int)",
        "INSERT INTO gnclock VALUES ('sandbox', 4711)",
        "CREATE TABLE t (a)",
    )
    assert SqliteGoalCheck(path, (("SELECT count(*) FROM t", "0"),)).check(task) is True


# --- build_goal_check -----------------------------------------------------------------------------


class RecordingRunner:
    """`CommandRunner`, der jeden Aufruf merkt; eine SQLite-Prüfung darf ihn nicht benutzen."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, ...]] = []

    def run(self, argv: Sequence[str], *, timeout: float) -> bytes:
        self.calls.append(tuple(argv))
        return b""

    def run_detached(self, argv: Sequence[str], *, timeout: float) -> None:
        self.calls.append(tuple(argv))


def sqlite_goal(path: Path, equals: str) -> SqliteGoal:
    return SqliteGoal.model_validate(
        {
            "kind": "sqlite",
            "path": str(path),
            "checks": [
                {"query": "SELECT count(*) FROM t", "equals": equals},
                {"query": "SELECT b FROM t WHERE a = 1", "equals": "eins"},
            ],
        }
    )


def test_build_goal_check_for_sqlite_goal_is_sqlite_goal_check(db: Path) -> None:
    runner = RecordingRunner()
    assert isinstance(build_goal_check(sqlite_goal(db, "2"), runner), SqliteGoalCheck)
    assert runner.calls == []


def test_build_goal_check_uses_path_and_checks_of_the_goal(db: Path, task: Task) -> None:
    runner = RecordingRunner()
    assert build_goal_check(sqlite_goal(db, "2"), runner).check(task) is True
    assert build_goal_check(sqlite_goal(db, "5"), runner).check(task) is False
    assert build_goal_check(sqlite_goal(db.with_name("fehlt.gnucash"), "2"), runner).check(
        task
    ) is (False)
    assert runner.calls == []


# --- Nachtests aus Mutation Testing ---------------------------------------------------------------


def test_empty_checks_message_is_exact(db: Path) -> None:
    with pytest.raises(ValueError, match=r"^checks darf nicht leer sein$"):
        SqliteGoalCheck(db, ())


def test_default_timeout_reaches_sqlite_connect(
    db: Path, task: Task, connect_calls: list[tuple[tuple[Any, ...], dict[str, Any]]]
) -> None:
    SqliteGoalCheck(db, (("SELECT 1", "1"),)).check(task)
    assert [kwargs.get("timeout") for _, kwargs in connect_calls] == [2.0]


# build_goal_check: Clipboard-, DOM- und Datei-Ziel bekommen ihre Angaben aus dem Ziel.


class ClipboardRunner:
    """Simuliert xdotool und xclip: ein sichtbares Fenster, Zwischenablage mit `clipboard`."""

    def __init__(self, clipboard: str) -> None:
        self.clipboard = clipboard
        self.calls: list[tuple[str, ...]] = []

    def run(self, argv: Sequence[str], *, timeout: float) -> bytes:
        self.calls.append(tuple(argv))
        if tuple(argv[:2]) == ("xdotool", "search"):
            return b"4711\n"
        if tuple(argv[:2]) == ("xclip", "-o"):
            return self.clipboard.encode("utf-8")
        return b""

    def run_detached(self, argv: Sequence[str], *, timeout: float) -> None:
        self.calls.append(tuple(argv))


def clipboard_goal() -> ClipboardGoal:
    return ClipboardGoal.model_validate(
        {"kind": "clipboard", "window_class": "galculator", "equals": "42"}
    )


@pytest.mark.parametrize(("clipboard", "expected"), [("42\n", True), ("43\n", False)])
def test_build_goal_check_wires_clipboard_goal(task: Task, clipboard: str, expected: bool) -> None:
    runner = ClipboardRunner(clipboard)
    assert build_goal_check(clipboard_goal(), runner).check(task) is expected
    searches = [call for call in runner.calls if call[:2] == ("xdotool", "search")]
    assert searches
    assert all(call[-1] == "galculator" for call in searches)


class FakePageReader:
    """Ersetzt `CdpPageReader`: merkt die Adresse und liefert eine feste Seite."""

    urls: ClassVar[list[str]] = []

    def __init__(self, cdp_url: str) -> None:
        FakePageReader.urls.append(cdp_url)

    def read_pages(self) -> Sequence[PageText]:
        return (PageText(headings=("Bestellung",), text="menge: 2\nsumme: 5,00"),)


def dom_goal(heading: str, lines: tuple[str, ...]) -> DomGoal:
    return DomGoal.model_validate(
        {"kind": "dom", "cdp_url": "http://127.0.0.1:9222", "heading": heading, "lines": lines}
    )


@pytest.mark.parametrize(
    ("heading", "lines", "expected"),
    [
        ("Bestellung", ("menge: 2", "summe: 5,00"), True),
        ("Bestellung", ("menge: 3",), False),
        ("Warenkorb", ("menge: 2",), False),
    ],
)
def test_build_goal_check_wires_dom_goal(
    monkeypatch: pytest.MonkeyPatch,
    task: Task,
    heading: str,
    lines: tuple[str, ...],
    expected: bool,
) -> None:
    monkeypatch.setattr(FakePageReader, "urls", [])
    monkeypatch.setattr("click_agent.sandbox.goal.CdpPageReader", FakePageReader)
    check = build_goal_check(dom_goal(heading, lines), RecordingRunner())
    assert check.check(task) is expected
    assert FakePageReader.urls == ["http://127.0.0.1:9222"]


@pytest.mark.parametrize(("content", "expected"), [("Summe: 42\n", True), ("Summe: 41\n", False)])
def test_build_goal_check_wires_file_goal(
    tmp_path: Path, task: Task, content: str, expected: bool
) -> None:
    path = tmp_path / "ergebnis.txt"
    path.write_text(content, encoding="utf-8")
    goal = FileGoal.model_validate({"kind": "file", "path": str(path), "contains": ["Summe: 42"]})
    runner = RecordingRunner()
    assert build_goal_check(goal, runner).check(task) is expected
    assert runner.calls == []


class FailingRunner:
    """Jeder Befehl scheitert mit `CommandError`."""

    def run(self, argv: Sequence[str], *, timeout: float) -> bytes:
        raise CommandError("xdotool fehlt")

    def run_detached(self, argv: Sequence[str], *, timeout: float) -> None:
        raise CommandError("xclip fehlt")


def test_clipboard_goal_check_fails_closed_on_command_error(task: Task) -> None:
    assert build_goal_check(clipboard_goal(), FailingRunner()).check(task) is False


def test_clipboard_goal_check_uses_five_second_command_timeout(
    monkeypatch: pytest.MonkeyPatch, task: Task
) -> None:
    timeouts: list[float] = []

    class TimeoutRunner(ClipboardRunner):
        def run(self, argv: Sequence[str], *, timeout: float) -> bytes:
            timeouts.append(timeout)
            return super().run(argv, timeout=timeout)

        def run_detached(self, argv: Sequence[str], *, timeout: float) -> None:
            timeouts.append(timeout)

    assert build_goal_check(clipboard_goal(), TimeoutRunner("42")).check(task) is True
    assert timeouts
    assert set(timeouts) == {5.0}


def test_file_goal_check_without_contains_message_is_exact(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match=r"^contains darf nicht leer sein$"):
        FileGoalCheck(tmp_path / "x.txt", ())
