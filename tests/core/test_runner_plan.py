"""Integration: Laufkern + `PlanDecider` + Fake-Ausführer (docs/SPEC-PLANER.md 1.1, 3 bis 5, 10).

Der Laufkern bleibt unverändert; geprüft wird das Zusammenspiel:
- gemischter Plan aus direkten Schritten und Klick-Schritten läuft vollständig durch,
- nach dem letzten Schritt kommt `Finish`, die Zielprüfung entscheidet,
- ein Deny der Policy wiederholt denselben Schritt,
- falsche Aktionsart des Ausführers wird Entscheidungsfehler, die Kosten zählen trotzdem.
Die Umgebung ändert den Bildschirm bei jeder Beobachtung (`fingerprints=None`), damit die
Zyklus-Erkennung nicht eingreift.
"""

from __future__ import annotations

from decimal import Decimal

from fakes import Harness, click, decision, finish_success, harness, make_task

from click_agent.core.protocols import StepOutcome
from click_agent.core.runner import EndCause, RunnerDeps, RunResult, run
from click_agent.core.state_machine import RunState
from click_agent.deciders.plan import PlanDecider
from click_agent.domain.actions import Click, Key, Point, TypeText
from click_agent.planfile import GroundStep, ResolvedPlan

OUTSIDE = click(500, 5)  # außerhalb des 100x80-Bildschirms der Fakes → Deny


def mixed_plan() -> ResolvedPlan:
    return ResolvedPlan(
        name="mix",
        steps=(
            TypeText(text="abc"),
            GroundStep(target="den OK-Knopf", count=1),
            Key(keys=("enter",)),
            GroundStep(target="die Zeile 3", count=2),
        ),
    )


def run_with_plan(h: Harness, plan: ResolvedPlan) -> RunResult:
    deps = RunnerDeps(
        decider=PlanDecider(plan, h.decider),
        environment=h.environment,
        human=h.human,
        goal_check=h.goal_check,
        recorder=h.recorder,
        clock=h.clock,
    )
    return run(make_task(), deps)


def test_mixed_plan_runs_through_and_goal_check_confirms_success() -> None:
    h = harness(
        [decision(click(10, 11), cost="0.01"), decision(click(20, 21), cost="0.02")],
        fingerprints=None,
        goal_answers=[True],
    )

    result = run_with_plan(h, mixed_plan())

    assert result.state is RunState.ERFOLG
    assert result.cause is EndCause.GOAL_MET
    assert h.environment.executed == [
        TypeText(text="abc"),
        Click(point=Point(x=10, y=11), count=1),
        Key(keys=("enter",)),
        Click(point=Point(x=20, y=21), count=2),
    ]
    assert h.goal_check.calls == 1


def test_executor_is_asked_only_for_click_steps_with_step_text() -> None:
    h = harness([decision(click(10, 11)), decision(click(20, 21))], fingerprints=None)

    run_with_plan(h, mixed_plan())

    assert [ctx.task.goal for ctx in h.decider.contexts] == [
        "Click on den OK-Knopf.",
        "Double-click on die Zeile 3.",
    ]


def test_only_executor_calls_cost_money() -> None:
    h = harness(
        [decision(click(10, 11), cost="0.01"), decision(click(20, 21), cost="0.02")],
        fingerprints=None,
    )

    result = run_with_plan(h, mixed_plan())

    assert result.usage.cost_usd == Decimal("0.03")


def test_recorded_rationale_names_plan_step() -> None:
    h = harness([decision(click(10, 11)), decision(click(20, 21))], fingerprints=None)

    run_with_plan(h, mixed_plan())

    rationales = [event.rationale for event in h.recorder.events]
    assert "Plan mix, Schritt 1/4" in rationales
    assert "Plan mix, Schritt 3/4" in rationales


def test_failed_goal_check_after_plan_end_is_not_success() -> None:
    h = harness(
        [decision(click(10, 11)), decision(click(20, 21))],
        fingerprints=None,
        goal_default=False,
    )

    result = run_with_plan(h, mixed_plan())

    assert result.state is not RunState.ERFOLG
    assert h.goal_check.calls >= 1
    assert StepOutcome.GOAL_NOT_MET in [r.outcome for r in result.history]
    # Nach dem Planende wird der Ausführer nicht mehr gefragt.
    assert h.decider.calls == 2


def test_policy_deny_repeats_the_same_click_step() -> None:
    h = harness(
        [decision(OUTSIDE), decision(click(10, 11)), decision(click(20, 21))],
        fingerprints=None,
        goal_answers=[True],
    )

    result = run_with_plan(h, mixed_plan())

    assert result.state is RunState.ERFOLG
    assert [ctx.task.goal for ctx in h.decider.contexts] == [
        "Click on den OK-Knopf.",
        "Click on den OK-Knopf.",
        "Double-click on die Zeile 3.",
    ]
    assert OUTSIDE not in h.environment.attempted
    assert StepOutcome.DENIED in [r.outcome for r in result.history]
    assert h.environment.executed == [
        TypeText(text="abc"),
        Click(point=Point(x=10, y=11), count=1),
        Key(keys=("enter",)),
        Click(point=Point(x=20, y=21), count=2),
    ]


def test_executor_finish_on_click_step_ends_in_too_many_faults_with_costs() -> None:
    """Der Ausführer darf den Lauf nicht beenden: `Finish` wird Entscheidungsfehler."""
    h = harness([], default=decision(finish_success(), cost="0.01"), fingerprints=None)

    result = run_with_plan(h, mixed_plan())

    assert result.state is not RunState.ERFOLG
    assert result.cause is EndCause.TOO_MANY_FAULTS
    assert h.goal_check.calls == 0
    assert h.environment.executed == [TypeText(text="abc")]
    assert result.usage.cost_usd == Decimal("0.01") * h.decider.calls
    assert StepOutcome.DECISION_ERROR in [r.outcome for r in result.history]
