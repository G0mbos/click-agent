"""Konfiguration gegen Nebenwirkungen in GnuCash (Auftrag „verbotene Fenster“, Punkte 6 und 7).

- Vorlage `sandbox/tasks/gnucash-porto-nutzer.json`: `task.forbidden_windows` ist genau
  `["Neues Konto", "Neue Konten", "Konto bearbeiten"]`.
- Plan `sandbox/plans/barbuchung-nutzer.yaml`: zwei zusätzliche Prüfungen ohne Parameter,
  `SELECT count(*) FROM transactions` = '1' und `SELECT count(*) FROM accounts` = '102'.
- Der Generator (`trainingsdaten erzeugen`) übernimmt `forbidden_windows` aus der Vorlage; erzeugte
  Aufgaben haben alle vier Prüfungen.
- Zielprüfung gegen eine nachgebaute SQLite-Datei: 1 Buchung + 102 Konten → erfüllt;
  103 Konten oder 2 Buchungen → nicht erfüllt.
"""

from __future__ import annotations

import sqlite3
import uuid
from pathlib import Path

import pytest

from click_agent.domain.actions import ActionKind
from click_agent.domain.task import ScreenSize, Task
from click_agent.generator import erzeuge
from click_agent.planfile import load_plan, load_plan_file
from click_agent.sandbox.goal import SqliteGoalCheck
from click_agent.taskfile import SqliteGoal, TaskFile, load_task_file

ROOT = Path(__file__).resolve().parents[1]
TASKS = ROOT / "sandbox" / "tasks"
PLANS = ROOT / "sandbox" / "plans"
BASIS = TASKS / "gnucash-porto-nutzer.json"
PLAN_DATEI = PLANS / "barbuchung-nutzer.yaml"
AUFTRAEGE = PLANS / "vorlagen" / "barbuchung-auftraege.yaml"
KONTEN = PLANS / "vorlagen" / "barbuchung-konten.csv"

FORBIDDEN = ("Neues Konto", "Neue Konten", "Konto bearbeiten")
COUNT_TRANSACTIONS = ("SELECT count(*) FROM transactions", "1")
COUNT_ACCOUNTS = ("SELECT count(*) FROM accounts", "102")


def forbidden_of(taskfile: TaskFile) -> object:
    return taskfile.task.model_dump().get("forbidden_windows")


def _erzeuge(out: Path, anzahl: int = 3, seed: int = 7) -> list[str]:
    return erzeuge(
        aufgabe=BASIS,
        auftraege=AUFTRAEGE,
        konten=KONTEN,
        split="training",
        anzahl=anzahl,
        seed=seed,
        out=out,
    )


# --- Vorlage und Plan ----------------------------------------------------------------------------


def test_template_task_has_exactly_the_three_forbidden_windows() -> None:
    assert forbidden_of(load_task_file(BASIS)) == FORBIDDEN


def test_plan_contains_both_side_effect_checks_without_parameters() -> None:
    checks = load_plan_file(PLAN_DATEI).plans["barbuchung_nutzer"].checks
    pairs = [(c.query, c.equals) for c in checks]
    assert COUNT_TRANSACTIONS in pairs
    assert COUNT_ACCOUNTS in pairs
    assert len(pairs) == 4


def test_plan_keeps_its_two_original_checks_first() -> None:
    checks = load_plan_file(PLAN_DATEI).plans["barbuchung_nutzer"].checks
    assert checks[0].query == "SELECT count(*) FROM transactions WHERE num=:beleg"
    assert ":beleg" in checks[1].query


def test_plan_with_side_effect_checks_still_resolves_with_values() -> None:
    plan = load_plan(
        PLAN_DATEI,
        "barbuchung_nutzer",
        {
            "datum": "03.11.2026",
            "beleg": "K-0815",
            "text": "Briefmarken",
            "gegenkonto": "4910",
            "betrag": "8,50",
        },
    )
    assert plan is not None


def test_plan_check_without_parameters_is_allowed(tmp_path: Path) -> None:
    path = tmp_path / "plans.yaml"
    path.write_text(
        "plans:\n"
        "  p:\n"
        "    description: Test\n"
        "    placeholders: {}\n"
        "    steps:\n"
        "    - kind: wait\n"
        "      seconds: 1\n"
        "    checks:\n"
        "    - query: SELECT count(*) FROM accounts\n"
        "      equals: '102'\n",
        encoding="utf-8",
    )
    (check,) = load_plan_file(path).plans["p"].checks
    assert (check.query, check.equals) == COUNT_ACCOUNTS


# --- Generator -----------------------------------------------------------------------------------


def test_generated_tasks_take_forbidden_windows_from_template(tmp_path: Path) -> None:
    out = tmp_path / "out"
    for task_id in _erzeuge(out):
        assert forbidden_of(load_task_file(out / "tasks" / f"{task_id}.json")) == FORBIDDEN


def test_generated_tasks_have_all_four_checks(tmp_path: Path) -> None:
    out = tmp_path / "out"
    for task_id in _erzeuge(out):
        goal = load_task_file(out / "tasks" / f"{task_id}.json").goal
        assert isinstance(goal, SqliteGoal)
        assert len(goal.checks) == 4
        by_query = {c.query: c for c in goal.checks}
        for query, equals in (COUNT_TRANSACTIONS, COUNT_ACCOUNTS):
            assert by_query[query].equals == equals
            assert by_query[query].params == {}


def test_generator_copies_forbidden_windows_of_a_modified_template(tmp_path: Path) -> None:
    # Übernahme statt fester Liste: eine geänderte Vorlage wird genauso weitergegeben.
    sandbox = tmp_path / "sandbox"
    (sandbox / "tasks").mkdir(parents=True)
    (sandbox / "plans").mkdir()
    (sandbox / "plans" / PLAN_DATEI.name).write_bytes(PLAN_DATEI.read_bytes())
    data = TaskFile.model_validate_json(BASIS.read_text(encoding="utf-8")).model_dump(mode="json")
    data["task"]["forbidden_windows"] = ["Nur dieses Fenster"]
    aufgabe = sandbox / "tasks" / BASIS.name
    aufgabe.write_text(TaskFile.model_validate(data).model_dump_json(), encoding="utf-8")
    out = tmp_path / "out"
    ids = erzeuge(
        aufgabe=aufgabe,
        auftraege=AUFTRAEGE,
        konten=KONTEN,
        split="training",
        anzahl=2,
        seed=3,
        out=out,
    )
    for task_id in ids:
        taskfile = load_task_file(out / "tasks" / f"{task_id}.json")
        assert forbidden_of(taskfile) == ("Nur dieses Fenster",)


# --- Zielprüfung gegen nachgebaute SQLite-Datei --------------------------------------------------


def _task() -> Task:
    return Task(
        id="gnucash",
        goal="GnuCash",
        screen=ScreenSize(width=1280, height=800),
        allowed_kinds=frozenset({ActionKind.CLICK}),
    )


def _guid() -> str:
    return uuid.uuid4().hex


def _book(path: Path, werte: dict[str, str], *, accounts: int, bookings: int) -> None:
    """Minimales GnuCash-Schema mit `accounts` Konten (inkl. Wurzel) und `bookings` Buchungen.

    Die erste Buchung entspricht den Werten; weitere Buchungen haben eine andere Belegnummer.
    """
    day, month, year = werte["datum"].split(".")
    cents = int(werte["betrag"].replace(",", ""))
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
        for number in range(accounts - 3):
            conn.execute(
                "INSERT INTO accounts VALUES (?, ?, ?)", (_guid(), f"Konto {number}", f"9{number}")
            )
        for index in range(bookings):
            tx = _guid()
            num = werte["beleg"] if index == 0 else f"X-{index}"
            conn.execute(
                "INSERT INTO transactions VALUES (?, ?, ?, ?)",
                (tx, num, f"{year}-{month}-{day} 10:59:00", werte["text"]),
            )
            conn.execute(
                "INSERT INTO splits VALUES (?, ?, ?, ?, 100)", (_guid(), tx, kasse, -cents)
            )
            conn.execute("INSERT INTO splits VALUES (?, ?, ?, ?, 100)", (_guid(), tx, gegen, cents))
        conn.commit()
    finally:
        conn.close()


def _goal_met(tmp_path: Path, *, accounts: int, bookings: int) -> bool:
    out = tmp_path / "out"
    (task_id,) = _erzeuge(out, anzahl=1, seed=21)
    taskfile = load_task_file(out / "tasks" / f"{task_id}.json")
    assert taskfile.plan is not None
    assert isinstance(taskfile.goal, SqliteGoal)
    path = tmp_path / "buch.gnucash"
    _book(path, taskfile.plan.values, accounts=accounts, bookings=bookings)
    checks = tuple((c.query, c.equals, c.params) for c in taskfile.goal.checks)
    return SqliteGoalCheck(path, checks).check(_task())


def test_one_booking_and_102_accounts_meet_the_goal(tmp_path: Path) -> None:
    assert _goal_met(tmp_path, accounts=102, bookings=1) is True


@pytest.mark.parametrize(
    ("accounts", "bookings"),
    [
        pytest.param(103, 1, id="konto-neu-angelegt"),
        pytest.param(102, 2, id="zweite-buchung"),
        pytest.param(101, 1, id="konto-geloescht"),
    ],
)
def test_side_effects_make_the_goal_fail(tmp_path: Path, accounts: int, bookings: int) -> None:
    assert _goal_met(tmp_path, accounts=accounts, bookings=bookings) is False
