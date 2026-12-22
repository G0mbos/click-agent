"""Zusammenfassung der Messreihe (docs/SPEC-MESSREIHE.md, Abschnitt 3.2).

Festlegungen stehen im Modul-Doc von `click_agent.eval.aggregate`.
"""

from __future__ import annotations

from decimal import Decimal
from typing import get_args

import pytest
from hypothesis import given
from hypothesis import strategies as st

from click_agent.eval.aggregate import SeriesRun, Stats, Summary, aggregate
from click_agent.eval.metrics import EndState, RunResult
from click_agent.model_choice import ModelChoice

HAIKU: ModelChoice = "claude-haiku-5-5"
OWL: ModelChoice = "gui-owl"

END_EVENT_OF: dict[str, str | None] = {
    "erfolg": "goal_met",
    "braucht_input": "loop_detected",
    "abgebrochen": "budget_exhausted",
    "fehlgeschlagen": "too_many_faults",
    "ungueltig": None,
}


def result(
    task_id: str = "gnucash-porto",
    end_state: EndState = "erfolg",
    *,
    end_event: str | None = "",
    steps: int = 5,
    duration_s: float = 10.0,
    cost: str = "0.10",
    actions: int = 4,
    stalled: int = 0,
) -> RunResult:
    return RunResult(
        task_id=task_id,
        end_state=end_state,
        end_event=END_EVENT_OF[end_state] if end_event == "" else end_event,
        steps=steps,
        duration_s=duration_s,
        cost_usd=Decimal(cost),
        input_tokens=100,
        output_tokens=10,
        actions=actions,
        stalled_actions=stalled,
    )


def done(model: ModelChoice, task_id: str, repeat: int, res: RunResult | None = None) -> SeriesRun:
    return SeriesRun(
        model=model,
        task_id=task_id,
        repeat=repeat,
        status="done",
        result=res if res is not None else result(task_id),
    )


def skipped(model: ModelChoice, task_id: str, repeat: int) -> SeriesRun:
    return SeriesRun(
        model=model, task_id=task_id, repeat=repeat, status="skipped_cost", result=None
    )


def row(summaries: list[Summary], model: ModelChoice, task_id: str | None) -> Summary:
    matches = [s for s in summaries if s.model == model and s.task_id == task_id]
    assert len(matches) == 1, (model, task_id, summaries)
    return matches[0]


# --- Modelle --------------------------------------------------------------------------------------


def test_skipped_run_has_no_result_and_done_run_needs_one() -> None:
    with pytest.raises(ValueError):  # noqa: PT011  (Pydantic-Fehler ist ein ValueError)
        SeriesRun(model=HAIKU, task_id="a", repeat=1, status="skipped_cost", result=result())
    with pytest.raises(ValueError):  # noqa: PT011
        SeriesRun(model=HAIKU, task_id="a", repeat=1, status="done", result=None)


def test_repeat_starts_at_one() -> None:
    with pytest.raises(ValueError):  # noqa: PT011
        SeriesRun(model=HAIKU, task_id="a", repeat=0, status="done", result=result("a"))


# --- Reihenfolge und Zeilen -----------------------------------------------------------------------


def test_empty_input_gives_no_rows() -> None:
    assert aggregate([]) == []


def test_one_row_per_model_and_task_plus_total_per_model_in_stable_order() -> None:
    runs = [
        done(OWL, "b", 1),
        done(HAIKU, "b", 1),
        done(OWL, "a", 1),
        done(HAIKU, "a", 1),
        done(OWL, "b", 2),
    ]
    keys = [(s.model, s.task_id) for s in aggregate(runs)]
    assert keys == [
        (OWL, "b"),
        (OWL, "a"),
        (OWL, None),
        (HAIKU, "b"),
        (HAIKU, "a"),
        (HAIKU, None),
    ]


def test_aggregate_is_deterministic() -> None:
    runs = [done(OWL, "a", 1), done(HAIKU, "a", 1), done(OWL, "a", 2)]
    assert aggregate(runs) == aggregate(list(runs))


# --- Kennzahlen -----------------------------------------------------------------------------------


@pytest.fixture
def mixed() -> list[SeriesRun]:
    """Haiku auf Aufgabe a: 2 Erfolge, 1 Schleife, 1 ungültig, 1 übersprungen."""
    return [
        done(HAIKU, "a", 1, result("a", steps=5, duration_s=10.0, cost="0.10", actions=4)),
        done(HAIKU, "a", 2, result("a", steps=7, duration_s=20.0, cost="0.20", actions=6)),
        done(
            HAIKU,
            "a",
            3,
            result(
                "a",
                "braucht_input",
                steps=12,
                duration_s=60.0,
                cost="0.30",
                actions=10,
                stalled=5,
            ),
        ),
        done(
            HAIKU,
            "a",
            4,
            result("a", "ungueltig", steps=0, duration_s=0.0, cost="0.05", actions=0),
        ),
        skipped(HAIKU, "a", 5),
    ]


def test_counts(mixed: list[SeriesRun]) -> None:
    summary = row(aggregate(mixed), HAIKU, "a")
    assert summary.runs == 4  # ohne übersprungene, mit ungültigem
    assert summary.successes == 2
    assert summary.invalid == 1
    assert summary.skipped_cost == 1
    assert summary.infrastructure == 0


def test_success_rate_counts_invalid_runs_as_failures(mixed: list[SeriesRun]) -> None:
    assert row(aggregate(mixed), HAIKU, "a").success_rate == pytest.approx(0.5)


def test_duration_and_steps_stats_exclude_invalid_runs(mixed: list[SeriesRun]) -> None:
    summary = row(aggregate(mixed), HAIKU, "a")
    assert summary.duration == Stats(median=20.0, min=10.0, max=60.0)
    assert summary.steps == Stats(median=7.0, min=5.0, max=12.0)


def test_success_only_stats(mixed: list[SeriesRun]) -> None:
    summary = row(aggregate(mixed), HAIKU, "a")
    assert summary.duration_success == Stats(median=15.0, min=10.0, max=20.0)
    assert summary.steps_success == Stats(median=6.0, min=5.0, max=7.0)


def test_costs_include_invalid_runs(mixed: list[SeriesRun]) -> None:
    summary = row(aggregate(mixed), HAIKU, "a")
    assert summary.cost_total == Decimal("0.65")
    assert summary.cost_per_success == Decimal("0.325")


def test_stall_ratio(mixed: list[SeriesRun]) -> None:
    assert row(aggregate(mixed), HAIKU, "a").stall_ratio == pytest.approx(5 / 20)


def test_end_events_count_invalid_under_own_key(mixed: list[SeriesRun]) -> None:
    assert row(aggregate(mixed), HAIKU, "a").end_events == {
        "goal_met": 2,
        "loop_detected": 1,
        "ungueltig": 1,
    }


def test_no_success_gives_no_cost_per_success_and_empty_success_stats() -> None:
    runs = [done(OWL, "a", 1, result("a", "abgebrochen", cost="0"))]
    summary = row(aggregate(runs), OWL, "a")
    assert summary.successes == 0
    assert summary.success_rate == 0.0
    assert summary.cost_per_success is None
    assert summary.duration_success == Stats(median=None, min=None, max=None)
    assert summary.steps_success == Stats(median=None, min=None, max=None)


def test_only_skipped_runs_give_empty_values() -> None:
    summary = row(aggregate([skipped(HAIKU, "a", 1), skipped(HAIKU, "a", 2)]), HAIKU, "a")
    assert summary.runs == 0
    assert summary.skipped_cost == 2
    assert summary.success_rate is None
    assert summary.duration == Stats(median=None, min=None, max=None)
    assert summary.cost_total == Decimal(0)
    assert summary.cost_per_success is None
    assert summary.stall_ratio is None
    assert summary.end_events == {}


def test_only_invalid_runs_have_no_duration_stats() -> None:
    runs = [done(HAIKU, "a", 1, result("a", "ungueltig", cost="0.02", actions=0))]
    summary = row(aggregate(runs), HAIKU, "a")
    assert summary.runs == 1
    assert summary.invalid == 1
    assert summary.success_rate == 0.0
    assert summary.duration == Stats(median=None, min=None, max=None)
    assert summary.cost_total == Decimal("0.02")


def test_no_actions_gives_no_stall_ratio() -> None:
    runs = [done(OWL, "a", 1, result("a", actions=0, stalled=0))]
    assert row(aggregate(runs), OWL, "a").stall_ratio is None


def test_infrastructure_failures_are_counted_separately() -> None:
    runs = [
        done(OWL, "a", 1, result("a", "fehlgeschlagen", end_event="too_many_faults")),
        done(OWL, "a", 2, result("a", "fehlgeschlagen", end_event="crash")),
        done(OWL, "a", 3, result("a", "fehlgeschlagen", end_event="claim_failure")),
        done(OWL, "a", 4, result("a")),
    ]
    summary = row(aggregate(runs), OWL, "a")
    assert summary.infrastructure == 2
    assert summary.runs == 4


def test_total_row_combines_all_tasks_of_the_model() -> None:
    runs = [
        done(HAIKU, "a", 1, result("a", duration_s=10.0, cost="0.10")),
        done(HAIKU, "b", 1, result("b", "abgebrochen", duration_s=30.0, cost="0.30")),
        skipped(HAIKU, "b", 2),
        done(OWL, "a", 1, result("a", duration_s=99.0, cost="0")),
    ]
    total = row(aggregate(runs), HAIKU, None)
    assert total.runs == 2
    assert total.successes == 1
    assert total.success_rate == pytest.approx(0.5)
    assert total.skipped_cost == 1
    assert total.duration == Stats(median=20.0, min=10.0, max=30.0)
    assert total.cost_total == Decimal("0.40")
    assert total.cost_per_success == Decimal("0.40")
    assert total.end_events == {"goal_met": 1, "budget_exhausted": 1}


def test_models_do_not_mix() -> None:
    runs = [done(HAIKU, "a", 1, result("a", cost="0.10")), done(OWL, "a", 1, result("a", cost="0"))]
    summaries = aggregate(runs)
    assert row(summaries, HAIKU, "a").cost_total == Decimal("0.10")
    assert row(summaries, OWL, "a").cost_total == Decimal(0)
    assert row(summaries, OWL, None).runs == 1


# --- Eigenschaften (für beliebige Läufe) ----------------------------------------------------------

END_STATES: tuple[EndState, ...] = get_args(EndState.__value__)
MODELS: tuple[ModelChoice, ...] = (HAIKU, OWL)


@st.composite
def series_runs(draw: st.DrawFn) -> list[SeriesRun]:
    count = draw(st.integers(min_value=0, max_value=25))
    runs: list[SeriesRun] = []
    for index in range(count):
        model = draw(st.sampled_from(MODELS))
        task_id = draw(st.sampled_from(("a", "b", "c")))
        if draw(st.booleans()) and draw(st.booleans()):
            runs.append(skipped(model, task_id, index + 1))
            continue
        end_state = draw(st.sampled_from(END_STATES))
        actions = draw(st.integers(min_value=0, max_value=30))
        res = result(
            task_id,
            end_state,
            steps=draw(st.integers(min_value=0, max_value=30)),
            duration_s=draw(st.floats(min_value=0, max_value=600, allow_nan=False)),
            cost=str(Decimal(draw(st.integers(min_value=0, max_value=3000))) / 10000),
            actions=actions,
            stalled=draw(st.integers(min_value=0, max_value=actions)),
        )
        runs.append(done(model, task_id, index + 1, res))
    return runs


@given(series_runs())
def test_property_success_rate_between_zero_and_one(runs: list[SeriesRun]) -> None:
    for summary in aggregate(runs):
        assert summary.success_rate is None or 0.0 <= summary.success_rate <= 1.0
        assert (summary.success_rate is None) == (summary.runs == 0)


@given(series_runs())
def test_property_end_events_sum_to_runs(runs: list[SeriesRun]) -> None:
    for summary in aggregate(runs):
        assert sum(summary.end_events.values()) == summary.runs


@given(series_runs())
def test_property_cost_total_is_sum_of_done_runs(runs: list[SeriesRun]) -> None:
    for summary in aggregate(runs):
        expected = sum(
            (
                r.result.cost_usd
                for r in runs
                if r.result is not None
                and r.model == summary.model
                and (summary.task_id is None or r.task_id == summary.task_id)
            ),
            Decimal(0),
        )
        assert summary.cost_total == expected


@given(series_runs())
def test_property_zero_successes_means_no_cost_per_success(runs: list[SeriesRun]) -> None:
    for summary in aggregate(runs):
        assert (summary.cost_per_success is None) == (summary.successes == 0)


@given(series_runs())
def test_property_counts_are_consistent(runs: list[SeriesRun]) -> None:
    for summary in aggregate(runs):
        matching = [
            r
            for r in runs
            if r.model == summary.model
            and (summary.task_id is None or r.task_id == summary.task_id)
        ]
        assert summary.runs == sum(1 for r in matching if r.status == "done")
        assert summary.skipped_cost == sum(1 for r in matching if r.status == "skipped_cost")
        assert 0 <= summary.successes <= summary.runs
        assert 0 <= summary.invalid <= summary.runs
        assert summary.stall_ratio is None or 0.0 <= summary.stall_ratio <= 1.0


@given(series_runs())
def test_property_every_model_has_exactly_one_total_row(runs: list[SeriesRun]) -> None:
    summaries = aggregate(runs)
    models = {r.model for r in runs}
    totals = [s.model for s in summaries if s.task_id is None]
    assert sorted(totals) == sorted(models)
    pairs = {(r.model, r.task_id) for r in runs}
    assert {(s.model, s.task_id) for s in summaries if s.task_id is not None} == pairs


@given(series_runs())
def test_property_stats_are_ordered(runs: list[SeriesRun]) -> None:
    for summary in aggregate(runs):
        for stats in (summary.duration, summary.steps, summary.duration_success):
            if stats.median is None:
                assert stats.min is None
                assert stats.max is None
            else:
                assert stats.min is not None
                assert stats.max is not None
                assert stats.min <= stats.median <= stats.max
