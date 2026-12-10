"""Aufgabendatei und CLI (Spezifikation: docs/SPEC-SANDBOX.md, Abschnitt 8).

- `TaskFile`/`load_task_file`: gültige Dateien, Fehler als `ValueError`.
- `format_summary`: reine Funktion, deutscher Text.
- `main`: nur die Fehlerpfade (Exit 2). Netzwerk, Programmstart und Warten sind verboten und
  würden den Test sofort scheitern lassen. Kein echter Key, keine echte `.env`.
"""

from __future__ import annotations

import json
import re
import socket
import subprocess
import time
from decimal import Decimal
from pathlib import Path

import pytest

from click_agent import cli
from click_agent.cli import (
    ClipboardGoal,
    DomGoal,
    FileGoal,
    TaskFile,
    format_summary,
    load_task_file,
    main,
)
from click_agent.core.budget import BudgetLimits
from click_agent.core.protocols import StepOutcome, StepRecord, Usage
from click_agent.core.runner import EndCause, RunResult
from click_agent.core.state_machine import RunState
from click_agent.domain.actions import ActionKind, Click, Point, TypeText
from click_agent.domain.task import ConfirmKey, ConfirmRegion

REPO = Path(__file__).resolve().parent.parent
TASKS = REPO / "sandbox" / "tasks"
ENV_NAME = "ANTHROPIC_API_KEY"
VALID_KEY = "sk-test-GUELTIG-1234567890"  # gitleaks:allow (Test-Dummy, kein echter Key)


def task_data(**overrides: object) -> dict[str, object]:
    data: dict[str, object] = {
        "task": {
            "id": "editor",
            "goal": "Schreibe Hallo Welt und speichere.",
            "screen": {"width": 1280, "height": 800},
            "allowed_kinds": ["click", "type_text", "key"],
        },
        "goal": {"path": "/out/notiz.txt", "contains": ["Hallo Welt"]},
        "launch": ["mousepad"],
    }
    data.update(overrides)
    return data


def write_task(tmp_path: Path, data: dict[str, object] | str) -> Path:
    path = tmp_path / "aufgabe.json"
    text = data if isinstance(data, str) else json.dumps(data)
    path.write_text(text, encoding="utf-8")
    return path


# --- TaskFile / load_task_file ---------------------------------------------------------------


def test_load_valid_task_file_with_defaults(tmp_path: Path) -> None:
    loaded = load_task_file(write_task(tmp_path, task_data()))
    assert isinstance(loaded, TaskFile)
    assert loaded.task.id == "editor"
    assert loaded.task.allowed_kinds == frozenset(
        {ActionKind.CLICK, ActionKind.TYPE_TEXT, ActionKind.KEY}
    )
    assert isinstance(loaded.goal, FileGoal)  # ohne `kind` ein Datei-Ziel (SPEC-RECHNER 2)
    assert loaded.goal.path == "/out/notiz.txt"
    assert loaded.goal.contains == ("Hallo Welt",)
    assert loaded.launch == ("mousepad",)
    assert loaded.startup_seconds == 5.0
    assert loaded.budget == BudgetLimits()


def test_load_task_file_reads_budget_and_startup(tmp_path: Path) -> None:
    data = task_data(
        startup_seconds=60,
        budget={"max_steps": 25, "max_cost_usd": "0.30", "max_seconds": 240},
    )
    loaded = load_task_file(write_task(tmp_path, data))
    assert loaded.startup_seconds == 60.0
    assert loaded.budget.max_steps == 25
    assert loaded.budget.max_cost_usd == Decimal("0.30")
    assert loaded.budget.max_seconds == 240.0


@pytest.mark.parametrize(
    "data",
    [
        pytest.param(task_data(extra="x"), id="fremdes-feld-oben"),
        pytest.param(
            task_data(goal={"path": "/out/a.txt", "contains": ["a"], "x": 1}),
            id="fremdes-feld-goal",
        ),
        pytest.param(task_data(launch=[]), id="launch-leer"),
        pytest.param(task_data(goal={"path": "/out/a.txt", "contains": []}), id="contains-leer"),
        pytest.param(task_data(startup_seconds=0), id="startup-null"),
        pytest.param(task_data(startup_seconds=60.001), id="startup-ueber-60"),
        pytest.param({k: v for k, v in task_data().items() if k != "launch"}, id="launch-fehlt"),
        pytest.param("{ kein json", id="kein-json"),
    ],
)
def test_invalid_task_file_raises_value_error(
    tmp_path: Path, data: dict[str, object] | str
) -> None:
    with pytest.raises(ValueError):  # noqa: PT011  (Spezifikation: ValueError mit Meldung)
        load_task_file(write_task(tmp_path, data))


def test_missing_task_file_raises_value_error(tmp_path: Path) -> None:
    with pytest.raises(ValueError):  # noqa: PT011
        load_task_file(tmp_path / "fehlt.json")


def test_example_web_task_uses_dom_goal_on_thanks_page() -> None:
    # Spezifikation WEB-DOM 2 und 5: Der DOM-Check ersetzt die Datei /out/bestellung.txt.
    loaded = load_task_file(TASKS / "web.json")
    assert loaded.task.id == "web"
    assert loaded.title == "Bestellformular (Chromium)"
    assert isinstance(loaded.goal, DomGoal)
    assert loaded.goal.kind == "dom"
    assert loaded.goal.cdp_url == "http://127.0.0.1:9222"
    assert loaded.goal.heading == "Danke für Ihre Bestellung"
    assert loaded.goal.lines == (
        "name: Max Muster",
        "email: max@example.com",
        "produkt: Kaffee",
        "menge: 2",
        "agb: ja",
    )


def test_example_web_task_launches_chromium_with_local_debug_port() -> None:
    # Spezifikation WEB-DOM 5 und 7: Chromium statt Firefox, CDP nur an 127.0.0.1:9222.
    launch = load_task_file(TASKS / "web.json").launch
    assert launch[0] == "chromium"
    assert "--kiosk" in launch
    assert "--remote-debugging-address=127.0.0.1" in launch
    assert "--remote-debugging-port=9222" in launch
    assert [a for a in launch if a.startswith("--remote-debugging-address")] == [
        "--remote-debugging-address=127.0.0.1"
    ]
    assert [a for a in launch if a.startswith("--remote-debugging-port")] == [
        "--remote-debugging-port=9222"
    ]
    assert launch[-1] == "http://127.0.0.1:8000/"
    assert not any("firefox" in a for a in launch)


def test_example_web_task_keeps_confirmation_for_order_button_and_enter() -> None:
    # Spezifikation WEB-DOM 5: Region neu vermessen (Wert offen), die Enter-Regel bleibt.
    rules = load_task_file(TASKS / "web.json").task.confirm_rules
    assert any(isinstance(rule, ConfirmRegion) for rule in rules)
    assert any(isinstance(rule, ConfirmKey) and rule.keys == ("enter",) for rule in rules)


RECHNER_TASK_GOAL = (
    # Wortlaut aus SPEC-RECHNER 5, mit echtem Mal- und Minuszeichen.
    "Berechne im Taschenrechner 127 × 48 − 1234, indem du die Tasten des Rechners benutzt, "  # noqa: RUF001
    "und lass das Ergebnis in der Anzeige stehen. Bleib in der normalen Ansicht (Basic) und "
    "wechsle nicht in den Paper-Modus."
)


def test_example_rechner_task_matches_spec() -> None:
    # Spezifikation RECHNER 5: ersetzt editor.json (Mousepad); ohne skipif, die Datei ist Pflicht.
    loaded = load_task_file(TASKS / "rechner.json")
    assert loaded.title == "Taschenrechner (galculator)"
    assert loaded.task.id == "rechner"
    assert loaded.task.goal == RECHNER_TASK_GOAL
    assert (loaded.task.screen.width, loaded.task.screen.height) == (1280, 800)
    assert loaded.task.allowed_kinds == frozenset(
        {ActionKind.CLICK, ActionKind.TYPE_TEXT, ActionKind.KEY, ActionKind.WAIT}
    )
    assert len(loaded.task.confirm_rules) == 0
    assert isinstance(loaded.goal, ClipboardGoal)
    assert loaded.goal.kind == "clipboard"
    assert loaded.goal.window_class == "galculator"
    assert loaded.goal.equals == "4862"
    assert loaded.launch == ("galculator",)
    assert loaded.startup_seconds == 3.0
    assert loaded.budget.max_steps == 20
    assert loaded.budget.max_cost_usd == Decimal("0.30")
    assert loaded.budget.max_seconds == 180.0


GNUCASH_COUNT = "SELECT count(*) FROM transactions WHERE num='{num}'"
GNUCASH_ROWS = (
    "SELECT t.description, substr(t.post_date,1,10), a.code, s.value_num*100/s.value_denom "
    "FROM transactions t JOIN splits s ON s.tx_guid=t.guid "
    "JOIN accounts a ON a.guid=s.account_guid "
    "WHERE t.num='{num}' ORDER BY a.code"
)

# Wortlaut und Checks aus SPEC-GNUCASH 7 (task-id → title, Ziel, Checks als (query, equals)).
GNUCASH_TASKS: dict[str, tuple[str, str, list[tuple[str, str]]]] = {
    "gnucash-porto": (
        "GnuCash: Porto bar buchen",
        "Buche in GnuCash eine Barzahlung für Porto: 8,50 €, Belegdatum 03.11.2026, "
        "Belegnummer K-0815, Buchungstext „Briefmarken“, Aufwandskonto 4910 Porto, "
        "bezahlt aus 1000 Kasse. Schließe die Buchung mit Enter ab.",
        [
            (GNUCASH_COUNT.format(num="K-0815"), "1"),
            (
                GNUCASH_ROWS.format(num="K-0815"),
                "Briefmarken|2026-11-03|1000|-850;Briefmarken|2026-11-03|4910|850",
            ),
        ],
    ),
    "gnucash-erloes": (
        "GnuCash: Erlös mit Umsatzsteuer buchen",
        "Buche in GnuCash einen Zahlungseingang auf dem Bankkonto 1200: 1.190,00 € brutto für "
        "„Beratung November“, Belegdatum 05.11.2026, Belegnummer AR-2026-011. Teile den Betrag "
        "auf: 1.000,00 € auf 8400 Erlöse USt. 19 % und 190,00 € auf 1776 Umsatzsteuer 19 %. "
        "Schließe die Buchung mit Enter ab.",
        [
            (GNUCASH_COUNT.format(num="AR-2026-011"), "1"),
            (
                GNUCASH_ROWS.format(num="AR-2026-011"),
                "Beratung November|2026-11-05|1200|119000;"
                "Beratung November|2026-11-05|1776|-19000;"
                "Beratung November|2026-11-05|8400|-100000",
            ),
        ],
    ),
    "gnucash-lieferant": (
        "GnuCash: Lieferant anlegen",
        "Lege in GnuCash einen neuen Lieferanten an: Lieferantennummer 70001, Firmenname "
        "„Bürobedarf Müller GmbH“, Adresse „Hauptstraße 5“ und in der Zeile darunter "
        "„90402 Nürnberg“. Bestätige mit OK.",
        [
            ("SELECT count(*) FROM vendors", "1"),
            ("SELECT id, name, active FROM vendors", "70001|Bürobedarf Müller GmbH|1"),
            (
                "SELECT count(*) FROM vendors WHERE coalesce(addr_addr1,'')||' '||"
                "coalesce(addr_addr2,'')||' '||coalesce(addr_addr3,'')||' '||"
                "coalesce(addr_addr4,'') LIKE '%Hauptstraße 5%90402 Nürnberg%'",
                "1",
            ),
        ],
    ),
}


@pytest.mark.parametrize("task_id", list(GNUCASH_TASKS))
def test_example_gnucash_task_matches_spec(task_id: str) -> None:
    # Spezifikation GNUCASH 7; ohne skipif, die Dateien sind Pflicht.
    title, goal_text, checks = GNUCASH_TASKS[task_id]
    loaded = load_task_file(TASKS / f"{task_id}.json")
    assert loaded.title == title
    assert loaded.task.id == task_id
    assert loaded.task.goal == goal_text
    assert loaded.toolset == "computer"
    assert (loaded.task.screen.width, loaded.task.screen.height) == (1280, 800)
    assert loaded.task.allowed_kinds == frozenset(
        {ActionKind.CLICK, ActionKind.TYPE_TEXT, ActionKind.KEY, ActionKind.WAIT}
    )
    assert len(loaded.task.confirm_rules) == 0
    # Typ über den Namen, damit dieses Modul ohne `SqliteGoal` importierbar bleibt.
    assert type(loaded.goal).__name__ == "SqliteGoal"
    goal = loaded.goal.model_dump(mode="json")
    assert goal == {
        "kind": "sqlite",
        "path": f"/out/gnucash/{task_id}.gnucash",
        "checks": [{"query": query, "equals": equals} for query, equals in checks],
    }
    assert loaded.launch == ("/app/sandbox/gnucash/start.sh", task_id)
    assert loaded.startup_seconds == 10.0
    assert loaded.budget.max_steps == 30
    assert loaded.budget.max_cost_usd == Decimal("0.30")
    assert loaded.budget.max_seconds == 300.0


def test_editor_task_file_is_gone() -> None:
    # Spezifikation RECHNER 5: Mousepad fällt weg, editor.json wird gelöscht.
    assert not (TASKS / "editor.json").exists()


# --- format_summary --------------------------------------------------------------------------

LONG_TEXT = "x" * 60 + "GEHEIMREST-nicht-zeigen"


def summary_result() -> RunResult:
    return RunResult(
        state=RunState.ERFOLG,
        cause=EndCause.GOAL_MET,
        reason="Ziel-Grund-4711",
        steps=13,
        usage=Usage(input_tokens=12345, output_tokens=678, cost_usd=Decimal("0.01234")),
        question=None,
        history=(
            StepRecord(
                step=1,
                action=Click(point=Point(x=5, y=6)),
                outcome=StepOutcome.EXECUTED,
                detail="detail-eins",
            ),
            StepRecord(
                step=2,
                action=TypeText(text=LONG_TEXT),
                outcome=StepOutcome.EXECUTED,
                detail="detail-zwei",
            ),
            StepRecord(
                step=3, action=None, outcome=StepOutcome.DECISION_ERROR, detail="detail-drei"
            ),
        ),
    )


def test_summary_contains_end_state_cause_and_reason() -> None:
    text = format_summary(summary_result())
    assert "erfolg" in text.lower()
    assert "goal_met" in text
    assert "Ziel-Grund-4711" in text


def test_summary_contains_steps_and_tokens() -> None:
    text = format_summary(summary_result())
    assert "13" in text
    assert "12345" in text
    assert "678" in text


def test_summary_shows_cost_in_dollar_with_four_decimals() -> None:
    text = format_summary(summary_result())
    assert "$" in text
    assert re.search(r"0[.,]0123(?!\d)", text)


def test_summary_has_one_line_per_step_with_kind_outcome_and_detail() -> None:
    lines = format_summary(summary_result()).splitlines()
    for kind, outcome, detail in [
        ("click", "executed", "detail-eins"),
        ("type_text", "executed", "detail-zwei"),
        (None, "decision_error", "detail-drei"),
    ]:
        matching = [line for line in lines if detail in line]
        assert len(matching) == 1, detail
        assert outcome in matching[0]
        if kind is not None:
            assert kind in matching[0]


def test_summary_truncates_typed_text_to_60_characters() -> None:
    text = format_summary(summary_result())
    assert "GEHEIMREST" not in text
    assert "x" * 61 not in text
    assert "x" * 50 in text


def test_summary_shows_short_typed_text_completely() -> None:
    result = summary_result().model_copy(
        update={
            "history": (
                StepRecord(
                    step=1,
                    action=TypeText(text="Hallo Welt"),
                    outcome=StepOutcome.EXECUTED,
                    detail="",
                ),
            )
        }
    )
    assert "Hallo Welt" in format_summary(result)


def test_summary_for_aborted_run_names_state() -> None:
    result = summary_result().model_copy(
        update={"state": RunState.ABGEBROCHEN, "cause": EndCause.BUDGET_STEPS}
    )
    text = format_summary(result)
    assert "abgebrochen" in text.lower()
    assert "budget_steps" in text


# --- main: Fehlerpfade -----------------------------------------------------------------------


@pytest.fixture
def forbidden(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[str]:
    """Verbietet Programmstart, Netzwerk und Warten; Arbeitsverzeichnis mit Köder-`.env`."""
    calls: list[str] = []

    def no_popen(*_args: object, **_kwargs: object) -> None:
        calls.append("Popen")
        raise AssertionError("Programmstart im Fehlerfall")

    def no_connect(*_args: object, **_kwargs: object) -> None:
        calls.append("connect")
        raise AssertionError("Netzwerk im Fehlerfall")

    def no_sleep(_seconds: float) -> None:
        calls.append("sleep")
        raise AssertionError("Warten im Fehlerfall")

    monkeypatch.setattr(subprocess, "Popen", no_popen)
    monkeypatch.setattr(cli, "Popen", no_popen, raising=False)
    monkeypatch.setattr(socket.socket, "connect", no_connect)
    monkeypatch.setattr(time, "sleep", no_sleep)
    monkeypatch.chdir(tmp_path)
    # Köder: Eine `.env` im Arbeitsverzeichnis darf `main` nicht lesen (`_env_file=None`).
    (tmp_path / ".env").write_text(f"{ENV_NAME}=sk-test-KOEDER-0000000000\n", encoding="utf-8")
    return calls


def run_main(tmp_path: Path, task_path: Path) -> int:
    return main(["run", str(task_path), "--out", str(tmp_path / "out")])


@pytest.mark.parametrize(
    "content",
    [
        pytest.param(None, id="datei-fehlt"),
        pytest.param("{ kein json", id="kein-json"),
        pytest.param(json.dumps(task_data(launch=[])), id="launch-leer"),
    ],
)
def test_invalid_task_file_exits_2_without_side_effects(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    forbidden: list[str],
    content: str | None,
) -> None:
    monkeypatch.setenv(ENV_NAME, VALID_KEY)
    path = tmp_path / "aufgabe.json"
    if content is not None:
        path.write_text(content, encoding="utf-8")
    assert run_main(tmp_path, path) == 2
    assert forbidden == []
    captured = capsys.readouterr()
    assert (captured.out + captured.err).strip(), "eine verständliche Meldung erscheint"
    assert VALID_KEY not in captured.out + captured.err


def test_missing_key_exits_2_and_ignores_dotenv_in_cwd(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    forbidden: list[str],
) -> None:
    monkeypatch.delenv(ENV_NAME, raising=False)
    assert run_main(tmp_path, write_task(tmp_path, task_data())) == 2
    assert forbidden == []
    captured = capsys.readouterr()
    assert (captured.out + captured.err).strip()
    assert "KOEDER" not in captured.out + captured.err


@pytest.mark.parametrize(
    "key",
    [
        pytest.param("", id="leer"),
        pytest.param("sk-test-GEHEIM 1234567890", id="leerzeichen-innen"),
        pytest.param("sk-test-GEHEIM-1234567890\n", id="zeilenumbruch-hinten"),
    ],
)
def test_invalid_key_exits_2_without_leaking_it(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    forbidden: list[str],
    key: str,
) -> None:
    monkeypatch.setenv(ENV_NAME, key)
    assert run_main(tmp_path, write_task(tmp_path, task_data())) == 2
    assert forbidden == []
    captured = capsys.readouterr()
    output = captured.out + captured.err
    assert output.strip()
    assert "GEHEIM" not in output
    assert "1234567890" not in output
