"""Echte Checks der GnuCash-Aufgaben gegen ein nachgebautes Schema (docs/SPEC-GNUCASH.md, 7, 8, 11).

Dazu die sieben Aufgaben der Messreihe (docs/SPEC-MESSREIHE.md, Abschnitt 4).
Die Tabellen `accounts`, `transactions`, `splits`, `vendors`, `customers` haben die Spaltennamen aus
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
from decimal import Decimal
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
    "CREATE TABLE customers (guid text(32) PRIMARY KEY NOT NULL, name text(2048) NOT NULL, "
    "id text(2048) NOT NULL, notes text(2048) NOT NULL, active integer NOT NULL, "
    "discount_num bigint NOT NULL, discount_denom bigint NOT NULL, credit_num bigint NOT NULL, "
    "credit_denom bigint NOT NULL, currency text(32) NOT NULL, tax_override integer NOT NULL, "
    "addr_name text(1024), addr_addr1 text(1024), addr_addr2 text(1024), "
    "addr_addr3 text(1024), addr_addr4 text(1024), addr_phone text(128), addr_fax text(128), "
    "addr_email text(256), shipaddr_name text(1024), shipaddr_addr1 text(1024), "
    "shipaddr_addr2 text(1024), shipaddr_addr3 text(1024), shipaddr_addr4 text(1024), "
    "shipaddr_phone text(128), shipaddr_fax text(128), shipaddr_email text(256), "
    "terms text(32), tax_included integer, taxtable text(32))",
)

EUR = "e" * 32

# Auszug aus SKR03 plus „1000 Kasse“ (Abschnitt 4); Code → Name.
# Ab 1576: Konten der Messreihe (SPEC-MESSREIHE 4); 4985 ist belegt, deshalb 4990 neu.
ACCOUNTS = {
    "1000": "1000 Kasse",
    "1200": "1200 Bank",
    "1776": "1776 Umsatzsteuer 19 %",
    "4900": "4900 Sonstige betriebliche Aufwendungen",
    "4910": "4910 Porto",
    "8400": "8400 Erlöse USt. 19 %",
    "8300": "8300 Erlöse USt. 7 %",
    "1576": "1576 Abziehbare Vorsteuer 19 %",
    "1800": "1800 Privatentnahmen allgemein",
    "4210": "4210 Miete",
    "4530": "4530 Laufende Kfz-Betriebskosten",
    "4930": "4930 Bürobedarf",
    "4970": "4970 Nebenkosten des Geldverkehrs",
    "4985": "4985 Werkzeuge und Kleingeräte",
}

# Gruppen ohne Kontonummer (code leer wie im Mandanten; Elternkonten, SPEC-MESSREIHE 4).
GROUP_TOP = "Aufwendungen 2/4"
GROUP_VARIOUS = "verschiedene Kosten"
GROUP_ROOMS = "Raumkosten"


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

    def customer(
        self,
        customer_id: str,
        name: str,
        *,
        active: int = 1,
        addr: Sequence[str | None] = (None, None, None, None),
        shipaddr: Sequence[str | None] = (None, None, None, None),
        notes: str = "",
    ) -> None:
        self._execute(
            "INSERT INTO customers VALUES (?, ?, ?, ?, ?, 0, 1, 0, 1, ?, 0, "
            "?, ?, ?, ?, ?, NULL, NULL, NULL, "
            "NULL, ?, ?, ?, ?, NULL, NULL, NULL, NULL, NULL, NULL)",
            (guid(), name, customer_id, notes, active, EUR, name, *addr, *shipaddr),
        )

    def account(self, code: str | None, name: str, account_type: str, parent: str) -> None:
        """Neues Konto unter dem Elternkonto mit dem Namen `parent`."""
        conn = sqlite3.connect(self.path)
        try:
            row = conn.execute("SELECT guid FROM accounts WHERE name = ?", (parent,)).fetchone()
            assert row is not None, parent
            conn.execute(
                "INSERT INTO accounts VALUES (?, ?, ?, ?, 100, 0, ?, ?, '', 0, 0)",
                (guid(), name, account_type, EUR, row[0], code),
            )
            conn.commit()
        finally:
            conn.close()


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
        top = guid()
        conn.execute(
            "INSERT INTO accounts VALUES (?, ?, 'EXPENSE', ?, 100, 0, ?, '', '', 0, 1)",
            (top, GROUP_TOP, EUR, root),
        )
        for group in (GROUP_VARIOUS, GROUP_ROOMS):
            conn.execute(
                "INSERT INTO accounts VALUES (?, ?, 'EXPENSE', ?, 100, 0, ?, '', '', 0, 1)",
                (guid(), group, EUR, top),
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


# --- Sieben Aufgaben der Messreihe (SPEC-MESSREIHE, Abschnitt 4) ---------------------------------

COUNT_QUERY = "SELECT count(*) FROM transactions WHERE num='{num}'"
ROWS_QUERY = (
    "SELECT t.description, substr(t.post_date,1,10), a.code, s.value_num*100/s.value_denom "
    "FROM transactions t JOIN splits s ON s.tx_guid=t.guid "
    "JOIN accounts a ON a.guid=s.account_guid "
    "WHERE t.num='{num}' ORDER BY a.code"
)


@dataclass(frozen=True)
class Booking:
    """Richtige Lösung einer Buchungsaufgabe und die Werte, die im Aufgabentext stehen müssen."""

    num: str
    description: str
    date: str  # JJJJ-MM-TT
    splits: tuple[tuple[str, int], ...]
    amount_text: str  # Betrag, wie er im Aufgabentext steht
    expense: str  # Aufwands- bzw. Privatkonto (Sollseite)
    payment: str  # 1000 Kasse oder 1200 Bank (Habenseite)

    @property
    def expected(self) -> str:
        return ";".join(
            f"{self.description}|{self.date}|{code}|{cents}" for code, cents in sorted(self.splits)
        )

    @property
    def german_date(self) -> str:
        year, month, day = self.date.split("-")
        return f"{day}.{month}.{year}"


BOOKINGS: dict[str, Booking] = {
    "gnucash-tanken": Booking(
        "K-0816", "Tankquittung", "2026-11-04", (("1000", -6500), ("4530", 6500)),
        "65,00", "4530", "1000",
    ),
    "gnucash-miete": Booking(
        "B-2026-12", "Miete Dezember", "2026-12-01", (("1200", -120000), ("4210", 120000)),
        "1.200,00", "4210", "1200",
    ),
    "gnucash-privat": Booking(
        "K-0817", "Privatentnahme", "2026-11-05", (("1000", -30000), ("1800", 30000)),
        "300,00", "1800", "1000",
    ),
    "gnucash-buero-vst": Booking(
        "K-0818", "Bürobedarf", "2026-11-06",
        (("1000", -11900), ("1576", 1900), ("4930", 10000)),
        "119,00", "4930", "1000",
    ),
    "gnucash-bankgebuehr": Booking(
        "B-0001", "Kontoführung November", "2026-11-30", (("1200", -1250), ("4970", 1250)),
        "12,50", "4970", "1200",
    ),
}  # fmt: skip

KUNDE = "gnucash-kunde"
KONTO = "gnucash-konto"
NEW_TASKS = [KUNDE, KONTO, *BOOKINGS]

CUSTOMER = "Bäckerei Schmidt KG"
CUSTOMER_ADDRESS: tuple[str | None, ...] = ("Marktplatz 3", "90403 Nürnberg", None, None)
CUSTOMER_ADDRESS_QUERY = (
    "SELECT count(*) FROM customers WHERE coalesce(addr_addr1,'')||' '||"
    "coalesce(addr_addr2,'')||' '||coalesce(addr_addr3,'')||' '||"
    "coalesce(addr_addr4,'') LIKE '%Marktplatz 3%90403 Nürnberg%'"
)
KONTO_QUERY = (
    "SELECT a.code, a.name, a.account_type, p.name FROM accounts a "
    "JOIN accounts p ON p.guid=a.parent_guid WHERE a.code='4990'"
)

EXPECTED_CHECKS: dict[str, tuple[tuple[str, str], ...]] = {
    KUNDE: (
        ("SELECT count(*) FROM customers", "1"),
        ("SELECT id, name, active FROM customers", f"10001|{CUSTOMER}|1"),
        (CUSTOMER_ADDRESS_QUERY, "1"),
    ),
    KONTO: ((KONTO_QUERY, f"4990|4990 Software-Abos|EXPENSE|{GROUP_VARIOUS}"),),
    **{
        task_id: (
            (COUNT_QUERY.format(num=b.num), "1"),
            (ROWS_QUERY.format(num=b.num), b.expected),
        )
        for task_id, b in BOOKINGS.items()
    },
}


def book_entry(book: Book, booking: Booking, **overrides: object) -> None:
    values: dict[str, object] = {
        "num": booking.num,
        "description": booking.description,
        "post_date": f"{booking.date} 10:59:00",
        "splits": list(booking.splits),
    }
    values.update(overrides)
    book.book(
        str(values["num"]),
        str(values["description"]),
        str(values["post_date"]),
        values["splits"],  # type: ignore[arg-type]  # Testdaten: Liste von (Code, Betrag)
    )


def solve(book: Book, task_id: str) -> None:
    """Richtige Lösung einer der sieben neuen Aufgaben in das Buch schreiben."""
    if task_id == KUNDE:
        book.customer("10001", CUSTOMER, addr=CUSTOMER_ADDRESS)
    elif task_id == KONTO:
        book.account("4990", "4990 Software-Abos", "EXPENSE", GROUP_VARIOUS)
    else:
        book_entry(book, BOOKINGS[task_id])


# Aufgabendateien: gemeinsame Werte, exakte Checks, Werte im Aufgabentext


@pytest.mark.parametrize("task_id", NEW_TASKS)
def test_new_task_file_has_common_values(task_id: str) -> None:
    loaded = load_task_file(TASKS / f"{task_id}.json")
    assert loaded.title is not None
    assert loaded.title.startswith("GnuCash: ")
    assert loaded.task.id == task_id
    assert loaded.toolset == "computer"
    assert loaded.task.allowed_kinds == frozenset(
        {ActionKind.CLICK, ActionKind.TYPE_TEXT, ActionKind.KEY, ActionKind.WAIT}
    )
    assert len(loaded.task.confirm_rules) == 0
    assert loaded.launch == ("/app/sandbox/gnucash/start.sh", task_id)
    assert loaded.startup_seconds == 10.0
    assert loaded.budget.max_steps == 30
    assert loaded.budget.max_cost_usd == Decimal("0.30")
    assert loaded.budget.max_seconds == 300.0
    assert isinstance(loaded.goal, SqliteGoal)
    assert loaded.goal.path == f"/out/gnucash/{task_id}.gnucash"


@pytest.mark.parametrize("task_id", NEW_TASKS)
def test_new_task_has_exact_checks_from_spec(task_id: str) -> None:
    assert checks_of(task_id) == EXPECTED_CHECKS[task_id]


@pytest.mark.parametrize("task_id", list(BOOKINGS))
def test_booking_goal_text_names_all_values(task_id: str) -> None:
    booking = BOOKINGS[task_id]
    goal = load_task_file(TASKS / f"{task_id}.json").task.goal
    for value in (
        booking.amount_text,
        booking.german_date,
        booking.num,
        booking.description,
        *(code for code, _ in booking.splits),
    ):
        assert value in goal, value


def test_kunde_goal_text_names_all_values() -> None:
    goal = load_task_file(TASKS / f"{KUNDE}.json").task.goal
    for value in ("10001", CUSTOMER, "Marktplatz 3", "90403 Nürnberg"):
        assert value in goal, value


def test_konto_goal_text_names_all_values() -> None:
    goal = load_task_file(TASKS / f"{KONTO}.json").task.goal
    for value in ("4990", "4990 Software-Abos", GROUP_VARIOUS, GROUP_TOP):
        assert value in goal, value


def test_buero_vst_goal_text_names_net_and_tax() -> None:
    goal = load_task_file(TASKS / "gnucash-buero-vst.json").task.goal
    assert "100,00" in goal
    assert "19,00" in goal


# Buchungsaufgaben gegen das nachgebaute Schema


@pytest.mark.parametrize("task_id", list(BOOKINGS))
def test_booking_correct_solution_passes(book: Book, task: Task, task_id: str) -> None:
    solve(book, task_id)
    assert passes(book, task_id, task) is True


@pytest.mark.parametrize("task_id", list(BOOKINGS))
def test_booking_split_order_and_time_do_not_matter(book: Book, task: Task, task_id: str) -> None:
    booking = BOOKINGS[task_id]
    book_entry(
        book,
        booking,
        splits=list(reversed(booking.splits)),
        post_date=f"{booking.date} 00:00:00",
    )
    assert passes(book, task_id, task) is True


@pytest.mark.parametrize("task_id", list(BOOKINGS))
def test_booking_check_leaves_file_unchanged(book: Book, task: Task, task_id: str) -> None:
    solve(book, task_id)
    before = unchanged(book)
    passes(book, task_id, task)
    assert unchanged(book) == before


def _mistakes(booking: Booking) -> dict[str, dict[str, object]]:
    other_payment = "1200" if booking.payment == "1000" else "1000"
    swap = {booking.payment: other_payment}
    year, month, day = booking.date.split("-")
    return {
        "falsches-aufwandskonto": {
            "splits": [("4900" if c == booking.expense else c, v) for c, v in booking.splits]
        },
        "kasse-und-bank-vertauscht": {"splits": [(swap.get(c, c), v) for c, v in booking.splits]},
        "vorzeichen-vertauscht": {"splits": [(c, -v) for c, v in booking.splits]},
        "betrag-mal-zehn": {"splits": [(c, v * 10) for c, v in booking.splits]},
        "gegenbuchung-fehlt": {
            "splits": [(c, v) for c, v in booking.splits if c != booking.payment]
        },
        "falsches-datum": {"post_date": f"{year}-{month}-{int(day) % 28 + 1:02d} 10:59:00"},
        "falscher-text": {"description": booking.description + " X"},
        "falsche-belegnummer": {"num": booking.num + "9"},
    }


@pytest.mark.parametrize(
    ("task_id", "mistake"),
    [(task_id, mistake) for task_id, booking in BOOKINGS.items() for mistake in _mistakes(booking)],
)
def test_booking_typical_mistake_fails(book: Book, task: Task, task_id: str, mistake: str) -> None:
    booking = BOOKINGS[task_id]
    book_entry(book, booking, **_mistakes(booking)[mistake])
    assert passes(book, task_id, task) is False


@pytest.mark.parametrize("task_id", list(BOOKINGS))
def test_booking_twice_fails(book: Book, task: Task, task_id: str) -> None:
    solve(book, task_id)
    solve(book, task_id)
    assert passes(book, task_id, task) is False


@pytest.mark.parametrize(
    "splits",
    [
        pytest.param([("1000", -11900), ("4930", 11900)], id="ohne-vorsteuer-brutto"),
        pytest.param([("1000", -10000), ("4930", 10000)], id="ohne-vorsteuer-netto"),
        pytest.param([("1000", -11900), ("1776", 1900), ("4930", 10000)], id="ust-statt-vst"),
        pytest.param([("1000", -11900), ("1576", 10000), ("4930", 1900)], id="betraege-vertauscht"),
        pytest.param([("1000", -10000), ("1576", 1900), ("4930", 10000)], id="kasse-netto"),
    ],
)
def test_buero_vst_split_mistake_fails(
    book: Book, task: Task, splits: list[tuple[str, int]]
) -> None:
    book_entry(book, BOOKINGS["gnucash-buero-vst"], splits=splits)
    assert passes(book, "gnucash-buero-vst", task) is False


# Kunde anlegen


def test_kunde_correct_customer_passes(book: Book, task: Task) -> None:
    solve(book, KUNDE)
    assert passes(book, KUNDE, task) is True


@pytest.mark.parametrize(
    "addr",
    [
        pytest.param(("Marktplatz 3", "90403 Nürnberg", "", ""), id="leere-statt-null"),
        pytest.param((None, "Marktplatz 3", "90403 Nürnberg", None), id="eine-zeile-tiefer"),
        pytest.param(("Marktplatz 3", None, "90403 Nürnberg", None), id="leerzeile-dazwischen"),
    ],
)
def test_kunde_address_lines_may_shift(
    book: Book, task: Task, addr: tuple[str | None, ...]
) -> None:
    book.customer("10001", CUSTOMER, addr=addr)
    assert passes(book, KUNDE, task) is True


def test_kunde_check_leaves_file_unchanged(book: Book, task: Task) -> None:
    solve(book, KUNDE)
    before = unchanged(book)
    passes(book, KUNDE, task)
    assert unchanged(book) == before


@pytest.mark.parametrize(
    ("customer_id", "name", "active", "addr"),
    [
        pytest.param("10001", "Baeckerei Schmidt KG", 1, CUSTOMER_ADDRESS, id="name-ohne-umlaut"),
        pytest.param("10001", "Bäckerei Schmidt", 1, CUSTOMER_ADDRESS, id="name-ohne-kg"),
        pytest.param("10002", CUSTOMER, 1, CUSTOMER_ADDRESS, id="falsche-nummer"),
        pytest.param("000001", CUSTOMER, 1, CUSTOMER_ADDRESS, id="automatische-nummer"),
        pytest.param("10001", CUSTOMER, 0, CUSTOMER_ADDRESS, id="inaktiv"),
        pytest.param("10001", CUSTOMER, 1, (None, None, None, None), id="adresse-fehlt"),
        pytest.param("10001", CUSTOMER, 1, ("Marktplatz 3", None, None, None), id="ort-fehlt"),
        pytest.param(
            "10001", CUSTOMER, 1, ("90403 Nürnberg", "Marktplatz 3", None, None),
            id="zeilen-vertauscht",
        ),
        pytest.param(
            "10001", CUSTOMER, 1, ("Marktplatz 3", "90402 Nürnberg", None, None),
            id="falsche-plz",
        ),
    ],
)  # fmt: skip
def test_kunde_typical_mistake_fails(
    book: Book,
    task: Task,
    customer_id: str,
    name: str,
    active: int,
    addr: tuple[str | None, ...],
) -> None:
    book.customer(customer_id, name, active=active, addr=addr)
    assert passes(book, KUNDE, task) is False


def test_kunde_address_only_as_shipping_address_fails(book: Book, task: Task) -> None:
    book.customer("10001", CUSTOMER, shipaddr=CUSTOMER_ADDRESS)
    assert passes(book, KUNDE, task) is False


def test_kunde_address_only_in_notes_fails(book: Book, task: Task) -> None:
    book.customer("10001", CUSTOMER, notes="Marktplatz 3, 90403 Nürnberg")
    assert passes(book, KUNDE, task) is False


def test_kunde_created_as_vendor_fails(book: Book, task: Task) -> None:
    book.vendor("10001", CUSTOMER, addr=CUSTOMER_ADDRESS)
    assert passes(book, KUNDE, task) is False


def test_kunde_twice_fails(book: Book, task: Task) -> None:
    solve(book, KUNDE)
    solve(book, KUNDE)
    assert passes(book, KUNDE, task) is False


# Konto anlegen


def test_konto_correct_account_passes(book: Book, task: Task) -> None:
    solve(book, KONTO)
    assert passes(book, KONTO, task) is True


def test_konto_check_leaves_file_unchanged(book: Book, task: Task) -> None:
    solve(book, KONTO)
    before = unchanged(book)
    passes(book, KONTO, task)
    assert unchanged(book) == before


@pytest.mark.parametrize(
    ("code", "name", "account_type", "parent"),
    [
        pytest.param("4990", "4990 Software-Abos", "EXPENSE", GROUP_ROOMS, id="falsche-gruppe"),
        pytest.param("4990", "4990 Software-Abos", "EXPENSE", GROUP_TOP, id="eine-ebene-hoeher"),
        pytest.param(
            "4990", "4990 Software-Abos", "EXPENSE", "Root Account", id="auf-oberster-ebene"
        ),
        pytest.param("4990", "4990 Software-Abos", "EXPENSE", "4900 Sonstige betriebliche "
                     "Aufwendungen", id="unter-einem-konto"),
        pytest.param("4990", "4990 Software-Abos", "ASSET", GROUP_VARIOUS, id="typ-aktiva"),
        pytest.param("4990", "Software-Abos", "EXPENSE", GROUP_VARIOUS, id="name-ohne-nummer"),
        pytest.param("4990", "4990 Software Abos", "EXPENSE", GROUP_VARIOUS, id="name-tippfehler"),
        pytest.param("4991", "4990 Software-Abos", "EXPENSE", GROUP_VARIOUS, id="falsche-nummer"),
        pytest.param(None, "4990 Software-Abos", "EXPENSE", GROUP_VARIOUS, id="ohne-nummer"),
    ],
)  # fmt: skip
def test_konto_typical_mistake_fails(
    book: Book, task: Task, code: str | None, name: str, account_type: str, parent: str
) -> None:
    book.account(code, name, account_type, parent)
    assert passes(book, KONTO, task) is False


def test_konto_twice_fails(book: Book, task: Task) -> None:
    solve(book, KONTO)
    book.account("4990", "4990 Software-Abos", "EXPENSE", GROUP_ROOMS)
    assert passes(book, KONTO, task) is False


def test_konto_existing_4985_is_not_the_answer(book: Book, task: Task) -> None:
    # 4985 ist im Mandanten belegt (Abschnitt 4); umbenennen zählt nicht als neues Konto 4990.
    assert passes(book, KONTO, task) is False


# Alle Lösungen zusammen


@pytest.mark.parametrize("task_id", NEW_TASKS)
def test_untouched_mandant_passes_no_new_task(book: Book, task: Task, task_id: str) -> None:
    assert passes(book, task_id, task) is False


def test_all_new_solutions_together_pass_all_tasks(book: Book, task: Task) -> None:
    book_porto(book)
    book_erloes(book)
    book.vendor("70001", NAME, addr=ADDRESS)
    for task_id in NEW_TASKS:
        solve(book, task_id)
    for task_id in [PORTO, ERLOES, LIEFERANT, *NEW_TASKS]:
        assert passes(book, task_id, task) is True, task_id


@pytest.mark.parametrize("task_id", NEW_TASKS)
def test_each_new_solution_alone_passes_only_its_own_task(
    book: Book, task: Task, task_id: str
) -> None:
    solve(book, task_id)
    for other in NEW_TASKS:
        assert passes(book, other, task) is (other == task_id), other
