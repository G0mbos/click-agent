"""Rückmeldung `no_progress` an GUI-Owl (docs/SPEC-ZYKLUS.md, Abschnitt 6).

Fester englischer Text mit `k` in der `Step N:`-Zeile, wie heute bei `goal_not_met`:
„(no progress? the screen looks the same as k steps ago; if those steps had no effect, try a
different way)“ (Entscheidung 2026-12-13). Geprüft werden Schlüsselteile und die Zahl `k`,
nicht der ganze Wortlaut.

`k` kommt aus `StepRecord.cycle_steps` (Entscheidung 2026-12-11), nicht aus dem deutschen
Freitext `detail`. Deshalb enthält `detail` hier keine Zahl.
"""

from __future__ import annotations

import pytest
from gui_owl_fakes import (
    FakeChatClient,
    answer,
    context,
    make_decider,
    messages_of,
    parts_of,
    screen_2560,
    shot,
    step,
    step_lines,
    user_text,
)

from click_agent.core.protocols import StepOutcome, StepRecord
from click_agent.deciders.gui_owl import GuiOwlConfig

# Deutscher Freitext aus dem Laufkern, bewusst ohne Zahl: k steht nur in `cycle_steps`.
DETAIL = "Kein Fortschritt: Bildschirm wie vor einigen Schritten"


def _run(
    steps: int, *, window: int, no_progress_step: int, k: int, detail: str = DETAIL
) -> FakeChatClient:
    """Schritt `no_progress_step` endet mit `no_progress`, alle anderen mit `executed`."""
    replies = [
        answer(f"Click number {n}.", "left_click", coordinate=[10 * n, 10 * n])
        for n in range(1, steps + 1)
    ]
    decider, client, _ = make_decider(replies, GuiOwlConfig(image_window=window))
    history: list[StepRecord] = []
    for n in range(1, steps + 1):
        decision = decider.decide(context(history, screen=screen_2560(), image=shot(n)))
        if n == no_progress_step:
            history.append(
                StepRecord(
                    step=n,
                    action=decision.action,
                    outcome=StepOutcome.NO_PROGRESS,
                    detail=detail,
                    cycle_steps=k,
                )
            )
        else:
            history.append(step(n, decision.action, StepOutcome.EXECUTED, ""))
    return client


def _assert_note(text: str, k: int) -> None:
    assert "no progress" in text, text
    assert f"{k} steps ago" in text, text
    assert "different way" in text, text


@pytest.mark.parametrize("k", [2, 3, 8])
def test_no_progress_step_line_carries_english_note_with_k(k: int) -> None:
    client = _run(3, window=1, no_progress_step=1, k=k)
    lines = step_lines(client.requests[2])
    assert lines[0].startswith("Step 1:")
    assert "Click number 1." in lines[0]
    _assert_note(lines[0], k)
    assert lines[1].startswith("Step 2:")
    assert "no progress" not in lines[1]


@pytest.mark.parametrize("k", [2, 5])
def test_no_progress_is_noted_before_next_image(k: int) -> None:
    # Wie bei goal_not_met: Die Notiz zum vorigen Schritt steht vor dem aktuellen Bild.
    client = _run(2, window=5, no_progress_step=1, k=k)
    parts = parts_of(messages_of(client.requests[1])[-1])
    note_indices = [
        i for i, p in enumerate(parts) if p["type"] == "text" and f"{k} steps ago" in str(p["text"])
    ]
    assert note_indices, "Notiz mit k fehlt in der letzten Nutzernachricht"
    _assert_note(str(parts[note_indices[0]]["text"]), k)
    assert note_indices[0] < [p["type"] for p in parts].index("image_url")


@pytest.mark.parametrize("window", [1, 5])
def test_no_progress_note_is_english_and_not_marked_as_not_executed(window: int) -> None:
    # Die Aktion wurde ausgeführt; das deutsche detail geht nicht an GUI-Owl.
    client = _run(3, window=window, no_progress_step=2, k=4)
    text = user_text(client.requests[2])
    assert "4 steps ago" in text
    assert DETAIL not in text
    assert "Fortschritt" not in text
    assert "not executed" not in text


def test_k_comes_from_cycle_steps_not_from_detail() -> None:
    # Eine Zahl im Freitext darf nicht als k gelesen werden.
    client = _run(2, window=1, no_progress_step=1, k=3, detail="Bildschirm wie vor 7 Schritten")
    line = step_lines(client.requests[1])[0]
    _assert_note(line, 3)
    assert "7 steps ago" not in line
