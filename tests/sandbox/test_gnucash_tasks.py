"""Echte Checks der GnuCash-Aufgaben gegen ein nachgebautes Schema (docs/SPEC-GNUCASH.md, 7, 8, 11).

Die Tabellen `accounts`, `transactions`, `splits`, `vendors` haben die Spaltennamen aus
Abschnitt 8 (GnuCash 4.13). `post_date` ist Text „JJJJ-MM-TT hh:mm:ss“, Beträge stehen als
`value_num`/`value_denom` mit Nenner 100. Die Checks kommen unverändert aus den versionierten
Aufgabendateien; geprüft wird über `SqliteGoalCheck` mit einer echten Datei in `tmp_path`.
Zusätzlich gibt es eine Zeile in `gnclock`, wie bei geöffnetem GnuCash.
"""

from __future__ import annotations

import sqlite3
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import pytest

from click_agent.cli import SqliteGoal, load_task_file
from click_agent.domain.actions import ActionKind
from click_agent.domain.task import ScreenSize, Task
from click_agent.sandbox.goal import SqliteGoalCheck

TASKS = Path(__file__).resolve().parents[2] / "sandbox" / "tasks"

SCHEMA = (
    "CREATE TABLE gnclock (Hostname varchar(255), PID int)",
    "CREATE TABLE accounts (guid text(32) PRIMARY KEY NOT NULL, name text(2048) NOT NULL, "
    "account_type text(2048) NOT NULL, commodity_guid text(32), commodity_scu integer NOT NULL, "
    "non_std_scu integer NOT NULL, parent_guid text(32), code text(2048), "
    "description text(2048), hidden integer, placeholder integer)",
    "CREATE TABLE transactions (guid text(32) PRIMARY KEY NOT NULL, "
    "currency_guid text(32) NOT NULL, num text(2048) NOT NULL, post_date text(19), "
    "enter_date text(19), description text(2048))",
    "CREATE TABLE splits (guid text(32) PRIMARY KEY NOT NULL, tx_guid text(32) NOT NULL, "
    "account_guid text(32) NOT NULL, memo text(2048) NOT NULL, action text(2048) NOT NULL, "
    "reconcile_state text(1) NOT NULL, reconcile_date text(19), value_num bigint NOT NULL, "
    "value_denom bigint NOT NULL, quantity_num bigint NOT NULL, quantity_denom bigint NOT NULL, "
    "lot_guid text(32))",
    "CREATE TABLE vendors (guid text(32) PRIMARY KEY NOT NULL, name text(2048) NOT NULL, "
    "id text(2048) NOT NULL, notes text(2048) NOT NULL, currency text(32) NOT NULL, "
    "active integer NOT NULL, tax_override integer NOT NULL, addr_name text(1024), "
    "addr_addr1 text(1024), addr_addr2 text(1024), addr_addr3 text(1024), "
    "addr_addr4 text(1024), addr_phone text(128), addr_fax text(128), addr_email text(256), "
    "terms text(32), tax_inc text(2048), tax_table text(32))",
)

EUR = "e" * 32

# Auszug aus SKR03 plus „1000 Kasse“ (Abschnitt 4); Code → Name.
ACCOUNTS = {
    "1000": "1000 Kasse",
    "1200": "1200 Bank",
    "1776": "1776 Umsatzsteuer 19 %",
    "4900": "4900 Sonstige betriebliche Aufwendungen",
    "4910": "4910 Porto",
    "8400": "8400 Erlöse USt. 19 %",
    "8300": "8300 Erlöse USt. 7 %",
}


def guid() -> str:
    return uuid.uuid4().hex


@dataclass
class Book:
    """Nachgebaute GnuCash-Datei mit Konten; Buchungen und Lieferanten per Methode."""

    path: Path

    def _execute(self, sql: str, params: Sequence[object] = ()) -> None:
        conn = sqlite3.connect(self.path)
        try:
            conn.execute(sql, params)
            conn.commit()
        finally:
            conn.close()

    def _account_guid(self, code: str) -> str:
        conn = sqlite3.connect(self.path)
        try:
            row = conn.execute("SELECT guid FROM accounts WHERE code = ?", (code,)).fetchone()
        finally:
            conn.close()
        assert row is not None, code
        value = row[0]
        assert isinstance(value, str)
        return value

    def book(
        self,
        num: str,
        description: str,
        post_date: str,
        splits: Sequence[tuple[str, int]],
        *,
        denom: int = 100,
    ) -> None:
        tx = guid()
        self._execute(
            "INSERT INTO transactions VALUES (?, ?, ?, ?, ?, ?)",
            (tx, EUR, num, post_date, "2026-12-10 09:00:00", description),
        )
        for code, value in splits:
            self._execute(
                "INSERT INTO splits VALUES (?, ?, ?, '', '', 'n', NULL, ?, ?, ?, ?, NULL)",
                (guid(), tx, self._account_guid(code), value, denom, value, denom),
            )

    def vendor(
        self,
        vendor_id: str,
        name: str,
        *,
        active: int = 1,
        addr: Sequence[str | None] = (None, None, None, None),
    ) -> None:
        self._execute(
            "INSERT INTO vendors VALUES "
            "(?, ?, ?, '', ?, ?, 0, ?, ?, ?, ?, ?, NULL, NULL, NULL, NULL, 'USEGLOBAL', NULL)",
            (guid(), name, vendor_id, EUR, active, name, *addr),
        )


@pytest.fixture
def book(tmp_path: Path) -> Book:
    path = tmp_path / "mandant.gnucash"
    conn = sqlite3.connect(path)
    try:
        for statement in SCHEMA:
            conn.execute(statement)
        conn.execute("INSERT INTO gnclock VALUES ('sandbox', 4711)")
        root = guid()
        conn.execute(
            "INSERT INTO accounts VALUES "
            "(?, 'Root Account', 'ROOT', NULL, 0, 0, NULL, '', '', 0, 0)",
            (root,),
        )
        for code, name in ACCOUNTS.items():
            account_type = "CASH" if code == "1000" else "BANK" if code == "1200" else "EXPENSE"
            conn.execute(
                "INSERT INTO accounts VALUES (?, ?, ?, ?, 100, 0, ?, ?, '', 0, 0)",
                (guid(), name, account_type, EUR, root, code),
            )
        conn.commit()
    finally:
        conn.close()
    return Book(path)


@pytest.fixture
def task() -> Task:
    return Task(
        id="gnucash",
        goal="GnuCash",
        screen=ScreenSize(width=1280, height=800),
        allowed_kinds=frozenset({ActionKind.CLICK}),
    )


def checks_of(task_id: str) -> tuple[tuple[str, str], ...]:
    goal = load_task_file(TASKS / f"{task_id}.json").goal
    assert isinstance(goal, SqliteGoal)
    return tuple((c.query, c.equals) for c in goal.checks)


def passes(book: Book, task_id: str, task: Task) -> bool:
    return SqliteGoalCheck(book.path, checks_of(task_id)).check(task)


def unchanged(book: Book) -> bytes:
    return book.path.read_bytes()


# --- Aufgabe 1: Porto bar buchen ------------------------------------------------------------------

PORTO = "gnucash-porto"
PORTO_DATE = "2026-11-03 10:59:00"


def book_porto(book: Book, **overrides: object) -> None:
    values: dict[str, object] = {
        "num": "K-0815",
        "description": "Briefmarken",
        "post_date": PORTO_DATE,
        "splits": [("1000", -850), ("4910", 850)],
    }
    values.update(overrides)
    book.book(
        str(values["num"]),
        str(values["description"]),
        str(values["post_date"]),
        values["splits"],  # type: ignore[arg-type]  # Testdaten: Liste von (Code, Betrag)
    )


def test_porto_correct_booking_passes(book: Book, task: Task) -> None:
    book_porto(book)
    assert passes(book, PORTO, task) is True


def test_porto_split_order_in_file_does_not_matter(book: Book, task: Task) -> None:
    book_porto(book, splits=[("4910", 850), ("1000", -850)])
    assert passes(book, PORTO, task) is True


def test_porto_time_of_day_does_not_matter(book: Book, task: Task) -> None:
    book_porto(book, post_date="2026-11-03 00:00:00")
    assert passes(book, PORTO, task) is True


def test_porto_other_unrelated_booking_does_not_matter(book: Book, task: Task) -> None:
    book_porto(book)
    book.book("K-0816", "Kaffee", "2026-11-04 10:59:00", [("1000", -500), ("4900", 500)])
    assert passes(book, PORTO, task) is True


def test_porto_check_leaves_file_unchanged(book: Book, task: Task) -> None:
    book_porto(book)
    before = unchanged(book)
    passes(book, PORTO, task)
    assert unchanged(book) == before


def test_porto_empty_book_fails(book: Book, task: Task) -> None:
    assert passes(book, PORTO, task) is False


@pytest.mark.parametrize(
    "overrides",
    [
        pytest.param({"splits": [("1000", -850), ("4900", 850)]}, id="falsches-aufwandskonto"),
        pytest.param({"splits": [("1200", -850), ("4910", 850)]}, id="bank-statt-kasse"),
        pytest.param({"splits": [("1000", 850), ("4910", -850)]}, id="vorzeichen-vertauscht"),
        pytest.param({"splits": [("1000", -8500), ("4910", 8500)]}, id="betrag-85-euro"),
        pytest.param({"splits": [("1000", -800), ("4910", 800)]}, id="betrag-8-euro"),
        pytest.param(
            {"splits": [("1000", -850), ("4910", 850), ("4900", 0)]}, id="zusaetzlicher-split"
        ),
        pytest.param({"splits": [("4910", 850)]}, id="gegenbuchung-fehlt"),
        pytest.param({"post_date": "2026-11-04 10:59:00"}, id="falsches-datum"),
        pytest.param({"post_date": "2026-03-11 10:59:00"}, id="tag-und-monat-vertauscht"),
        pytest.param({"post_date": "2026-12-10 10:59:00"}, id="heutiges-datum"),
        pytest.param({"description": "Porto"}, id="falscher-buchungstext"),
        pytest.param({"description": "briefmarken"}, id="buchungstext-klein"),
        pytest.param({"num": "K-815"}, id="falsche-belegnummer"),
        pytest.param({"num": ""}, id="belegnummer-fehlt"),
    ],
)
def test_porto_typical_mistake_fails(book: Book, task: Task, overrides: dict[str, object]) -> None:
    book_porto(book, **overrides)
    assert passes(book, PORTO, task) is False


def test_porto_double_booking_fails(book: Book, task: Task) -> None:
    book_porto(book)
    book_porto(book)
    assert passes(book, PORTO, task) is False


# --- Aufgabe 2: Erlös mit Umsatzsteuer ------------------------------------------------------------

ERLOES = "gnucash-erloes"
ERLOES_SPLITS = [("1200", 119000), ("1776", -19000), ("8400", -100000)]


def book_erloes(book: Book, **overrides: object) -> None:
    values: dict[str, object] = {
        "num": "AR-2026-011",
        "description": "Beratung November",
        "post_date": "2026-11-05 10:59:00",
        "splits": ERLOES_SPLITS,
    }
    values.update(overrides)
    book.book(
        str(values["num"]),
        str(values["description"]),
        str(values["post_date"]),
        values["splits"],  # type: ignore[arg-type]  # Testdaten: Liste von (Code, Betrag)
    )


def test_erloes_correct_booking_passes(book: Book, task: Task) -> None:
    book_erloes(book)
    assert passes(book, ERLOES, task) is True


def test_erloes_split_order_in_file_does_not_matter(book: Book, task: Task) -> None:
    book_erloes(book, splits=list(reversed(ERLOES_SPLITS)))
    assert passes(book, ERLOES, task) is True


def test_erloes_empty_book_fails(book: Book, task: Task) -> None:
    assert passes(book, ERLOES, task) is False


def test_erloes_porto_booking_alone_fails(book: Book, task: Task) -> None:
    book_porto(book)
    assert passes(book, ERLOES, task) is False


@pytest.mark.parametrize(
    "overrides",
    [
        pytest.param(
            {"splits": [("1200", 100000), ("8400", -100000)]}, id="netto-statt-brutto-ohne-steuer"
        ),
        pytest.param(
            {"splits": [("1200", 119000), ("8400", -119000)]}, id="brutto-ganz-auf-erloese"
        ),
        pytest.param(
            {"splits": [("1200", -119000), ("1776", 19000), ("8400", 100000)]},
            id="vorzeichen-vertauscht",
        ),
        pytest.param(
            {"splits": [("1200", 119000), ("1776", -19000), ("8300", -100000)]},
            id="falsches-erloeskonto",
        ),
        pytest.param(
            {"splits": [("1000", 119000), ("1776", -19000), ("8400", -100000)]},
            id="kasse-statt-bank",
        ),
        pytest.param(
            {"splits": [("1200", 119000), ("1776", -100000), ("8400", -19000)]},
            id="steuer-und-erloes-vertauscht",
        ),
        pytest.param({"post_date": "2026-11-06 10:59:00"}, id="falsches-datum"),
        pytest.param({"description": "Beratung"}, id="falscher-buchungstext"),
        pytest.param({"num": "AR-2026-11"}, id="falsche-belegnummer"),
    ],
)
def test_erloes_typical_mistake_fails(book: Book, task: Task, overrides: dict[str, object]) -> None:
    book_erloes(book, **overrides)
    assert passes(book, ERLOES, task) is False


def test_erloes_double_booking_fails(book: Book, task: Task) -> None:
    book_erloes(book)
    book_erloes(book)
    assert passes(book, ERLOES, task) is False


# --- Aufgabe 3: Lieferant anlegen -----------------------------------------------------------------

LIEFERANT = "gnucash-lieferant"
NAME = "Bürobedarf Müller GmbH"
ADDRESS: tuple[str | None, ...] = ("Hauptstraße 5", "90402 Nürnberg", None, None)


def test_lieferant_correct_vendor_passes(book: Book, task: Task) -> None:
    book.vendor("70001", NAME, addr=ADDRESS)
    assert passes(book, LIEFERANT, task) is True


@pytest.mark.parametrize(
    "addr",
    [
        pytest.param(("Hauptstraße 5", "90402 Nürnberg", "", ""), id="leere-statt-null"),
        pytest.param((None, "Hauptstraße 5", "90402 Nürnberg", None), id="eine-zeile-tiefer"),
        pytest.param(("Hauptstraße 5", None, "90402 Nürnberg", None), id="leerzeile-dazwischen"),
    ],
)
def test_lieferant_address_lines_may_shift(
    book: Book, task: Task, addr: tuple[str | None, ...]
) -> None:
    book.vendor("70001", NAME, addr=addr)
    assert passes(book, LIEFERANT, task) is True


def test_lieferant_check_leaves_file_unchanged(book: Book, task: Task) -> None:
    book.vendor("70001", NAME, addr=ADDRESS)
    before = unchanged(book)
    passes(book, LIEFERANT, task)
    assert unchanged(book) == before


def test_lieferant_empty_book_fails(book: Book, task: Task) -> None:
    assert passes(book, LIEFERANT, task) is False


@pytest.mark.parametrize(
    ("vendor_id", "name", "active", "addr"),
    [
        pytest.param("70001", "Bürobedarf Mueller GmbH", 1, ADDRESS, id="name-ohne-umlaut"),
        pytest.param("70001", "Bürobedarf Müller", 1, ADDRESS, id="name-ohne-gmbh"),
        pytest.param("70001", NAME + " ", 1, ADDRESS, id="name-mit-leerzeichen"),
        pytest.param("70002", NAME, 1, ADDRESS, id="falsche-nummer"),
        pytest.param("000001", NAME, 1, ADDRESS, id="automatische-nummer"),
        pytest.param("70001", NAME, 0, ADDRESS, id="inaktiv"),
        pytest.param("70001", NAME, 1, (None, None, None, None), id="adresse-fehlt"),
        pytest.param("70001", NAME, 1, ("Hauptstraße 5", None, None, None), id="ort-fehlt"),
        pytest.param("70001", NAME, 1, (None, "90402 Nürnberg", None, None), id="strasse-fehlt"),
        pytest.param(
            "70001",
            NAME,
            1,
            ("90402 Nürnberg", "Hauptstraße 5", None, None),
            id="zeilen-vertauscht",
        ),
        pytest.param(
            "70001", NAME, 1, ("Hauptstraße 5", "90403 Nürnberg", None, None), id="falsche-plz"
        ),
    ],
)
def test_lieferant_typical_mistake_fails(
    book: Book,
    task: Task,
    vendor_id: str,
    name: str,
    active: int,
    addr: tuple[str | None, ...],
) -> None:
    book.vendor(vendor_id, name, active=active, addr=addr)
    assert passes(book, LIEFERANT, task) is False


def test_lieferant_two_vendors_fail(book: Book, task: Task) -> None:
    book.vendor("70001", NAME, addr=ADDRESS)
    book.vendor("70002", "Papier Schmidt KG", addr=("Ringstraße 1", "90403 Nürnberg", None, None))
    assert passes(book, LIEFERANT, task) is False


def test_lieferant_same_vendor_twice_fails(book: Book, task: Task) -> None:
    book.vendor("70001", NAME, addr=ADDRESS)
    book.vendor("70001", NAME, addr=ADDRESS)
    assert passes(book, LIEFERANT, task) is False


# --- Ausgangszustand und alle Aufgaben zusammen ---------------------------------------------------


@pytest.mark.parametrize("task_id", [PORTO, ERLOES, LIEFERANT])
def test_untouched_mandant_passes_no_task(book: Book, task: Task, task_id: str) -> None:
    # Ausgangszustand (Abschnitt 4): keine Buchungen, keine Lieferanten → kein ERFOLG.
    assert passes(book, task_id, task) is False


def test_all_three_solutions_together_pass_all_tasks(book: Book, task: Task) -> None:
    book_porto(book)
    book_erloes(book)
    book.vendor("70001", NAME, addr=ADDRESS)
    assert passes(book, PORTO, task) is True
    assert passes(book, ERLOES, task) is True
    assert passes(book, LIEFERANT, task) is True
