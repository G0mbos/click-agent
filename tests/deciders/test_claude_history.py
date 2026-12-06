"""Gesprächsverlauf (docs/SPEC-CLAUDE-ADAPTER.md, Abschnitt 6, Garantien 3, 4 und 5).

Requests werden normalisiert verglichen (`plain`: Pydantic → dict, `None`-Felder weg), damit es
keine Rolle spielt, ob der Adapter SDK-Objekte oder dicts in den Verlauf legt.
"""

from __future__ import annotations

import pytest
from anthropic.types import Message
from claude_fakes import (
    FAKE_PNG,
    blocks_of,
    context,
    images_in,
    make_decider,
    message,
    messages_of,
    plain,
    redacted,
    result_blocks,
    step,
    text,
    texts_in,
    thinking,
    tool_results,
    tool_use,
)

from click_agent.core.protocols import DecisionError, StepOutcome
from click_agent.domain.actions import Click, Finish, Point


def _click(block_id: str = "toolu_01", x: int = 10, y: int = 20) -> Message:
    return message([tool_use("left_click", {"coordinate": [x, y]}, block_id=block_id)])


def _strip_top_cache_control(request: dict[str, object]) -> dict[str, object]:
    return {k: v for k, v in request.items() if k not in ("cache_control", "messages")}


def _assert_prefix(earlier: dict[str, object], later: dict[str, object]) -> None:
    assert _strip_top_cache_control(earlier) == _strip_top_cache_control(later)
    old = messages_of(earlier)
    new = messages_of(later)
    assert len(new) > len(old)
    assert new[: len(old)] == old


# --- tool_result nach Ausgang des Schritts --------------------------------------------------


def test_executed_step_is_answered_with_new_image_without_error() -> None:
    decider, client, _ = make_decider([_click("toolu_A"), _click("toolu_B")])
    first = decider.decide(context())
    decider.decide(context([step(1, first.action, StepOutcome.EXECUTED)]))
    last = messages_of(client.requests[1])[-1]
    assert last["role"] == "user"
    results = tool_results(last)
    assert len(results) == 1
    result = results[0]
    assert result["tool_use_id"] == "toolu_A"
    assert result["toolset_name"] == "computer"
    assert result.get("is_error", False) is False
    assert images_in(result_blocks(result)) == [FAKE_PNG]


@pytest.mark.parametrize(
    "outcome",
    [
        StepOutcome.DENIED,
        StepOutcome.REJECTED,
        StepOutcome.EXECUTION_ERROR,
        StepOutcome.DECISION_ERROR,
    ],
)
def test_failed_step_is_answered_with_error_detail_then_image(outcome: StepOutcome) -> None:
    decider, client, _ = make_decider([_click("toolu_A"), _click("toolu_B")])
    first = decider.decide(context())
    detail = "Grund-4711: Aktion nicht erlaubt"
    decider.decide(context([step(1, first.action, outcome, detail)]))
    result = tool_results(messages_of(client.requests[1])[-1])[0]
    assert result["tool_use_id"] == "toolu_A"
    assert result["toolset_name"] == "computer"
    assert result["is_error"] is True
    blocks = result_blocks(result)
    assert blocks[0]["type"] == "text"
    assert detail in str(blocks[0]["text"])
    assert images_in(blocks[1:]) == [FAKE_PNG]


@pytest.mark.parametrize(
    "outcome",
    [
        StepOutcome.DENIED,
        StepOutcome.REJECTED,
        StepOutcome.EXECUTION_ERROR,
        StepOutcome.DECISION_ERROR,
    ],
)
def test_failed_step_with_empty_detail_has_no_dangling_separator(outcome: StepOutcome) -> None:
    """Leeres `detail`: Fehler und Bild bleiben, aber kein leerer Anhang wie „…: “.

    Der Wortlaut ist nicht vorgegeben. Geprüft wird nur, dass kein Textblock leer ist (die API
    lehnt leere Textblöcke ab) und keiner mit einem Doppelpunkt ohne Inhalt endet.
    """
    decider, client, _ = make_decider([_click("toolu_A"), _click("toolu_B")])
    first = decider.decide(context())
    decider.decide(context([step(1, first.action, outcome, "")]))
    result = tool_results(messages_of(client.requests[1])[-1])[0]
    assert result["tool_use_id"] == "toolu_A"
    assert result["is_error"] is True
    blocks = result_blocks(result)
    assert images_in(blocks) == [FAKE_PNG]
    for block_text in texts_in(blocks):
        assert block_text.strip() != ""
        assert not block_text.rstrip().endswith(":")


def test_goal_not_met_answers_finish_tool_without_toolset_name() -> None:
    decider, client, _ = make_decider(
        [
            message(
                [tool_use("finish", {"status": "success", "reason": "fertig"}, block_id="toolu_F")]
            ),
            _click("toolu_B"),
        ]
    )
    first = decider.decide(context())
    assert first.action == Finish(claimed="success", reason="fertig")
    detail = "Ziel-9: Datei ist nicht offen"
    decider.decide(context([step(1, first.action, StepOutcome.GOAL_NOT_MET, detail)]))
    result = tool_results(messages_of(client.requests[1])[-1])[0]
    assert result["tool_use_id"] == "toolu_F"
    assert "toolset_name" not in result, "eigene Tools sind keine Toolset-Member"
    assert result["is_error"] is True
    blocks = result_blocks(result)
    assert detail in str(blocks[0]["text"])
    assert images_in(blocks[1:]) == [FAKE_PNG]


def test_mapping_error_detail_reaches_claude_in_next_request() -> None:
    decider, client, _ = make_decider([_click("toolu_A", x=5000), _click("toolu_B")])
    with pytest.raises(DecisionError):
        decider.decide(context())
    detail = "Koordinate-außerhalb-123"
    decider.decide(context([step(1, None, StepOutcome.DECISION_ERROR, detail)]))
    result = tool_results(messages_of(client.requests[1])[-1])[0]
    assert result["tool_use_id"] == "toolu_A"
    assert result["is_error"] is True
    assert detail in str(result_blocks(result)[0]["text"])


def test_second_tool_use_in_batch_is_answered_as_not_executed() -> None:
    decider, client, _ = make_decider(
        [
            message(
                [
                    tool_use("left_click", {"coordinate": [10, 20]}, block_id="toolu_1"),
                    tool_use("type", {"text": "abc"}, block_id="toolu_2"),
                    tool_use("finish", {"status": "success", "reason": "x"}, block_id="toolu_3"),
                ]
            ),
            _click("toolu_B"),
        ]
    )
    first = decider.decide(context())
    decider.decide(context([step(1, first.action, StepOutcome.EXECUTED)]))
    results = tool_results(messages_of(client.requests[1])[-1])
    assert [r["tool_use_id"] for r in results] == ["toolu_1", "toolu_2", "toolu_3"]
    assert results[0].get("is_error", False) is False
    for later in results[1:]:
        assert later["is_error"] is True
        assert any("Not executed" in t for t in texts_in(result_blocks(later)))
    assert results[1]["toolset_name"] == "computer"
    assert "toolset_name" not in results[2]


def test_screenshot_tool_use_is_answered_with_image_in_same_decide() -> None:
    decider, client, _ = make_decider(
        [message([tool_use("screenshot", {}, block_id="toolu_S")]), _click("toolu_C")]
    )
    decider.decide(context())
    second = client.requests[1]
    _assert_prefix(client.requests[0], second)
    result = tool_results(messages_of(second)[-1])[0]
    assert result["tool_use_id"] == "toolu_S"
    assert result["toolset_name"] == "computer"
    assert result.get("is_error", False) is False
    assert images_in(result_blocks(result)) == [FAKE_PNG]


# --- Keine offenen tool_use ------------------------------------------------------------------


@pytest.mark.parametrize(
    "content",
    [[], [text("")], [text("   ")], [text("\n\t")], [text(" "), text("")]],
    ids=["ohne-bloecke", "leerer-text", "leerzeichen", "umbruch-tab", "mehrere-leer"],
)
def test_after_empty_answer_next_message_has_hint_and_image(
    content: list[dict[str, object]],
) -> None:
    """Spezifikation 12.2: leere Antwort kommt nicht in den Verlauf, dafür Hinweis und Bild."""
    decider, client, _ = make_decider([message(content, stop_reason="end_turn"), _click("t_B")])
    with pytest.raises(DecisionError):
        decider.decide(context())
    decider.decide(context([step(1, None, StepOutcome.DECISION_ERROR, "leere Antwort")]))
    assert len(client.requests) == 2
    first, second = client.requests
    _assert_prefix(first, second)
    added = messages_of(second)[len(messages_of(first)) :]
    assert all(m["role"] == "user" for m in added), "leere Antwort darf nicht in den Verlauf"
    for m in messages_of(second):
        if m["role"] == "assistant":
            assert any(
                b.get("type") != "text" or str(b.get("text", "")).strip() for b in blocks_of(m)
            ), "Assistant-Nachricht mit leerem Inhalt im Verlauf"
    last = messages_of(second)[-1]
    assert last["role"] == "user"
    blocks = blocks_of(last)
    assert not tool_results(last)
    assert any(t.strip() for t in texts_in(blocks)), "Hinweistext fehlt"
    assert images_in(blocks) == [FAKE_PNG]


# --- Verlauf: anhängen, nie ändern (Garantien 4 und 5) --------------------------------------


def test_requests_grow_as_prefix_over_several_steps() -> None:
    decider, client, _ = make_decider(
        [_click("toolu_1"), message([thinking(), text("Gleich."), _tu("toolu_2")]), _click("t3")]
    )
    a1 = decider.decide(context()).action
    a2 = decider.decide(context([step(1, a1, StepOutcome.EXECUTED)])).action
    decider.decide(
        context([step(1, a1, StepOutcome.EXECUTED), step(2, a2, StepOutcome.DENIED, "nein")])
    )
    r1, r2, r3 = client.requests
    _assert_prefix(r1, r2)
    _assert_prefix(r2, r3)


def _tu(block_id: str) -> dict[str, object]:
    return tool_use("type", {"text": "hallo"}, block_id=block_id)


def test_answer_blocks_including_thinking_return_unchanged() -> None:
    answer = message(
        [
            thinking("Ich sehe den Dialog.", signature="sig-XYZ-987"),
            redacted("geschwärzt-ABC"),
            text("Ich klicke auf OK."),
            tool_use("left_click", {"coordinate": [10, 20]}, block_id="toolu_T"),
        ]
    )
    decider, client, _ = make_decider([answer, _click("toolu_B")])
    first = decider.decide(context())
    decider.decide(context([step(1, first.action, StepOutcome.EXECUTED)]))
    previous = messages_of(client.requests[0])
    messages = messages_of(client.requests[1])
    assistant = messages[len(previous)]
    assert assistant["role"] == "assistant"
    assert blocks_of(assistant) == plain(answer.content)


def test_empty_history_starts_new_conversation() -> None:
    decider, client, _ = make_decider([_click("toolu_1"), _click("toolu_2"), _click("toolu_3")])
    a1 = decider.decide(context()).action
    decider.decide(context([step(1, a1, StepOutcome.EXECUTED)]))
    decider.decide(context())
    third = messages_of(client.requests[2])
    assert len(third) == 1
    assert third[0]["role"] == "user"
    assert messages_of(client.requests[0]) == third


def test_decision_keeps_display_coordinates_after_history() -> None:
    decider, _, _ = make_decider([_click("toolu_1"), _click("toolu_2", x=30, y=40)])
    a1 = decider.decide(context()).action
    a2 = decider.decide(context([step(1, a1, StepOutcome.EXECUTED)])).action
    assert a2 == Click(point=Point(x=61, y=81))
