"""Contract: Zuordnen-Angaben im Plan `barbuchung` (sandbox/plans/gnucash.yaml).

docs/SPEC-ZUORDNEN.md, Abschnitte 4 und 5. Die Plandatei passt der developer an. Festgelegt:
- `datum` hat `format: datum`, `betrag` hat `format: betrag`.
- `kasse` hat `vorgabe` „1000 Kasse“, `kasse_nr` hat `vorgabe` „1000“.
- Zwei Prüfabfragen: (a) `SELECT count(*) FROM transactions WHERE num=:beleg` mit `equals` "1";
  (b) Spalten in dieser Reihenfolge: `t.description`, Datum per `strftime('%d.%m.%Y',
  post_date)`, Kontocode, Betrag mit Komma und zwei Stellen; `WHERE t.num=:beleg`,
  `ORDER BY a.code`; `equals` "{text}|{datum}|{kasse_nr}|{betrag};{text}|{datum}|{konto}|{betrag}"
  (Entscheidung des Nutzers 2026-12-13: der Buchungstext wird mitgeprüft).
- Werte stehen nie im SQL-Text, nur als `:name`.
- Mit den Werten aus `gnucash-porto-plan.json` erkennt `plan_goal` eine passende Buchung in
  einer GnuCash-ähnlichen SQLite-Datei und lehnt abweichende Buchungen ab.
- Der Katalog aus `sandbox/tasks` enthält `barbuchung` mit der Vorlage `gnucash-porto-plan`.
"""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path

import pytest
from sandbox_fakes import FakeCommandRunner

from click_agent.assign import CatalogEntry, build_catalog, plan_goal
from click_agent.domain.actions import ActionKind
from click_agent.domain.task import ScreenSize, Task
from click_agent.planfile import Plan, load_plan_file
from click_agent.sandbox.goal import build_goal_check
from click_agent.taskfile import TaskFile, load_task_file
from click_agent.ui.plan import load_templates

SANDBOX = Path(__file__).resolve().parents[2] / "sandbox"
TASKS = SANDBOX / "tasks"
PLAN_FILE = SANDBOX / "plans" / "gnucash.yaml"
PORTO_PLAN = TASKS / "gnucash-porto-plan.json"
VALUES = {
    "kasse": "1000 Kasse",
    "kasse_nr": "1000",
    "datum": "03.11.2026",
    "beleg": "K-0815",
    "text": "Briefmarken",
    "konto": "4910",
    "betrag": "8,50",
}
TASK = Task(
    id="gnucash-porto-plan",
    goal="Porto bar buchen",
    screen=ScreenSize(width=1280, height=800),
    allowed_kinds=frozenset({ActionKind.CLICK}),
)


def barbuchung() -> Plan:
    return load_plan_file(PLAN_FILE).plans["barbuchung"]


def squash(query: str) -> str:
    return " ".join(query.split())


def porto_template() -> TaskFile:
    return load_task_file(PORTO_PLAN)


def porto_entry() -> CatalogEntry:
    return CatalogEntry(
        name="barbuchung",
        template_name="gnucash-porto-plan",
        plan_file="gnucash.yaml",
        plan=barbuchung(),
    )


# --- Platzhalter ----------------------------------------------------------------------------------


def test_datum_and_betrag_have_their_formats() -> None:
    placeholders = barbuchung().placeholders
    assert placeholders["datum"].format == "datum"
    assert placeholders["betrag"].format == "betrag"


def test_other_placeholders_have_no_format() -> None:
    placeholders = barbuchung().placeholders
    for name in ("kasse", "kasse_nr", "beleg", "text", "konto"):
        assert placeholders[name].format is None, name


def test_kasse_placeholders_have_defaults() -> None:
    placeholders = barbuchung().placeholders
    assert placeholders["kasse"].vorgabe == "1000 Kasse"
    assert placeholders["kasse_nr"].vorgabe == "1000"


def test_free_placeholders_have_no_default() -> None:
    placeholders = barbuchung().placeholders
    for name in ("datum", "beleg", "text", "konto", "betrag"):
        assert placeholders[name].vorgabe is None, name


def test_every_placeholder_has_a_description() -> None:
    for name, placeholder in barbuchung().placeholders.items():
        assert placeholder.beschreibung.strip(), name


def test_template_values_satisfy_the_muster() -> None:
    for name, placeholder in barbuchung().placeholders.items():
        if placeholder.muster is not None:
            assert re.fullmatch(placeholder.muster, VALUES[name]), name


# --- Prüfabfragen ---------------------------------------------------------------------------------


def test_plan_has_two_checks() -> None:
    assert len(barbuchung().checks) == 2


def test_first_check_counts_the_booking_by_beleg() -> None:
    first = barbuchung().checks[0]
    assert squash(first.query) == "SELECT count(*) FROM transactions WHERE num=:beleg"
    assert first.equals == "1"


def test_second_check_formats_date_code_and_amount_in_sql() -> None:
    query = squash(barbuchung().checks[1].query)
    assert "strftime('%d.%m.%Y', t.post_date)" in query or (
        "strftime('%d.%m.%Y', post_date)" in query
    )
    assert "replace(printf('%.2f', abs(" in query
    assert "a.code" in query
    assert "WHERE t.num=:beleg" in query
    assert query.endswith("ORDER BY a.code")


def test_second_check_selects_description_date_code_amount_in_order() -> None:
    query = squash(barbuchung().checks[1].query)
    assert query.startswith("SELECT t.description,")
    select = query[: query.index(" FROM ")]
    positions = [
        select.index("t.description"),
        select.index("strftime("),
        select.index("a.code"),
        select.index("printf("),
    ]
    assert positions == sorted(positions)


def test_second_check_compares_text_date_code_and_amount_per_split() -> None:
    assert barbuchung().checks[1].equals == (
        "{text}|{datum}|{kasse_nr}|{betrag};{text}|{datum}|{konto}|{betrag}"
    )


@pytest.mark.parametrize("value", sorted(set(VALUES.values())))
def test_checks_never_contain_template_values_in_sql(value: str) -> None:
    for check in barbuchung().checks:
        assert value not in check.query


# --- Katalog --------------------------------------------------------------------------------------


def test_catalog_offers_barbuchung_for_porto_plan_template() -> None:
    catalog = build_catalog(load_templates(TASKS), TASKS)
    entries = [entry for entry in catalog if entry.name == "barbuchung"]
    assert len(entries) == 1
    assert entries[0].template_name == "gnucash-porto-plan"
    assert entries[0].plan == barbuchung()


def test_template_values_are_the_porto_values() -> None:
    plan = porto_template().plan
    assert plan is not None
    assert dict(plan.values) == VALUES


# --- Prüfung gegen eine GnuCash-ähnliche Datei ----------------------------------------------------

SCHEMA = (
    "CREATE TABLE accounts (guid TEXT PRIMARY KEY, name TEXT, account_type TEXT, "
    "commodity_guid TEXT, commodity_scu INTEGER, non_std_scu INTEGER, parent_guid TEXT, "
    "code TEXT, description TEXT, hidden INTEGER, placeholder INTEGER)",
    "CREATE TABLE transactions (guid TEXT PRIMARY KEY, currency_guid TEXT, num TEXT, "
    "post_date TEXT, enter_date TEXT, description TEXT)",
    "CREATE TABLE splits (guid TEXT PRIMARY KEY, tx_guid TEXT, account_guid TEXT, memo TEXT, "
    "action TEXT, reconcile_state TEXT, reconcile_date TEXT, value_num INTEGER, "
    "value_denom INTEGER, quantity_num INTEGER, quantity_denom INTEGER, lot_guid TEXT)",
)


def make_book(
    path: Path,
    *,
    num: str = "K-0815",
    post_date: str = "2026-11-03 10:59:00",
    konto: str = "4910",
    cents: int = 850,
    bookings: int = 1,
    description: str = "Briefmarken",
) -> Path:
    """Buch mit Kasse 1000, Porto 4910, Bank 1200; `bookings` gleiche Buchungen plus eine andere."""
    conn = sqlite3.connect(path)
    try:
        for statement in SCHEMA:
            conn.execute(statement)
        for guid, code in (("acc-kasse", "1000"), ("acc-bank", "1200"), ("acc-porto", "4910")):
            conn.execute(
                "INSERT INTO accounts (guid, name, code) VALUES (?, ?, ?)", (guid, code, code)
            )
        if konto not in ("1000", "1200", "4910"):
            conn.execute(
                "INSERT INTO accounts (guid, name, code) VALUES (?, ?, ?)", ("acc-x", konto, konto)
            )
        target = {"1000": "acc-kasse", "1200": "acc-bank", "4910": "acc-porto"}.get(konto, "acc-x")
        for index in range(bookings):
            tx = f"tx-{index}"
            conn.execute(
                "INSERT INTO transactions (guid, num, post_date, description) VALUES (?, ?, ?, ?)",
                (tx, num, post_date, description),
            )
            conn.execute(
                "INSERT INTO splits (guid, tx_guid, account_guid, value_num, value_denom) "
                "VALUES (?, ?, 'acc-kasse', ?, 100)",
                (f"s-{index}-a", tx, -cents),
            )
            conn.execute(
                "INSERT INTO splits (guid, tx_guid, account_guid, value_num, value_denom) "
                "VALUES (?, ?, ?, ?, 100)",
                (f"s-{index}-b", tx, target, cents),
            )
        conn.execute(
            "INSERT INTO transactions (guid, num, post_date, description) "
            "VALUES ('tx-other', 'B-0001', '2026-11-04 10:59:00', 'Miete')"
        )
        conn.execute(
            "INSERT INTO splits (guid, tx_guid, account_guid, value_num, value_denom) "
            "VALUES ('s-o-a', 'tx-other', 'acc-bank', -90000, 100)"
        )
        conn.execute(
            "INSERT INTO splits (guid, tx_guid, account_guid, value_num, value_denom) "
            "VALUES ('s-o-b', 'tx-other', 'acc-porto', 90000, 100)"
        )
        conn.commit()
    finally:
        conn.close()
    return path


def check_book(path: Path, values: dict[str, str]) -> bool:
    spec = plan_goal(porto_entry(), porto_template(), values).model_copy(update={"path": str(path)})
    return build_goal_check(spec, FakeCommandRunner()).check(TASK)


def test_plan_goal_uses_path_of_the_template() -> None:
    template = porto_template()
    assert template.goal.kind == "sqlite"
    assert plan_goal(porto_entry(), template, VALUES).path == template.goal.path


def test_matching_booking_is_recognized(tmp_path: Path) -> None:
    assert check_book(make_book(tmp_path / "buch.gnucash"), VALUES) is True


@pytest.mark.parametrize(
    "variant",
    [
        {"post_date": "2026-11-04 10:59:00"},
        {"cents": 950},
        {"cents": 85},
        {"konto": "4920"},
        {"num": "K-0816"},
        {"bookings": 2},
        {"bookings": 0},
    ],
    ids=["datum", "betrag", "betrag-stellen", "konto", "beleg", "doppelt", "fehlt"],
)
def test_deviating_booking_is_rejected(tmp_path: Path, variant: dict[str, object]) -> None:
    book = tmp_path / "buch.gnucash"
    if "post_date" in variant:
        make_book(book, post_date=str(variant["post_date"]))
    elif "cents" in variant:
        cents = variant["cents"]
        assert isinstance(cents, int)
        make_book(book, cents=cents)
    elif "konto" in variant:
        make_book(book, konto=str(variant["konto"]))
    elif "num" in variant:
        make_book(book, num=str(variant["num"]))
    else:
        bookings = variant["bookings"]
        assert isinstance(bookings, int)
        make_book(book, bookings=bookings)
    assert check_book(book, VALUES) is False


@pytest.mark.parametrize(
    ("name", "value"),
    [("datum", "04.11.2026"), ("betrag", "9,50"), ("konto", "4920"), ("beleg", "K-0816")],
)
def test_other_confirmed_values_do_not_match_the_booking(
    tmp_path: Path, name: str, value: str
) -> None:
    values = {**VALUES, name: value}
    assert check_book(make_book(tmp_path / "buch.gnucash"), values) is False


@pytest.mark.parametrize("description", ["Porto", "briefmarken", "Briefmarken ", ""])
def test_booking_with_other_text_is_rejected(tmp_path: Path, description: str) -> None:
    book = make_book(tmp_path / "buch.gnucash", description=description)
    assert check_book(book, VALUES) is False


def test_confirmed_other_text_does_not_match_the_booking(tmp_path: Path) -> None:
    values = {**VALUES, "text": "Porto"}
    assert check_book(make_book(tmp_path / "buch.gnucash"), values) is False


def test_confirmed_text_matches_booking_with_that_text(tmp_path: Path) -> None:
    book = make_book(tmp_path / "buch.gnucash", description="Porto Rundschreiben")
    assert check_book(book, {**VALUES, "text": "Porto Rundschreiben"}) is True


def test_amount_with_thousands_is_formatted_like_the_input(tmp_path: Path) -> None:
    """1234,56 € (normalisiert ohne Tausenderpunkt) passt zu 123456 Cent."""
    book = make_book(tmp_path / "buch.gnucash", cents=123456)
    assert check_book(book, {**VALUES, "betrag": "1234,56"}) is True
