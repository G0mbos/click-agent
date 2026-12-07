"""Zusammenspiel `ClaudeDecider` mit `run` (docs/SPEC-CLAUDE-ADAPTER.md, Abschnitte 1, 8, 10).

Fake-Client und kleine Fakes für Umgebung, Bestätigung, Zielprüfung, Uhr und Recorder.
"""

from __future__ import annotations

import anthropic
import httpx2
from anthropic.types import Message
from claude_fakes import (
    API_URL,
    ApprovingGate,
    FakeImageScaler,
    FakeMessagesClient,
    FixedGoalCheck,
    ListRecorder,
    SimpleEnvironment,
    TickingClock,
    big_screen,
    make_task,
    message,
    messages_of,
    sdk_usage,
    sonnet_cost,
    tool_results,
    tool_use,
)

from click_agent.core.runner import EndCause, RunnerDeps, RunResult, run
from click_agent.core.state_machine import RunState
from click_agent.deciders.claude import ClaudeConfig, ClaudeDecider
from click_agent.domain.actions import Click, Point


def _overloaded() -> Exception:
    response = httpx2.Response(529, request=httpx2.Request("POST", API_URL))
    return anthropic.OverloadedError("Error code: 529", response=response, body=None)


def _unauthorized() -> Exception:
    response = httpx2.Response(401, request=httpx2.Request("POST", API_URL))
    return anthropic.AuthenticationError("Error code: 401", response=response, body=None)


def _run(
    replies: list[Message | Exception], goal_met: bool = True
) -> tuple[RunResult, FakeMessagesClient, SimpleEnvironment]:
    client = FakeMessagesClient(replies)
    environment = SimpleEnvironment(big_screen())
    deps = RunnerDeps(
        decider=ClaudeDecider(ClaudeConfig(), client, FakeImageScaler()),
        environment=environment,
        human=ApprovingGate(),
        goal_check=FixedGoalCheck(goal_met),
        recorder=ListRecorder(),
        clock=TickingClock(),
    )
    return run(make_task(), deps), client, environment


def test_run_with_claude_decider_reaches_success() -> None:
    result, client, environment = _run(
        [
            message(
                [tool_use("left_click", {"coordinate": [10, 20]}, block_id="toolu_R1")],
                usage=sdk_usage(1000, 100),
            ),
            message(
                [
                    tool_use(
                        "finish", {"status": "success", "reason": "erledigt"}, block_id="toolu_R2"
                    )
                ],
                usage=sdk_usage(2000, 200),
            ),
        ]
    )
    assert result.state == RunState.ERFOLG
    assert result.cause == EndCause.GOAL_MET
    assert environment.executed == [Click(point=Point(x=21, y=41))]
    assert len(client.requests) == 2
    answered = tool_results(messages_of(client.requests[1])[-1])
    assert [r["tool_use_id"] for r in answered] == ["toolu_R1"]
    assert answered[0].get("is_error", False) is False
    assert result.usage.cost_usd == sonnet_cost(3000, 300)
    assert result.usage.input_tokens == 3000
    assert result.usage.output_tokens == 300


def test_three_overloaded_errors_end_run_with_too_many_faults() -> None:
    result, client, environment = _run([_overloaded(), _overloaded(), _overloaded()])
    assert result.cause == EndCause.TOO_MANY_FAULTS
    assert result.state == RunState.FEHLGESCHLAGEN
    assert len(client.requests) == 3
    assert environment.executed == []


def test_fatal_error_ends_run_as_crash() -> None:
    result, client, environment = _run([_unauthorized()])
    assert result.cause == EndCause.CRASH
    assert result.state == RunState.FEHLGESCHLAGEN
    assert len(client.requests) == 1
    assert environment.executed == []


def test_context_window_exceeded_ends_run_as_crash() -> None:
    result, client, _ = _run(
        [message([], stop_reason="model_context_window_exceeded")],
    )
    assert len(client.requests) == 1, "CRASH muss aus der Antwort kommen, nicht vorher"
    assert result.cause == EndCause.CRASH
    assert result.state == RunState.FEHLGESCHLAGEN


def test_text_only_answer_ends_run_needing_input_not_success() -> None:
    result, _, environment = _run(
        [message([{"type": "text", "text": "Alles erledigt!"}], stop_reason="end_turn")]
    )
    assert result.state == RunState.BRAUCHT_INPUT
    assert result.question == "Alles erledigt!"
    assert environment.executed == []
