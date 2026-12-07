"""`WebHumanGate.ask` über die Sitzung (Spezifikation: docs/SPEC-RUECKFRAGE.md, Abschnitt 1).

Gleiche Timeout-, Stopp- und Einmal-Logik wie `confirm`. Ereignisse `input_request`
(`request_id`, `question`) und `input_done` (`request_id`, `answered`).
"""

from __future__ import annotations

from ui_fakes import Script, plan, result, session, until

from click_agent.core.runner import RunResult
from click_agent.ui.session import RunnerHooks

QUESTION = "Welches Konto?"


def asking(answers: list[str | None]) -> Script:
    """Fragt einmal beim Menschen nach; die Antwort landet in `answers`."""

    def script(hooks: RunnerHooks) -> RunResult:
        answers.append(hooks.human.ask(QUESTION))
        return result()

    return script


def test_answer_text_resolves_ask_once() -> None:
    answers: list[str | None] = []
    run_session, _ = session(asking(answers))
    sub = run_session.subscribe()
    run_session.start(plan())
    request = until(sub, "input_request")[-1]
    request_id = request["request_id"]
    assert isinstance(request_id, int)
    assert request["question"] == QUESTION
    assert run_session.answer_text(request_id + 1, "falsch") is False
    assert run_session.answer_text(request_id, "Konto 42") is True
    done = until(sub, "input_done")[-1]
    assert done["request_id"] == request_id
    assert done["answered"] is True
    until(sub, "end")
    assert answers == ["Konto 42"]
    assert run_session.answer_text(request_id, "noch mal") is False


def test_ask_timeout_gives_none() -> None:
    answers: list[str | None] = []
    run_session, _ = session(asking(answers), confirm_timeout=0.2)
    sub = run_session.subscribe()
    run_session.start(plan())
    request = until(sub, "input_request")[-1]
    done = until(sub, "input_done")[-1]
    assert done["request_id"] == request["request_id"]
    assert done["answered"] is False
    until(sub, "end")
    assert answers == [None]


def test_stop_resolves_waiting_ask_with_none() -> None:
    answers: list[str | None] = []
    run_session, _ = session(asking(answers))
    sub = run_session.subscribe()
    run_session.start(plan())
    request = until(sub, "input_request")[-1]
    run_session.stop()
    done = until(sub, "input_done")[-1]
    assert done["request_id"] == request["request_id"]
    assert done["answered"] is False
    until(sub, "end")
    assert answers == [None]
