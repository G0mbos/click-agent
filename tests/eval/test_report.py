"""Bericht der Messreihe: CSV und eigenständiges HTML (docs/SPEC-MESSREIHE.md, Abschnitt 3.3).

Festlegungen (Spaltennamen, „Gesamt“, Gedankenstrich) stehen im Modul-Doc von
`click_agent.eval.report`.
"""

from __future__ import annotations

import csv
import re
from decimal import Decimal
from pathlib import Path

import pytest

from click_agent.eval.aggregate import SeriesRun, Stats, Summary
from click_agent.eval.metrics import RunResult
from click_agent.eval.report import render_html, write_report
from click_agent.model_choice import ModelChoice

HAIKU: ModelChoice = "claude-haiku-5-5"
OWL: ModelChoice = "gui-owl"
DASH = "\u2013"  # Anzeige für fehlende Werte
EMPTY = Stats(median=None, min=None, max=None)


def result(task_id: str, *, cost: str = "0.0123456", end_event: str = "goal_met") -> RunResult:
    return RunResult(
        task_id=task_id,
        end_state="erfolg" if end_event == "goal_met" else "braucht_input",
        end_event=end_event,
        steps=7,
        duration_s=42.5,
        cost_usd=Decimal(cost),
        input_tokens=1000,
        output_tokens=50,
        actions=6,
        stalled_actions=1,
    )


def summary(
    model: ModelChoice,
    task_id: str | None,
    *,
    successes: int = 1,
    cost_per_success: Decimal | None = Decimal("0.0123456"),
    end_events: dict[str, int] | None = None,
) -> Summary:
    stats = Stats(median=42.5, min=42.5, max=42.5)
    return Summary(
        model=model,
        task_id=task_id,
        runs=1,
        successes=successes,
        success_rate=float(successes),
        invalid=0,
        skipped_cost=1,
        infrastructure=0,
        duration=stats,
        duration_success=stats if successes else EMPTY,
        steps=Stats(median=7, min=7, max=7),
        steps_success=Stats(median=7, min=7, max=7) if successes else EMPTY,
        cost_total=Decimal("0.0123456"),
        cost_per_success=cost_per_success,
        stall_ratio=1 / 6,
        end_events=end_events if end_events is not None else {"goal_met": 1},
    )


@pytest.fixture
def runs() -> list[SeriesRun]:
    return [
        SeriesRun(
            model=OWL,
            task_id="gnucash-porto",
            repeat=1,
            status="done",
            result=result("gnucash-porto", cost="0"),
        ),
        SeriesRun(
            model=HAIKU,
            task_id="gnucash-porto",
            repeat=1,
            status="done",
            result=result("gnucash-porto"),
        ),
        SeriesRun(
            model=HAIKU, task_id="gnucash-miete", repeat=1, status="skipped_cost", result=None
        ),
    ]


@pytest.fixture
def summaries() -> list[Summary]:
    return [
        summary(OWL, "gnucash-porto", successes=0, cost_per_success=None, end_events={}),
        summary(OWL, None, successes=0, cost_per_success=None, end_events={}),
        summary(HAIKU, "gnucash-porto"),
        summary(HAIKU, "gnucash-miete", successes=0, cost_per_success=None, end_events={}),
        summary(HAIKU, None),
    ]


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file))


# --- Dateien --------------------------------------------------------------------------------------


def test_write_report_creates_three_files(
    tmp_path: Path, runs: list[SeriesRun], summaries: list[Summary]
) -> None:
    out = tmp_path / "serie" / "neu"  # existiert noch nicht
    write_report(runs, summaries, out)
    assert (out / "runs.csv").is_file()
    assert (out / "summary.csv").is_file()
    assert (out / "bericht.html").is_file()


def test_runs_csv_has_one_row_per_run_including_skipped(
    tmp_path: Path, runs: list[SeriesRun], summaries: list[Summary]
) -> None:
    write_report(runs, summaries, tmp_path)
    rows = read_csv(tmp_path / "runs.csv")
    assert len(rows) == 3
    assert {"model", "task_id", "repeat", "status", "end_state", "end_event", "cost_usd"} <= set(
        rows[0]
    )
    assert [(r["model"], r["task_id"], r["repeat"], r["status"]) for r in rows] == [
        (OWL, "gnucash-porto", "1", "done"),
        (HAIKU, "gnucash-porto", "1", "done"),
        (HAIKU, "gnucash-miete", "1", "skipped_cost"),
    ]


def test_runs_csv_keeps_costs_exact_and_leaves_skipped_results_empty(
    tmp_path: Path, runs: list[SeriesRun], summaries: list[Summary]
) -> None:
    write_report(runs, summaries, tmp_path)
    rows = read_csv(tmp_path / "runs.csv")
    assert Decimal(rows[1]["cost_usd"]) == Decimal("0.0123456")
    assert rows[1]["end_state"] == "erfolg"
    assert rows[1]["end_event"] == "goal_met"
    assert rows[2]["end_state"] == ""
    assert rows[2]["cost_usd"] == ""


def test_summary_csv_has_one_row_per_summary(
    tmp_path: Path, runs: list[SeriesRun], summaries: list[Summary]
) -> None:
    write_report(runs, summaries, tmp_path)
    rows = read_csv(tmp_path / "summary.csv")
    assert len(rows) == len(summaries)
    assert {
        "model",
        "task_id",
        "runs",
        "successes",
        "success_rate",
        "invalid",
        "skipped_cost",
        "infrastructure",
        "cost_total",
        "cost_per_success",
        "stall_ratio",
    } <= set(rows[0])
    assert [(r["model"], r["task_id"]) for r in rows] == [
        (OWL, "gnucash-porto"),
        (OWL, ""),
        (HAIKU, "gnucash-porto"),
        (HAIKU, "gnucash-miete"),
        (HAIKU, ""),
    ]
    assert rows[0]["cost_per_success"] == ""
    assert Decimal(rows[2]["cost_per_success"]) == Decimal("0.0123456")
    assert Decimal(rows[4]["cost_total"]) == Decimal("0.0123456")


def test_written_html_equals_render_html(
    tmp_path: Path, runs: list[SeriesRun], summaries: list[Summary]
) -> None:
    write_report(runs, summaries, tmp_path)
    assert (tmp_path / "bericht.html").read_text(encoding="utf-8") == render_html(runs, summaries)


def test_write_report_with_no_runs_still_writes_headers(tmp_path: Path) -> None:
    write_report([], [], tmp_path)
    assert (tmp_path / "runs.csv").read_text(encoding="utf-8").strip() != ""
    assert (tmp_path / "summary.csv").read_text(encoding="utf-8").strip() != ""
    assert "<html" in (tmp_path / "bericht.html").read_text(encoding="utf-8").lower()


# --- HTML-Inhalt ----------------------------------------------------------------------------------


def test_html_is_a_document_with_table_svg_and_total(
    runs: list[SeriesRun], summaries: list[Summary]
) -> None:
    html = render_html(runs, summaries)
    lower = html.lower()
    assert lower.lstrip().startswith("<!doctype html>")
    assert "<table" in lower
    assert lower.count("<svg") >= 3  # Erfolgsquote, Dauer, Kosten
    assert "Gesamt" in html


def test_html_names_every_task_and_model(runs: list[SeriesRun], summaries: list[Summary]) -> None:
    html = render_html(runs, summaries)
    for text in ("gnucash-porto", "gnucash-miete"):
        assert text in html
    for model in (OWL, HAIKU):
        assert model in html


def test_html_shows_dash_for_missing_cost_per_success(
    runs: list[SeriesRun], summaries: list[Summary]
) -> None:
    assert DASH in render_html(runs, summaries)


def test_html_has_no_external_urls(runs: list[SeriesRun], summaries: list[Summary]) -> None:
    html = render_html(runs, summaries).lower()
    assert "http://" not in html
    assert "https://" not in html
    assert re.search(r"""(src|href)\s*=\s*["']?//""", html) is None
    assert "//cdn" not in html
    assert "@import" not in html


def test_html_contains_no_script(runs: list[SeriesRun], summaries: list[Summary]) -> None:
    assert "<script" not in render_html(runs, summaries).lower()


# --- Sicherheit: Texte aus Aufgaben und Ereignissen werden escaped --------------------------------

EVIL = "<script>alert(1)</script>"


def test_task_id_is_html_escaped() -> None:
    runs = [SeriesRun(model=HAIKU, task_id=EVIL, repeat=1, status="done", result=result(EVIL))]
    summaries = [summary(HAIKU, EVIL), summary(HAIKU, None)]
    html = render_html(runs, summaries)
    assert EVIL not in html
    assert "<script" not in html.lower()
    assert "&lt;script&gt;" in html


def test_end_event_is_html_escaped() -> None:
    runs = [
        SeriesRun(
            model=HAIKU,
            task_id="gnucash-porto",
            repeat=1,
            status="done",
            result=result("gnucash-porto", end_event=EVIL),
        )
    ]
    summaries = [
        summary(HAIKU, "gnucash-porto", end_events={EVIL: 1}),
        summary(HAIKU, None, end_events={EVIL: 1}),
    ]
    html = render_html(runs, summaries)
    assert EVIL not in html
    assert "<script" not in html.lower()


def test_attribute_breakout_in_task_id_is_escaped() -> None:
    evil = '"><img src=x onerror=alert(1)>'
    runs = [SeriesRun(model=HAIKU, task_id=evil, repeat=1, status="done", result=result(evil))]
    html = render_html(runs, [summary(HAIKU, evil), summary(HAIKU, None)])
    assert "<img" not in html.lower()
