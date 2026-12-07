"""Sitzung mit Fake-`runner_factory` (docs/SPEC-DEMO-UI.md, Abschnitte 6 und 11.5).

Ohne Netzwerk und ohne Modell. Jede Wartestelle hat ein Timeout (`ui_fakes.WAIT`).
"""

from __future__ import annotations

import threading
import time
from decimal import Decimal
from pathlib import Path

import pytest
from ui_fakes import (
    EDITOR_GOAL,
    RECHNER_GOAL,
    WAIT,
    WEB_GOAL,
    blocking,
    clipboard_template,
    confirming,
    dom_template,
    drain,
    emit,
    next_event,
    plan,
    recorded,
    result,
    session,
    start_and_finish,
    start_request,
    template,
    until,
    usage,
    wait_for_stop,
)

from click_agent.cli import ClipboardGoal, DomGoal, FileGoal
from click_agent.core.protocols import RecordedEvent
from click_agent.core.runner import EndCause, RunResult
from click_agent.core.state_machine import RunEvent, RunState
from click_agent.domain.actions import Click, Point, TypeText
from click_agent.ui.plan import RunPlan, build_run_plan
from click_agent.ui.session import RunnerHooks, RunSession, SessionBusy, WebHumanGate

S = RunState
E = RunEvent


def decided_click(seq: int, step: int, cost: str = "0.01") -> RecordedEvent:
    return recorded(
        seq,
        S.DECIDE,
        E.DECIDED,
        S.POLICY,
        step=step,
        action=Click(point=Point(x=10 * step, y=20)),
        usage=usage(100, 10, cost),
        rationale=f"Schritt {step}.",
    )


def three_steps() -> list[RecordedEvent]:
    events: list[RecordedEvent] = []
    seq = 1
    for step in (1, 2, 3):
        events.append(decided_click(seq, step))
        events.append(
            recorded(
                seq + 1,
                S.EXECUTE,
                E.EXECUTED,
                S.VERIFY,
                step=step,
                action=Click(point=Point(x=10 * step, y=20)),
            )
        )
        seq += 2
    return events


def restart(run_session: RunSession) -> None:
    """Abschnitt 13.13: Der Lauf ist vor `end` als beendet markiert, ein direkter Start gelingt."""
    run_session.start(plan())


# --- Start und Ereignisfolge ----------------------------------------------------------------------


def test_start_returns_immediately_and_runs_in_daemon_thread() -> None:
    release = threading.Event()
    run_session, factory = session(blocking(release))
    try:
        before = time.monotonic()
        run_session.start(plan())
        assert time.monotonic() - before < 1.0
        assert factory.started.wait(WAIT)
        runner_threads = [t for t in threading.enumerate() if t is not threading.current_thread()]
        assert any(t.daemon for t in runner_threads)
    finally:
        release.set()


def test_first_event_is_run_started() -> None:
    run_session, _ = session()
    events = start_and_finish(run_session, plan(cost="0.12"))
    first = events[0]
    assert first["type"] == "run_started"
    assert first["id"] == 1
    assert first["goal"] == EDITOR_GOAL
    assert first["verified"] is True
    assert first["template"] == "editor"
    assert Decimal(str(first["max_cost_usd"])) == Decimal("0.12")


def test_run_started_for_free_text_is_not_verified() -> None:
    run_session, _ = session()
    first = start_and_finish(run_session, plan("Öffne das Hilfe-Menü."))[0]
    assert first["type"] == "run_started"
    assert first["verified"] is False


def test_start_directly_after_end_always_succeeds() -> None:
    # Abschnitt 13.13, mehrfach wiederholt, damit ein Wettlauf auffällt.
    run_session, factory = session()
    sub = run_session.subscribe()
    for _ in range(20):
        run_session.start(plan())
        until(sub, "end")
    assert len(factory.plans) == 20


# --- Zieldatei vor dem Start (Abschnitt 13.12) ----------------------------------------------------


def file_plan(goal_file: Path, goal: str = EDITOR_GOAL) -> RunPlan:
    # Annahme: build_run_plan prüft den Pfad nicht (das macht load_templates), siehe Bericht.
    return build_run_plan(template(goal_path=str(goal_file)), "editor", start_request(goal))


def test_session_deletes_goal_file_before_runner_starts(tmp_path: Path) -> None:
    goal_file = tmp_path / "notiz.txt"
    goal_file.write_text("altes Ergebnis", encoding="utf-8")
    seen: list[bool] = []

    def script(hooks: RunnerHooks) -> RunResult:
        seen.append(goal_file.exists())
        return result()

    run_session, _ = session(script)
    run_plan = file_plan(goal_file)
    assert isinstance(run_plan.goal, FileGoal)
    assert Path(run_plan.goal.path) == goal_file
    events = start_and_finish(run_session, run_plan)
    assert seen == [False]
    assert events[-1]["cause"] == "goal_met"


def test_missing_goal_file_is_no_error(tmp_path: Path) -> None:
    run_session, factory = session()
    events = start_and_finish(run_session, file_plan(tmp_path / "fehlt.txt"))
    assert len(factory.plans) == 1
    assert events[-1]["cause"] == "goal_met"


def test_free_text_run_keeps_template_goal_file(tmp_path: Path) -> None:
    goal_file = tmp_path / "notiz.txt"
    goal_file.write_text("bleibt", encoding="utf-8")
    run_plan = file_plan(goal_file, "Öffne das Hilfe-Menü.")
    assert run_plan.goal is None
    run_session, _ = session()
    start_and_finish(run_session, run_plan)
    assert goal_file.read_text(encoding="utf-8") == "bleibt"


def test_clipboard_goal_run_deletes_no_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Spezifikation RECHNER 4 und 6: Bei einem Zwischenablage-Ziel wird keine Datei gelöscht.
    # Dateien mit den Werten des Ziels als Namen im Arbeitsordner bleiben unberührt.
    monkeypatch.chdir(tmp_path)
    kept = [tmp_path / "galculator", tmp_path / "4862"]
    for path in kept:
        path.write_text("bleibt", encoding="utf-8")
    run_plan = build_run_plan(clipboard_template(), "rechner", start_request(RECHNER_GOAL))
    assert isinstance(run_plan.goal, ClipboardGoal)
    run_session, factory = session()
    events = start_and_finish(run_session, run_plan)
    assert factory.plans == [run_plan]
    assert events[-1]["cause"] == "goal_met"
    assert all(path.read_text(encoding="utf-8") == "bleibt" for path in kept)


def test_dom_goal_run_deletes_no_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Spezifikation WEB-DOM 4: Bei einem DOM-Ziel gibt es nichts zurückzusetzen.
    # Dateien mit Werten des Ziels als Namen im Arbeitsordner bleiben unberührt.
    monkeypatch.chdir(tmp_path)
    kept = [tmp_path / "bestellung.txt", tmp_path / "9222"]
    for path in kept:
        path.write_text("bleibt", encoding="utf-8")
    run_plan = build_run_plan(dom_template(), "web", start_request(WEB_GOAL, "web"))
    assert isinstance(run_plan.goal, DomGoal)
    run_session, factory = session()
    events = start_and_finish(run_session, run_plan)
    assert factory.plans == [run_plan]
    assert events[-1]["cause"] == "goal_met"
    assert all(path.read_text(encoding="utf-8") == "bleibt" for path in kept)


def test_factory_gets_the_plan() -> None:
    run_session, factory = session()
    run_plan = plan()
    start_and_finish(run_session, run_plan)
    assert factory.plans == [run_plan]


def test_events_are_mapped_and_numbered_from_one() -> None:
    run_session, _ = session(emit(three_steps()))
    events = start_and_finish(run_session, plan())
    assert [e["type"] for e in events] == [
        "run_started",
        "decision",
        "executed",
        "decision",
        "executed",
        "decision",
        "executed",
        "end",
    ]
    assert [e["id"] for e in events] == list(range(1, len(events) + 1))


def test_events_that_map_to_none_are_not_sent_and_do_not_consume_ids() -> None:
    noise = [
        recorded(1, S.INIT, E.START, S.OBSERVE),
        recorded(2, S.OBSERVE, E.OBSERVED, S.DECIDE),
        recorded(3, S.POLICY, E.ALLOW, S.EXECUTE, action=Click(point=Point(x=1, y=1))),
    ]
    run_session, _ = session(emit(noise))
    events = start_and_finish(run_session, plan())
    assert [e["type"] for e in events] == ["run_started", "end"]
    assert [e["id"] for e in events] == [1, 2]


def test_exactly_one_end_event_with_result() -> None:
    end = result(RunState.ABGEBROCHEN, EndCause.BUDGET_STEPS, "Schrittbudget erschöpft.", steps=4)
    run_session, _ = session(emit([], end))
    sub = run_session.subscribe()
    run_session.start(plan())
    events = until(sub, "end")
    events += drain(sub)
    ends = [e for e in events if e["type"] == "end"]
    assert len(ends) == 1
    assert ends[0]["state"] == "abgebrochen"
    assert ends[0]["cause"] == "budget_steps"
    assert ends[0]["reason"] == "Schrittbudget erschöpft."
    assert ends[0]["steps"] == 4
    assert ends[0]["verified"] is True


def test_end_event_of_free_text_is_not_verified() -> None:
    run_session, _ = session()
    end = start_and_finish(run_session, plan("Öffne das Hilfe-Menü."))[-1]
    assert end["type"] == "end"
    assert end["verified"] is False


def test_usage_totals_are_summed_from_recorded_events() -> None:
    run_session, _ = session(emit(three_steps()))
    events = start_and_finish(run_session, plan())
    decisions = [e for e in events if e["type"] == "decision"]
    assert [e["input_tokens"] for e in decisions] == [100, 200, 300]
    assert [e["output_tokens"] for e in decisions] == [10, 20, 30]
    assert [Decimal(str(e["cost_usd"])) for e in decisions] == [
        Decimal("0.01"),
        Decimal("0.02"),
        Decimal("0.03"),
    ]


def test_events_without_usage_do_not_change_totals() -> None:
    events_in = [
        decided_click(1, 1, "0.02"),
        recorded(2, S.EXECUTE, E.FAULT, S.OBSERVE, step=1, usage=None, detail="x"),
        decided_click(3, 2, "0.03"),
    ]
    run_session, _ = session(emit(events_in))
    decisions = [e for e in start_and_finish(run_session, plan()) if e["type"] == "decision"]
    assert [Decimal(str(e["cost_usd"])) for e in decisions] == [Decimal("0.02"), Decimal("0.05")]


# --- Ausnahme in der Fabrik -----------------------------------------------------------------------


class SecretError(RuntimeError):
    pass


def test_exception_in_factory_gives_exactly_one_crash_end() -> None:
    def explode(hooks: RunnerHooks) -> RunResult:
        raise SecretError("geheime Meldung mit sk-ant-xyz")

    run_session, _ = session(explode)
    sub = run_session.subscribe()
    run_session.start(plan())
    events = until(sub, "end") + drain(sub)
    ends = [e for e in events if e["type"] == "end"]
    assert len(ends) == 1
    end = ends[0]
    assert end["state"] == "fehlgeschlagen"
    assert end["cause"] == "crash"
    reason = str(end["reason"])
    assert "SecretError" in reason
    assert "geheime" not in reason
    assert "sk-ant" not in reason


def test_session_is_free_again_after_crash() -> None:
    def explode(hooks: RunnerHooks) -> RunResult:
        raise SecretError("x")

    run_session, factory = session(explode)
    start_and_finish(run_session, plan())
    restart(run_session)
    assert factory.started.is_set()


# --- Belegt ---------------------------------------------------------------------------------------


def test_second_start_while_running_raises_session_busy() -> None:
    release = threading.Event()
    run_session, factory = session(blocking(release))
    try:
        run_session.start(plan())
        assert factory.started.wait(WAIT)
        with pytest.raises(SessionBusy):
            run_session.start(plan())
    finally:
        release.set()


def test_start_after_end_is_allowed() -> None:
    run_session, factory = session()
    start_and_finish(run_session, plan())
    restart(run_session)
    deadline = time.monotonic() + WAIT
    while len(factory.plans) < 2 and time.monotonic() < deadline:
        time.sleep(0.01)
    assert len(factory.plans) == 2


# --- Replay ---------------------------------------------------------------------------------------


def test_late_subscriber_gets_replay_of_the_run() -> None:
    run_session, _ = session(emit(three_steps()))
    live = start_and_finish(run_session, plan())
    late = run_session.subscribe()
    replay = drain(late)
    assert replay == live


def test_replay_while_running_then_new_events() -> None:
    release = threading.Event()

    def script(hooks: RunnerHooks) -> RunResult:
        hooks.recorder.append(decided_click(1, 1))
        release.wait(WAIT)
        hooks.recorder.append(decided_click(2, 2))
        return result()

    run_session, _ = session(script)
    first = run_session.subscribe()
    run_session.start(plan())
    until(first, "decision")
    late = run_session.subscribe()
    try:
        replay = [next_event(late), next_event(late)]
        assert [e["type"] for e in replay] == ["run_started", "decision"]
    finally:
        release.set()
    rest = until(late, "end")
    assert [e["type"] for e in rest] == ["decision", "end"]
    assert [e["id"] for e in replay + rest] == [1, 2, 3, 4]


def test_new_run_clears_the_replay() -> None:
    run_session, _ = session(emit(three_steps()))
    start_and_finish(run_session, plan())
    sub = run_session.subscribe()
    drain(sub)
    restart(run_session)
    until(sub, "end")
    late = run_session.subscribe()
    replay = drain(late)
    assert sum(1 for e in replay if e["type"] == "run_started") == 1
    assert replay[0]["type"] == "run_started"
    assert replay[0]["id"] == 1
    assert sum(1 for e in replay if e["type"] == "end") == 1


def test_ids_restart_at_one_per_run() -> None:
    run_session, _ = session()
    sub = run_session.subscribe()
    run_session.start(plan())
    first = until(sub, "end")
    restart(run_session)
    second = until(sub, "end")
    assert [e["id"] for e in first] == list(range(1, len(first) + 1))
    assert [e["id"] for e in second] == list(range(1, len(second) + 1))
    assert second[0]["type"] == "run_started"


def test_unsubscribed_queue_gets_no_more_events() -> None:
    run_session, _ = session()
    sub = run_session.subscribe()
    run_session.unsubscribe(sub)
    other = run_session.subscribe()
    run_session.start(plan())
    until(other, "end")
    assert drain(sub, 0.2) == []


# --- Mehrere Abonnenten ---------------------------------------------------------------------------


def test_several_subscribers_get_all_events_in_the_same_order() -> None:
    many: list[RecordedEvent] = []
    for step in range(1, 41):
        many.append(decided_click(2 * step - 1, step, "0.001"))
        many.append(
            recorded(
                2 * step,
                S.EXECUTE,
                E.EXECUTED,
                S.VERIFY,
                step=step,
                action=TypeText(text=f"t{step}"),
            )
        )
    run_session, _ = session(emit(many))
    subs = [run_session.subscribe() for _ in range(4)]
    run_session.start(plan())
    received: list[list[dict[str, object]]] = [[] for _ in subs]

    def reader(index: int) -> None:
        received[index] = until(subs[index], "end")

    threads = [threading.Thread(target=reader, args=(i,), daemon=True) for i in range(len(subs))]
    for t in threads:
        t.start()
    for t in threads:
        t.join(WAIT * 2)
    assert all(len(r) == 2 + 80 for r in received)
    assert all(r == received[0] for r in received)
    assert [e["id"] for e in received[0]] == list(range(1, 83))


# --- Stopp ----------------------------------------------------------------------------------------


def test_stop_sets_the_flag() -> None:
    seen: list[bool] = []
    run_session, factory = session(wait_for_stop(seen))
    sub = run_session.subscribe()
    run_session.start(plan())
    assert factory.started.wait(WAIT)
    assert factory.hooks[0].stop_requested() is False
    run_session.stop()
    end = until(sub, "end")[-1]
    assert seen == [True]
    assert end["cause"] == "stopped_by_human"


def test_stop_without_run_has_no_effect() -> None:
    run_session, factory = session()
    run_session.stop()
    run_session.stop()
    assert factory.plans == []


def test_stop_flag_is_reset_for_the_next_run() -> None:
    seen: list[bool] = []
    run_session, factory = session(wait_for_stop(seen))
    sub = run_session.subscribe()
    run_session.start(plan())
    assert factory.started.wait(WAIT)
    run_session.stop()
    until(sub, "end")
    factory.script = lambda hooks: (
        result()
        if not hooks.stop_requested()
        else result(RunState.ABGEBROCHEN, EndCause.STOPPED_BY_HUMAN, "alt")
    )
    restart(run_session)
    end = until(sub, "end")[-1]
    assert end["cause"] == "goal_met"


def test_stop_resolves_waiting_confirm_with_false() -> None:
    answers: list[bool] = []
    run_session, _ = session(confirming(answers))
    sub = run_session.subscribe()
    run_session.start(plan())
    request = until(sub, "confirm_request")[-1]
    run_session.stop()
    done = until(sub, "confirm_done")[-1]
    assert done["request_id"] == request["request_id"]
    assert done["approved"] is False
    assert done["by"] == "stop"
    until(sub, "end")
    assert answers == [False]


# --- Rückfrage ------------------------------------------------------------------------------------


def test_confirm_request_event_has_specified_fields() -> None:
    answers: list[bool] = []
    run_session, _ = session(confirming(answers))
    sub = run_session.subscribe()
    run_session.start(plan())
    request = until(sub, "confirm_request")[-1]
    try:
        assert isinstance(request["request_id"], int)
        assert request["reason"] == "Region Absenden"
        action = request["action"]
        assert isinstance(action, dict)
        assert action["kind"] == "click"
    finally:
        run_session.stop()
        until(sub, "end")


@pytest.mark.parametrize("approved", [True, False])
def test_answer_resolves_confirm(approved: bool) -> None:
    answers: list[bool] = []
    run_session, _ = session(confirming(answers))
    sub = run_session.subscribe()
    run_session.start(plan())
    request = until(sub, "confirm_request")[-1]
    request_id = request["request_id"]
    assert isinstance(request_id, int)
    assert run_session.answer(request_id, approved) is True
    done = until(sub, "confirm_done")[-1]
    assert done == {
        "type": "confirm_done",
        "id": done["id"],
        "request_id": request_id,
        "approved": approved,
        "by": "human",
    }
    until(sub, "end")
    assert answers == [approved]


def test_answer_with_wrong_id_returns_false_and_keeps_waiting() -> None:
    answers: list[bool] = []
    run_session, _ = session(confirming(answers))
    sub = run_session.subscribe()
    run_session.start(plan())
    request = until(sub, "confirm_request")[-1]
    request_id = request["request_id"]
    assert isinstance(request_id, int)
    assert run_session.answer(request_id + 1, True) is False
    assert answers == []
    assert run_session.answer(request_id, True) is True
    until(sub, "end")
    assert answers == [True]


def test_answer_without_open_confirm_returns_false() -> None:
    run_session, _ = session()
    assert run_session.answer(1, True) is False


def test_second_answer_to_the_same_request_returns_false() -> None:
    answers: list[bool] = []
    run_session, _ = session(confirming(answers))
    sub = run_session.subscribe()
    run_session.start(plan())
    request_id = until(sub, "confirm_request")[-1]["request_id"]
    assert isinstance(request_id, int)
    assert run_session.answer(request_id, True) is True
    until(sub, "confirm_done")
    assert run_session.answer(request_id, False) is False
    until(sub, "end")
    assert answers == [True]


def test_confirm_timeout_gives_false() -> None:
    answers: list[bool] = []
    run_session, _ = session(confirming(answers), confirm_timeout=0.2)
    sub = run_session.subscribe()
    run_session.start(plan())
    request = until(sub, "confirm_request")[-1]
    done = until(sub, "confirm_done")[-1]
    assert done["request_id"] == request["request_id"]
    assert done["approved"] is False
    assert done["by"] == "timeout"
    until(sub, "end")
    assert answers == [False]


def test_two_confirms_get_different_request_ids() -> None:
    answers: list[bool] = []

    def twice(hooks: RunnerHooks) -> RunResult:
        for _ in range(2):
            answers.append(hooks.human.confirm(Click(point=Point(x=1, y=1)), "Region"))
        return result()

    run_session, _ = session(twice)
    sub = run_session.subscribe()
    run_session.start(plan())
    ids: list[int] = []
    for _ in range(2):
        request_id = until(sub, "confirm_request")[-1]["request_id"]
        assert isinstance(request_id, int)
        ids.append(request_id)
        assert run_session.answer(request_id, True) is True
    until(sub, "end")
    assert ids[0] != ids[1]
    assert answers == [True, True]


def test_web_human_gate_is_the_human_hook() -> None:
    run_session, factory = session()
    start_and_finish(run_session, plan())
    assert isinstance(factory.hooks[0].human, WebHumanGate)
