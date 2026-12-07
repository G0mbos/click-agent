"""Antwort des Menschen im Verlauf (Spezifikation: docs/SPEC-RUECKFRAGE.md, Abschnitt 1).

Ein `StepRecord` mit `HUMAN_ANSWER` wird zum `tool_result` für das `ask_human`-`tool_use`,
Text `Antwort des Menschen: <Antwort>`, ohne Bild im Ergebnis.
"""

from __future__ import annotations

from claude_fakes import (
    FAKE_PNG,
    blocks_of,
    context,
    images_in,
    make_decider,
    message,
    messages_of,
    result_blocks,
    step,
    texts_in,
    tool_results,
    tool_use,
)

from click_agent.core.protocols import StepOutcome
from click_agent.domain.actions import RequestInput


def test_human_answer_becomes_tool_result_of_ask_human() -> None:
    ask = message([tool_use("ask_human", {"question": "Welches Konto?"}, block_id="toolu_Q")])
    then = message([tool_use("left_click", {"coordinate": [10, 20]}, block_id="toolu_B")])
    decider, client, _ = make_decider([ask, then])
    first = decider.decide(context())
    assert first.action == RequestInput(question="Welches Konto?")

    decider.decide(context([step(1, first.action, StepOutcome.HUMAN_ANSWER, "Konto 42")]))

    last = messages_of(client.requests[1])[-1]
    assert last["role"] == "user"
    results = tool_results(last)
    assert len(results) == 1
    result = results[0]
    assert result["tool_use_id"] == "toolu_Q"
    assert result.get("is_error", False) is False
    blocks = result_blocks(result)
    assert images_in(blocks) == [], "kein Bild im tool_result"
    assert texts_in(blocks) == ["Antwort des Menschen: Konto 42"]
    # Die nächste Beobachtung kommt wie üblich mit: genau ein Bild in dieser Nachricht.
    assert images_in(blocks_of(last)) == [FAKE_PNG]
