"""Zielprüfung des Plans `barbuchung_nutzer` prüft die Buchungsrichtung.

Festgelegt (Auftrag „Buchungsrichtung in der Zielprüfung“, vom Nutzer freigegeben 2026-12-20):
- Barzahlung aus der Kasse: Split der Kasse (Kontocode 1000) = -Betrag, Split des Gegenkontos
  = +Betrag. Nur diese Richtung besteht die Prüfung.
- Vertauschte Richtung (Kasse +, Gegenkonto -) besteht nicht; ebenso zwei gleiche Vorzeichen.
- Die Zählprüfungen (genau 1 Transaktion, 102 Konten) bleiben; alles andere wie bisher.
- Platzhalterwerte bleiben unverändert (`betrag` im Format „8,50“); wie die Abfrage das
  Vorzeichen ausdrückt, legt die Umsetzung fest. Deshalb prüfen diese Tests nur Verhalten:
  eine nachgebaute GnuCash-SQLite-Datei mit richtiger bzw. vertauschter Buchung.

Ausgewertet wird über alle drei Wege, auf denen die Plan-Prüfungen im Projekt laufen:
- `plancreate.run_checks` (Probelauf beim Plan-Erstellen),
- `assign.plan_goal` + `SqliteGoalCheck` (Zuordnen: Werte als gebundene Parameter),
- `generator.erzeuge` → Aufgabendatei → `SqliteGoalCheck` (Trainingsdaten/Messung).
Ohne Netz, ohne Modell, ohne Container.
"""

from __future__ import annotations

import sqlite3
import tempfile
import uuid
from collections.abc import Mapping
from pathlib import Path
from typing import Literal

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from click_agent.assign import CatalogEntry, plan_goal
from click_agent.domain.actions import ActionKind
from click_agent.domain.task import ScreenSize, Task
from click_agent.generator import erzeuge
from click_agent.plancreate import run_checks
from click_agent.planfile import Plan, load_plan_file
from click_agent.sandbox.goal import SqliteGoalCheck
from click_agent.taskfile import SqliteGoal, load_task_file

ROOT = Path(__file__).resolve().parents[1]
TASKS = ROOT / "sandbox" / "tasks"
PLANS = ROOT / "sandbox" / "plans"
BASIS = TASKS / "gnucash-porto-nutzer.json"
PLAN_DATEI = PLANS / "barbuchung-nutzer.yaml"
AUFTRAEGE = PLANS / "vorlagen" / "barbuchung-auftraege.yaml"
KONTEN = PLANS / "vorlagen" / "barbuchung-konten.csv"

Richtung = Literal["richtig", "vertauscht", "beide_positiv", "beide_negativ"]

WERTE = {
    "datum": "03.11.2026",
    "beleg": "K-0815",
    "text": "Briefmarken",
    "gegenkonto": "4910",
    "betrag": "8,50",
}

BETRAEGE = [
    pytest.param("8,50", id="cent-8,50"),
    pytest.param("123,45", id="cent-123,45"),
    pytest.param("0,99", id="cent-0,99"),
    pytest.param("0,50", id="untergrenze-generator"),
    pytest.param("12,00", id="ganz-12,00"),
    pytest.param("500,00", id="ganz-obergrenze-generator"),
    pytest.param("1234,56", id="vierstellig"),
]


def _task() -> Task:
    return Task(
        id="gnucash",
        goal="GnuCash",
        screen=ScreenSize(width=1280, height=800),
        allowed_kinds=frozenset({ActionKind.CLICK}),
    )


def _plan() -> Plan:
    return load_plan_file(PLAN_DATEI).plans["barbuchung_nutzer"]


def _cents(betrag: str) -> int:
    euro, cent = betrag.split(",")
    return int(euro) * 100 + int(cent)


def _guid() -> str:
    return uuid.uuid4().hex


def _book(path: Path, werte: Mapping[str, str], richtung: Richtung) -> None:
    """GnuCash-ähnliches Buch: 102 Konten (inkl. Wurzel), genau eine Barbuchung mit zwei Splits."""
    day, month, year = werte["datum"].split(".")
    cents = _cents(werte["betrag"])
    kasse_wert, gegen_wert = {
        "richtig": (-cents, cents),
        "vertauscht": (cents, -cents),
        "beide_positiv": (cents, cents),
        "beide_negativ": (-cents, -cents),
    }[richtung]
    conn = sqlite3.connect(path)
    try:
        conn.execute("CREATE TABLE accounts (guid text PRIMARY KEY, name text, code text)")
        conn.execute(
            "CREATE TABLE transactions (guid text PRIMARY KEY, num text, post_date text, "
            "description text)"
        )
        conn.execute(
            "CREATE TABLE splits (guid text PRIMARY KEY, tx_guid text, account_guid text, "
            "value_num bigint, value_denom bigint)"
        )
        kasse, gegen = _guid(), _guid()
        conn.execute("INSERT INTO accounts VALUES (?, 'Root Account', '')", (_guid(),))
        conn.execute("INSERT INTO accounts VALUES (?, '1000 Kasse', '1000')", (kasse,))
        conn.execute(
            "INSERT INTO accounts VALUES (?, 'Gegenkonto', ?)", (gegen, werte["gegenkonto"])
        )
        for number in range(102 - 3):
            conn.execute(
                "INSERT INTO accounts VALUES (?, ?, ?)", (_guid(), f"Konto {number}", f"9{number}")
            )
        tx = _guid()
        conn.execute(
            "INSERT INTO transactions VALUES (?, ?, ?, ?)",
            (tx, werte["beleg"], f"{year}-{month}-{day} 10:59:00", werte["text"]),
        )
        conn.execute(
            "INSERT INTO splits VALUES (?, ?, ?, ?, 100)", (_guid(), tx, kasse, kasse_wert)
        )
        conn.execute(
            "INSERT INTO splits VALUES (?, ?, ?, ?, 100)", (_guid(), tx, gegen, gegen_wert)
        )
        conn.commit()
    finally:
        conn.close()


def _run_checks_ok(path: Path, werte: Mapping[str, str]) -> bool:
    results = run_checks(path, _plan(), werte)
    return bool(results) and all(result.ok for result in results)


def _plan_goal_ok(path: Path, werte: Mapping[str, str]) -> bool:
    template = load_task_file(BASIS)
    entry = CatalogEntry(
        name="barbuchung_nutzer",
        template_name=BASIS.stem,
        plan_file=PLAN_DATEI.name,
        plan=_plan(),
    )
    goal = plan_goal(entry, template, werte)
    checks = tuple((c.query, c.equals, c.params) for c in goal.checks)
    return SqliteGoalCheck(path, checks).check(_task())


def _mit(betrag: str) -> dict[str, str]:
    return {**WERTE, "betrag": betrag}


# --- Probelauf: plancreate.run_checks -------------------------------------------------------------


@pytest.mark.parametrize("betrag", BETRAEGE)
def test_run_checks_accepts_cash_payment_out_of_kasse(tmp_path: Path, betrag: str) -> None:
    path = tmp_path / "buch.gnucash"
    _book(path, _mit(betrag), "richtig")
    assert _run_checks_ok(path, _mit(betrag)) is True


@pytest.mark.parametrize("betrag", BETRAEGE)
def test_run_checks_rejects_swapped_direction(tmp_path: Path, betrag: str) -> None:
    path = tmp_path / "buch.gnucash"
    _book(path, _mit(betrag), "vertauscht")
    assert _run_checks_ok(path, _mit(betrag)) is False


@pytest.mark.parametrize("richtung", ["beide_positiv", "beide_negativ"])
def test_run_checks_rejects_equal_signs_on_both_splits(tmp_path: Path, richtung: Richtung) -> None:
    path = tmp_path / "buch.gnucash"
    _book(path, WERTE, richtung)
    assert _run_checks_ok(path, WERTE) is False


def test_swapped_direction_fails_only_the_amount_check(tmp_path: Path) -> None:
    # Zählprüfungen und Belegprüfung bleiben bestehen; nur die Buchungsprüfung schlägt fehl.
    path = tmp_path / "buch.gnucash"
    _book(path, WERTE, "vertauscht")
    results = run_checks(path, _plan(), WERTE)
    failed = [result for result in results if not result.ok]
    assert len(failed) == 1
    assert ":beleg" in failed[0].query
    assert "count(" not in failed[0].query


def test_count_checks_are_kept(tmp_path: Path) -> None:
    pairs = [(c.query, c.equals) for c in _plan().checks]
    assert ("SELECT count(*) FROM transactions WHERE num=:beleg", "1") in pairs
    assert ("SELECT count(*) FROM transactions", "1") in pairs
    assert ("SELECT count(*) FROM accounts", "102") in pairs


@settings(max_examples=40, deadline=None)
@given(cents=st.integers(min_value=1, max_value=10_000_000))
def test_direction_decides_for_every_amount(cents: int) -> None:
    betrag = f"{cents // 100},{cents % 100:02d}"
    werte = _mit(betrag)
    with tempfile.TemporaryDirectory() as directory:
        richtig = Path(directory) / "richtig.gnucash"
        vertauscht = Path(directory) / "vertauscht.gnucash"
        _book(richtig, werte, "richtig")
        _book(vertauscht, werte, "vertauscht")
        assert _run_checks_ok(richtig, werte) is True
        assert _run_checks_ok(vertauscht, werte) is False


# --- Zuordnen: assign.plan_goal + SqliteGoalCheck -------------------------------------------------


@pytest.mark.parametrize("betrag", BETRAEGE)
def test_plan_goal_accepts_cash_payment_out_of_kasse(tmp_path: Path, betrag: str) -> None:
    path = tmp_path / "buch.gnucash"
    _book(path, _mit(betrag), "richtig")
    assert _plan_goal_ok(path, _mit(betrag)) is True


@pytest.mark.parametrize("betrag", BETRAEGE)
def test_plan_goal_rejects_swapped_direction(tmp_path: Path, betrag: str) -> None:
    path = tmp_path / "buch.gnucash"
    _book(path, _mit(betrag), "vertauscht")
    assert _plan_goal_ok(path, _mit(betrag)) is False


def test_plan_goal_keeps_values_out_of_sql_text() -> None:
    template = load_task_file(BASIS)
    entry = CatalogEntry(
        name="barbuchung_nutzer",
        template_name=BASIS.stem,
        plan_file=PLAN_DATEI.name,
        plan=_plan(),
    )
    goal = plan_goal(entry, template, WERTE)
    for check in goal.checks:
        for value in ("K-0815", "Briefmarken", "8,50", "8.50", "850", "-8"):
            assert value not in check.query


# --- Generierte Aufgaben: erzeuge → Aufgabendatei → SqliteGoalCheck -------------------------------


def _generated(out: Path, seed: int, anzahl: int = 4) -> list[tuple[dict[str, str], SqliteGoal]]:
    ids = erzeuge(
        aufgabe=BASIS,
        auftraege=AUFTRAEGE,
        konten=KONTEN,
        split="training",
        anzahl=anzahl,
        seed=seed,
        out=out,
    )
    result: list[tuple[dict[str, str], SqliteGoal]] = []
    for task_id in ids:
        taskfile = load_task_file(out / "tasks" / f"{task_id}.json")
        assert taskfile.plan is not None
        assert isinstance(taskfile.goal, SqliteGoal)
        result.append((dict(taskfile.plan.values), taskfile.goal))
    return result


def _goal_ok(path: Path, goal: SqliteGoal) -> bool:
    checks = tuple((c.query, c.equals, c.params) for c in goal.checks)
    return SqliteGoalCheck(path, checks).check(_task())


@pytest.mark.parametrize("seed", [3, 21, 77])
def test_generated_tasks_accept_correct_direction(tmp_path: Path, seed: int) -> None:
    for index, (werte, goal) in enumerate(_generated(tmp_path / "out", seed)):
        path = tmp_path / f"richtig-{index}.gnucash"
        _book(path, werte, "richtig")
        assert _goal_ok(path, goal) is True, werte


@pytest.mark.parametrize("seed", [3, 21, 77])
def test_generated_tasks_reject_swapped_direction(tmp_path: Path, seed: int) -> None:
    for index, (werte, goal) in enumerate(_generated(tmp_path / "out", seed)):
        path = tmp_path / f"vertauscht-{index}.gnucash"
        _book(path, werte, "vertauscht")
        assert _goal_ok(path, goal) is False, werte


def test_generated_values_keep_amount_format(tmp_path: Path) -> None:
    # Platzhalterwerte bleiben unverändert: Betrag ohne Vorzeichen, Komma, zwei Nachkommastellen.
    for werte, _ in _generated(tmp_path / "out", seed=5, anzahl=10):
        euro, _, cent = werte["betrag"].partition(",")
        assert euro.isdigit()
        assert not werte["betrag"].startswith("-")
        assert len(cent) == 2
        assert cent.isdigit()
