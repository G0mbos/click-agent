"""Plan erstellen: Probelauf, Soll/Ist und Rückmeldung (SPEC-PLAN-ERSTELLEN, Abschnitte 4, 6).

Ohne Docker: Dateien und SQLite-Datenbanken liegen in `tmp_path`, Ereignisdateien werden im
Format von `RecordedEvent` geschrieben. Festgelegt im Auftrag zu Baustein 18:
- `run_checks`: read-only (`mode=ro`, `query_only`), nur gebundene Parameter, Soll = `equals` mit
  Werten gefüllt, Ist im Format der Zielprüfung (Spalten „|“, Zeilen „;“, NULL leer); Fehler in
  einer Abfrage → Ist None, die übrigen laufen weiter; fehlende Datei → alle Ist None.
- `probe_files`: Aufgabe und Plandatei für den Probelauf, ladbar mit `load_task_file`.
- `probe_docker_argv`: feste Reihenfolge der Argumente, Mounts read-only außer `/out`.
- `feedback_from_run`: Endzustand aus der neuesten Ereignisdatei, letzter Schritt, Schlussbild,
  Soll/Ist aus der Datenbank des Laufs.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st
from plancreate_fakes import (
    PNG,
    PROGRAM,
    feedback,
    make_db,
    make_draft,
    make_plan,
    probe_values_expected,
    run_events,
    write_events,
)

from click_agent.domain.actions import ActionKind
from click_agent.plancreate import (
    PROGRAMS,
    CheckResult,
    ProbeFeedback,
    ProgramBase,
    feedback_from_run,
    probe_docker_argv,
    probe_files,
    run_checks,
)
from click_agent.planfile import load_plan, load_plan_file
from click_agent.taskfile import SqliteCheck, SqliteGoal, TaskPlan, load_task_file, plan_for

COUNT_QUERY = "SELECT count(*) FROM transactions WHERE description=:zweck"
ROW_QUERY = "SELECT description, amount FROM transactions WHERE description=:zweck"
PROBE_ID = "probe-bankgebuehr-1"


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# --- PROGRAMS -------------------------------------------------------------------------------------


def test_programs_contain_exactly_gnucash() -> None:
    assert {
        "gnucash": ProgramBase(
            launch_script="/app/sandbox/gnucash/start.sh",
            db_dir="/out/gnucash",
            startup_seconds=10,
            screen_width=1280,
            screen_height=800,
        )
    } == PROGRAMS


# --- ProbeFeedback.success ------------------------------------------------------------------------


def test_success_needs_all_checks_ok() -> None:
    assert feedback(True).success is True
    assert feedback(False).success is False


def test_success_is_false_without_checks() -> None:
    empty = ProbeFeedback(
        end_state="erfolg", end_event="goal_met", last_step=None, checks=(), screenshot=None
    )
    assert empty.success is False


def test_success_is_false_if_one_of_several_checks_fails() -> None:
    good = CheckResult(query="SELECT 1", expected="1", actual="1", ok=True)
    bad = CheckResult(query="SELECT 2", expected="2", actual=None, ok=False)
    mixed = ProbeFeedback(
        end_state="erfolg",
        end_event="goal_met",
        last_step=None,
        checks=(good, bad),
        screenshot=None,
    )
    assert mixed.success is False


def test_success_ignores_end_state() -> None:
    """Annahme: entscheidend sind die Prüfabfragen (Soll/Ist), nicht die Auskunft des Laufs."""
    fb = feedback(True, end_state="fehlgeschlagen", end_event="claim_failure")
    assert fb.success is True


# --- run_checks -----------------------------------------------------------------------------------


def test_matching_database_gives_ok_checks(tmp_path: Path) -> None:
    db = tmp_path / "probe.gnucash"
    make_db(db, [("1", "Testgebuehr", "7,50")])
    results = run_checks(db, make_plan(), probe_values_expected())
    assert results == (
        CheckResult(query=COUNT_QUERY, expected="1", actual="1", ok=True),
        CheckResult(
            query=ROW_QUERY, expected="Testgebuehr|7,50", actual="Testgebuehr|7,50", ok=True
        ),
    )


def test_mismatch_reports_expected_and_actual(tmp_path: Path) -> None:
    db = tmp_path / "probe.gnucash"
    make_db(db, [("1", "Testgebuehr", "75,00"), ("2", "Testgebuehr", "7,50")])
    count, rows = run_checks(db, make_plan(), probe_values_expected())
    assert count == CheckResult(query=COUNT_QUERY, expected="1", actual="2", ok=False)
    assert rows.expected == "Testgebuehr|7,50"
    assert rows.actual is not None
    assert sorted(rows.actual.split(";")) == ["Testgebuehr|7,50", "Testgebuehr|75,00"]
    assert rows.ok is False


def test_rows_are_joined_with_semicolon_and_null_is_empty(tmp_path: Path) -> None:
    db = tmp_path / "probe.gnucash"
    make_db(db, [("1", None, 5), ("2", "B", None)])
    plan = make_plan(
        checks=[
            {
                "query": "SELECT num, description, amount FROM transactions ORDER BY num",
                "equals": "1||5;2|B|",
            }
        ]
    )
    (result,) = run_checks(db, plan, probe_values_expected())
    assert result.actual == "1||5;2|B|"
    assert result.ok is True


def test_empty_result_is_empty_text(tmp_path: Path) -> None:
    db = tmp_path / "probe.gnucash"
    make_db(db, [])
    (_, rows) = run_checks(db, make_plan(), probe_values_expected())
    assert rows.actual == ""
    assert rows.ok is False


def test_values_are_bound_not_spliced(tmp_path: Path) -> None:
    """Sicherheit: ein Wert mit SQL wirkt nur als Parameter."""
    db = tmp_path / "probe.gnucash"
    make_db(db, [("1", "Testgebuehr", "7,50")])
    values = {**probe_values_expected(), "zweck": "x' OR '1'='1"}
    count, _ = run_checks(db, make_plan(), values)
    assert count.actual == "0"
    assert count.expected == "1"


def test_failing_query_does_not_stop_the_others(tmp_path: Path) -> None:
    db = tmp_path / "probe.gnucash"
    make_db(db, [("1", "Testgebuehr", "7,50")])
    plan = make_plan(
        checks=[
            {"query": "SELECT count(*) FROM fehlt", "equals": "1"},
            {"query": COUNT_QUERY, "equals": "1"},
        ]
    )
    broken, count = run_checks(db, plan, probe_values_expected())
    assert broken == CheckResult(
        query="SELECT count(*) FROM fehlt", expected="1", actual=None, ok=False
    )
    assert count.ok is True


def test_missing_database_gives_no_actual_values(tmp_path: Path) -> None:
    db = tmp_path / "gnucash" / "fehlt.gnucash"
    results = run_checks(db, make_plan(), probe_values_expected())
    assert [r.actual for r in results] == [None, None]
    assert [r.ok for r in results] == [False, False]
    assert [r.expected for r in results] == ["1", "Testgebuehr|7,50"]
    assert not db.exists()
    assert not db.parent.exists()


@pytest.mark.parametrize(
    "query",
    [
        "DELETE FROM transactions",
        "UPDATE transactions SET description='weg'",
        "INSERT INTO transactions VALUES ('9', 'neu', 1)",
        "DROP TABLE transactions",
        "CREATE TABLE neu (x)",
        "PRAGMA query_only=OFF",
    ],
)
def test_database_is_never_changed(tmp_path: Path, query: str) -> None:
    """Sicherheit: auch eine schreibende Abfrage (Plan-Modell erlaubt sie) ändert nichts."""
    db = tmp_path / "probe.gnucash"
    make_db(db, [("1", "Testgebuehr", "7,50")])
    before = digest(db)
    plan = make_plan(
        checks=[{"query": query, "equals": "1"}, {"query": COUNT_QUERY, "equals": "1"}]
    )
    results = run_checks(db, plan, probe_values_expected())
    assert digest(db) == before
    assert results[0].ok is False
    assert results[1].actual == "1"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["probe.gnucash"]


def test_two_statements_are_not_executed(tmp_path: Path) -> None:
    db = tmp_path / "probe.gnucash"
    make_db(db, [("1", "Testgebuehr", "7,50")])
    before = digest(db)
    plan = make_plan(checks=[{"query": "SELECT 1; DELETE FROM transactions", "equals": "1"}])
    (result,) = run_checks(db, plan, probe_values_expected())
    assert result.ok is False
    assert digest(db) == before


@given(st.integers(0, 5), st.text(alphabet="abc'\";|-", min_size=1, max_size=12))
def test_count_matches_inserted_rows_for_any_value(
    tmp_path_factory: pytest.TempPathFactory, n: int, zweck: str
) -> None:
    db = tmp_path_factory.mktemp("prop") / "probe.gnucash"
    make_db(db, [(str(i), zweck, "7,50") for i in range(n)])
    values = {**probe_values_expected(), "zweck": zweck}
    count, _ = run_checks(db, make_plan(), values)
    assert count.actual == str(n)
    assert count.ok is (n == 1)


# --- probe_files ----------------------------------------------------------------------------------


def test_probe_task_file_fields() -> None:
    draft = make_draft()
    taskfile, _ = probe_files(draft, PROGRAM, PROBE_ID)
    assert taskfile.title
    assert taskfile.task.id == PROBE_ID
    assert taskfile.task.goal == draft.plan.description
    assert (taskfile.task.screen.width, taskfile.task.screen.height) == (1280, 800)
    assert taskfile.task.allowed_kinds == frozenset(
        {ActionKind.CLICK, ActionKind.TYPE_TEXT, ActionKind.KEY, ActionKind.WAIT}
    )
    assert taskfile.toolset == "computer"
    assert taskfile.launch == ("/app/sandbox/gnucash/start.sh", PROBE_ID)
    assert taskfile.startup_seconds == 10
    assert taskfile.budget.max_steps == len(draft.plan.steps) + 10


def test_probe_task_file_goal_binds_sample_values() -> None:
    taskfile, _ = probe_files(make_draft(), PROGRAM, PROBE_ID)
    assert taskfile.goal == SqliteGoal(
        kind="sqlite",
        path=f"/out/gnucash/{PROBE_ID}.gnucash",
        checks=(
            SqliteCheck(query=COUNT_QUERY, equals="1", params={"zweck": "Testgebuehr"}),
            SqliteCheck(
                query=ROW_QUERY, equals="Testgebuehr|7,50", params={"zweck": "Testgebuehr"}
            ),
        ),
    )


def test_probe_task_file_refers_to_plan_with_probe_values() -> None:
    draft = make_draft()
    taskfile, _ = probe_files(draft, PROGRAM, PROBE_ID)
    assert taskfile.plan == TaskPlan(
        file=f"{PROBE_ID}.yaml", name="bankgebuehr", values=probe_values_expected()
    )


def test_probe_files_are_loadable(tmp_path: Path) -> None:
    draft = make_draft()
    taskfile, yaml_text = probe_files(draft, PROGRAM, PROBE_ID)
    (tmp_path / "plans").mkdir()
    (tmp_path / "tasks").mkdir()
    plan_path = tmp_path / "plans" / f"{PROBE_ID}.yaml"
    plan_path.write_text(yaml_text, encoding="utf-8")
    task_path = tmp_path / "tasks" / f"{PROBE_ID}.json"
    task_path.write_text(taskfile.model_dump_json(), encoding="utf-8")
    loaded = load_task_file(task_path)
    assert loaded == taskfile
    resolved = plan_for(loaded, task_path)
    assert resolved is not None
    assert resolved.name == "bankgebuehr"
    assert len(resolved.steps) == len(draft.plan.steps)
    assert load_plan_file(plan_path).plans == {"bankgebuehr": draft.plan}
    load_plan(plan_path, "bankgebuehr", probe_values_expected())


def test_plan_yaml_contains_no_sample_values() -> None:
    """Die Plandatei ist eine Vorlage: Beispielwerte stehen nur in der Aufgabe."""
    _, yaml_text = probe_files(make_draft(), PROGRAM, PROBE_ID)
    assert "Testgebuehr" not in yaml_text
    assert "02.01.2027" not in yaml_text


def test_budget_grows_with_plan_length() -> None:
    draft = make_draft(steps=[{"kind": "type_text", "text": "{datum}{betrag}{zweck}{bank}"}])
    taskfile, _ = probe_files(draft, PROGRAM, PROBE_ID)
    assert taskfile.budget.max_steps == 11


@pytest.mark.parametrize(
    "probe_id", ["", "Probe", "probe_1", "probe/1", "../probe", "probe 1", "probe.1", "pröbe"]
)
def test_invalid_probe_id_is_rejected(probe_id: str) -> None:
    with pytest.raises(ValueError, match=r"."):
        probe_files(make_draft(), PROGRAM, probe_id)


@pytest.mark.parametrize("probe_id", ["a", "0", "probe-1-2"])
def test_valid_probe_id_boundaries_are_accepted(probe_id: str) -> None:
    taskfile, _ = probe_files(make_draft(), PROGRAM, probe_id)
    assert taskfile.task.id == probe_id


def test_probe_files_reject_unknown_program() -> None:
    with pytest.raises(ValueError, match=r"."):
        probe_files(make_draft(), "excel", PROBE_ID)


# --- probe_docker_argv ----------------------------------------------------------------------------


def test_docker_argv_order_with_env_file(tmp_path: Path) -> None:
    probe_dir, run_dir, env_file = tmp_path / "probe", tmp_path / "run", tmp_path / ".env"
    argv = probe_docker_argv(
        probe_dir,
        run_dir,
        image="click-agent-sandbox",
        env_file=env_file,
        container_name="click-probe-1",
        task_id=PROBE_ID,
    )
    assert argv == [
        "docker",
        "run",
        "--rm",
        "--name",
        "click-probe-1",
        "--env-file",
        str(env_file),
        "-e",
        "CLICK_AGENT_MODEL=gui-owl",
        "-v",
        f"{(probe_dir / 'tasks').resolve()}:/app/sandbox/tasks:ro",
        "-v",
        f"{(probe_dir / 'plans').resolve()}:/app/sandbox/plans:ro",
        "-v",
        f"{run_dir.resolve()}:/out",
        "click-agent-sandbox",
        PROBE_ID,
    ]


def test_docker_argv_without_env_file_has_no_env_file_option(tmp_path: Path) -> None:
    argv = probe_docker_argv(
        tmp_path / "probe",
        tmp_path / "run",
        image="img",
        env_file=None,
        container_name="c",
        task_id=PROBE_ID,
    )
    assert "--env-file" not in argv
    assert argv[:5] == ["docker", "run", "--rm", "--name", "c"]
    assert argv[5:7] == ["-e", "CLICK_AGENT_MODEL=gui-owl"]
    assert argv[-2:] == ["img", PROBE_ID]


def test_docker_argv_makes_relative_paths_absolute(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    argv = probe_docker_argv(
        Path("probe"), Path("run"), image="img", env_file=None, container_name="c", task_id="t"
    )
    mounts = [argv[i + 1] for i, item in enumerate(argv) if item == "-v"]
    assert mounts == [
        f"{(tmp_path / 'probe' / 'tasks').resolve()}:/app/sandbox/tasks:ro",
        f"{(tmp_path / 'probe' / 'plans').resolve()}:/app/sandbox/plans:ro",
        f"{(tmp_path / 'run').resolve()}:/out",
    ]


def test_docker_argv_mounts_no_secrets_and_runs_no_shell(tmp_path: Path) -> None:
    argv = probe_docker_argv(
        tmp_path / "p", tmp_path / "r", image="img", env_file=None, container_name="c", task_id="t"
    )
    assert all(isinstance(item, str) for item in argv)
    assert not any(item in {"sh", "bash", "-c", "--privileged"} for item in argv)
    assert not any("ANTHROPIC" in item for item in argv)


# --- feedback_from_run ----------------------------------------------------------------------------


def rationales(n: int = 9) -> list[str]:
    return [f"Plan bankgebuehr, Schritt {i}/{n}: weiter" for i in range(1, n + 1)]


def prepare_run(
    run_dir: Path,
    *,
    events: list[dict[str, object]] | None = None,
    rows: list[tuple[str | None, str | None, object]] | None = None,
    screenshot: bool = True,
) -> None:
    write_events(
        run_dir / f"events-{PROBE_ID}-20261214-100000.jsonl",
        run_events(rationales()) if events is None else events,
    )
    make_db(
        run_dir / "gnucash" / f"{PROBE_ID}.gnucash",
        [("1", "Testgebuehr", "7,50")] if rows is None else rows,
    )
    if screenshot:
        (run_dir / f"{PROBE_ID}-ende.png").write_bytes(PNG)


def test_feedback_of_successful_run(tmp_path: Path) -> None:
    prepare_run(tmp_path)
    fb = feedback_from_run(tmp_path, PROBE_ID, make_draft())
    assert fb.end_state == "erfolg"
    assert fb.end_event == "goal_met"
    assert fb.last_step == "Schritt 9/9"
    assert fb.screenshot == PNG
    assert fb.checks == (
        CheckResult(query=COUNT_QUERY, expected="1", actual="1", ok=True),
        CheckResult(
            query=ROW_QUERY, expected="Testgebuehr|7,50", actual="Testgebuehr|7,50", ok=True
        ),
    )
    assert fb.success is True


def test_feedback_of_failed_run(tmp_path: Path) -> None:
    events = run_events(rationales()[:4], end=("verify", "fehlgeschlagen", "claim_failure"))
    prepare_run(tmp_path, events=events, rows=[])
    fb = feedback_from_run(tmp_path, PROBE_ID, make_draft())
    assert fb.end_state == "fehlgeschlagen"
    assert fb.end_event == "claim_failure"
    assert fb.last_step == "Schritt 4/9"
    assert fb.checks[0].actual == "0"
    assert fb.success is False


def test_missing_events_file_is_invalid(tmp_path: Path) -> None:
    fb = feedback_from_run(tmp_path, PROBE_ID, make_draft())
    assert fb.end_state == "ungueltig"
    assert fb.end_event is None
    assert fb.screenshot is None
    assert fb.success is False


def test_missing_database_gives_failed_checks(tmp_path: Path) -> None:
    write_events(tmp_path / f"events-{PROBE_ID}-20261214-100000.jsonl", run_events(rationales()))
    fb = feedback_from_run(tmp_path, PROBE_ID, make_draft())
    assert fb.end_state == "erfolg"
    assert [c.actual for c in fb.checks] == [None, None]
    assert fb.success is False


def test_missing_screenshot_is_none(tmp_path: Path) -> None:
    prepare_run(tmp_path, screenshot=False)
    assert feedback_from_run(tmp_path, PROBE_ID, make_draft()).screenshot is None


def test_newest_events_file_wins(tmp_path: Path) -> None:
    """Annahme: „neueste“ nach Zeitstempel im Namen; die mtime stimmt im Test damit überein."""
    old = write_events(
        tmp_path / f"events-{PROBE_ID}-20261214-090000.jsonl",
        run_events(rationales()[:2], end=("verify", "fehlgeschlagen", "claim_failure")),
    )
    os.utime(old, (1_000_000, 1_000_000))
    prepare_run(tmp_path)
    fb = feedback_from_run(tmp_path, PROBE_ID, make_draft())
    assert fb.end_state == "erfolg"
    assert fb.last_step == "Schritt 9/9"


@pytest.mark.parametrize(
    ("texts", "expected"),
    [
        pytest.param(["Plan bankgebuehr, Schritt 12/15: Tab"], "Schritt 12/15", id="zweistellig"),
        pytest.param(
            ["Plan x, Schritt 1/3: a", "freie Entscheidung"], "Schritt 1/3", id="danach-frei"
        ),
        pytest.param(["ohne Plan"], None, id="kein-schritt"),
        pytest.param([""], None, id="leer"),
    ],
)
def test_last_step_is_last_step_marker(
    tmp_path: Path, texts: list[str], expected: str | None
) -> None:
    """Annahme: last_step ist genau „Schritt i/n“, nicht die ganze Begründung."""
    prepare_run(tmp_path, events=run_events(texts))
    assert feedback_from_run(tmp_path, PROBE_ID, make_draft()).last_step == expected


def test_truncated_events_file_is_invalid(tmp_path: Path) -> None:
    path = tmp_path / f"events-{PROBE_ID}-20261214-100000.jsonl"
    path.write_text('{"seq": 0, "timest', encoding="utf-8")
    fb = feedback_from_run(tmp_path, PROBE_ID, make_draft())
    assert fb.end_state == "ungueltig"
    assert fb.end_event is None
