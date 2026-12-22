"""Claude-Adapter gibt `no_progress` ohne Sonderbehandlung weiter (docs/SPEC-ZYKLUS.md, 6).

Abweichende Ausgänge gehen schon heute als `<outcome>: <detail>` an Claude.
"""

from __future__ import annotations

from anthropic.types import Message
from claude_fakes import (
    context,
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


def _click(block_id: str) -> Message:
    return message([tool_use("left_click", {"coordinate": [10, 20]}, block_id=block_id)])


def test_no_progress_is_passed_on_as_outcome_and_detail() -> None:
    decider, client, _ = make_decider([_click("toolu_A"), _click("toolu_B")])
    first = decider.decide(context())
    detail = "Bildschirm wie vor 3 Schritten"
    decider.decide(context([step(1, first.action, StepOutcome.NO_PROGRESS, detail)]))
    last = messages_of(client.requests[1])[-1]
    assert last["role"] == "user"
    result = tool_results(last)[0]
    assert result["tool_use_id"] == "toolu_A"
    texts = texts_in(result_blocks(result))
    assert any(f"no_progress: {detail}" in t for t in texts), texts
