"""GUI-Owl-Adapter: Hinweis für genau einen Schritt (`DecisionContext.hint`).

Festgelegt im Auftrag „Hinweis an der richtigen Stelle“ (2026-12-17, nach GUI-Owls
hint-guided rejection sampling):
- Ist `ctx.hint` gesetzt, enthält die LETZTE user-Nachricht vor dem Bild einen Textteil exakt
  `Hint for this step: {hint}`: nach einer evtl. Note des letzten Schritts, direkt vor dem Bild.
  Steht die Instruction in der letzten Nachricht (kein Verlauf im Bildfenster), ist die
  Reihenfolge Instruction, Hinweis, Bild.
- Die Instruction bleibt `Instruction: {ctx.task.goal} {DATA_SENTENCE}`.
- Der Hinweis erscheint nicht in früheren Nachrichten, nicht in „Previous actions“ und nicht im
  gespeicherten Schrittverlauf: ein späterer Aufruf ohne Hinweis enthält ihn nirgends.
- Ohne Hinweis ist die Nachrichtenliste unverändert (abgedeckt durch die übrigen GUI-Owl-Tests;
  hier zusätzlich: mit Hinweis unterscheidet sich der Request nur um genau diesen Textteil).
"""

from __future__ import annotations

from gui_owl_fakes import (
    DATA_SENTENCE,
    GOAL,
    all_text,
    answer,
    context,
    make_decider,
    messages_of,
    parts_of,
    screen_2560,
    shot,
    step,
    step_lines,
)
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from openai.types.chat import ChatCompletion

from click_agent.core.protocols import DecisionContext, StepOutcome, StepRecord
from click_agent.deciders.gui_owl import GuiOwlConfig

HINT = "Click on the OK button."
HINT_PART = f"Hint for this step: {HINT}"


def _click(k: int) -> ChatCompletion:
    return answer(f"Click number {k}.", "left_click", coordinate=[10 * k, 10 * k])


def _final_request(
    done: int,
    *,
    hint: str | None,
    window: int = 5,
    last_outcome: tuple[StepOutcome, str] | None = None,
    goal: str = GOAL,
) -> dict[str, object]:
    """Führt `done` Schritte ohne Hinweis aus, dann einen Aufruf mit `hint`; liefert dessen Request.

    `last_outcome` legt Ergebnis und Detail des letzten Verlaufsschritts fest (sonst EXECUTED).
    """
    replies = [_click(k) for k in range(1, done + 2)]
    decider, client, _ = make_decider(replies, GuiOwlConfig(image_window=window))
    history: list[StepRecord] = []
    for k in range(1, done + 1):
        decision = decider.decide(context(history, screen=screen_2560(), image=shot(k), goal=goal))
        outcome, detail = (
            last_outcome if last_outcome is not None and k == done else (StepOutcome.EXECUTED, "")
        )
        history.append(step(k, decision.action, outcome, detail))
    ctx = context(history, screen=screen_2560(), image=shot(done + 1), goal=goal)
    decider.decide(ctx.model_copy(update={"hint": hint}))
    return client.requests[-1]


def _texts(message: dict[str, object]) -> list[str]:
    texts: list[str] = []
    for part in parts_of(message):
        if part.get("type") == "text":
            value = part["text"]
            assert isinstance(value, str)
            texts.append(value)
    return texts


def _kinds(message: dict[str, object]) -> list[object]:
    return [p.get("type") for p in parts_of(message)]


def _last_user(request: dict[str, object]) -> dict[str, object]:
    messages = messages_of(request)
    assert messages[-1]["role"] == "user"
    return messages[-1]


# --- Ohne Verlauf: Instruction, Hinweis, Bild ----------------------------------------------------


def test_hint_without_history_follows_instruction_and_precedes_image() -> None:
    last = _last_user(_final_request(0, hint=HINT))

    assert _kinds(last) == ["text", "text", "image_url"]
    texts = _texts(last)
    assert f"Instruction: {GOAL} {DATA_SENTENCE}" in texts[0]
    assert texts[1] == HINT_PART


def test_hint_does_not_replace_the_instruction_goal() -> None:
    request = _final_request(0, hint=HINT, goal="Buche den Beleg K-1.")

    text = all_text(request)
    assert f"Instruction: Buche den Beleg K-1. {DATA_SENTENCE}" in text
    assert f"Instruction: {HINT}" not in text


def test_hint_with_window_one_and_history_comes_after_instruction() -> None:
    """Bildfenster 1: Die Instruction steht trotz Verlauf in der letzten Nachricht."""
    last = _last_user(_final_request(2, hint=HINT, window=1))

    assert _kinds(last) == ["text", "text", "image_url"]
    texts = _texts(last)
    assert texts[0].startswith("Please generate the next move")
    assert texts[1] == HINT_PART


# --- Mit Verlauf: Hinweis vor dem Bild, nach einer Note ------------------------------------------


def test_hint_with_history_is_the_only_text_before_the_image() -> None:
    last = _last_user(_final_request(2, hint=HINT))

    assert _kinds(last) == ["text", "image_url"]
    assert _texts(last) == [HINT_PART]


def test_hint_comes_after_the_note_of_the_last_step() -> None:
    last = _last_user(
        _final_request(2, hint=HINT, last_outcome=(StepOutcome.DENIED, "nicht erlaubt"))
    )

    assert _kinds(last) == ["text", "text", "image_url"]
    assert _texts(last) == ["(not executed: nicht erlaubt)", HINT_PART]


def test_hint_comes_after_answer_from_the_user() -> None:
    last = _last_user(
        _final_request(1, hint=HINT, last_outcome=(StepOutcome.HUMAN_ANSWER, "Konto 4910"))
    )

    assert _texts(last) == ["Answer from the user: Konto 4910", HINT_PART]
    assert _kinds(last)[-1] == "image_url"


def test_request_with_hint_differs_only_by_the_hint_part() -> None:
    """Gleicher Verlauf: Alle Nachrichten außer der letzten sind identisch, dort kommt nur der
    Hinweis direkt vor dem Bild hinzu."""
    with_hint = messages_of(_final_request(3, hint=HINT))
    without = messages_of(_final_request(3, hint=None))

    assert with_hint[:-1] == without[:-1]
    parts_with = parts_of(with_hint[-1])
    parts_without = parts_of(without[-1])
    assert parts_with[:-2] == parts_without[:-1]
    assert parts_with[-2] == {"type": "text", "text": HINT_PART}
    assert parts_with[-1] == parts_without[-1]


def test_hint_is_not_in_earlier_messages_or_previous_actions() -> None:
    request = _final_request(6, hint=HINT, window=3)
    messages = messages_of(request)

    for message in messages[:-1]:
        assert HINT not in "\n".join(_texts(message))
    assert all(HINT not in line for line in step_lines(request))
    assert sum(HINT_PART in t for m in messages for t in _texts(m)) == 1


# --- Nicht im gespeicherten Verlauf --------------------------------------------------------------


def test_later_call_without_hint_contains_no_earlier_hint() -> None:
    decider, client, _ = make_decider([_click(k) for k in range(1, 8)], GuiOwlConfig())
    history: list[StepRecord] = []
    for k in range(1, 7):
        ctx = context(history, screen=screen_2560(), image=shot(k))
        hint = f"Schritt-Hinweis-{k}-XYZ" if k <= 3 else None
        decision = decider.decide(ctx.model_copy(update={"hint": hint}))
        history.append(step(k, decision.action, StepOutcome.EXECUTED))

    for index in range(3, 6):
        text = all_text(client.requests[index])
        assert "Hint for this step" not in text
        assert "XYZ" not in text


def test_hint_of_previous_step_is_not_carried_into_next_hinted_request() -> None:
    decider, client, _ = make_decider([_click(1), _click(2)], GuiOwlConfig())
    first = context((), screen=screen_2560(), image=shot(1))
    decision = decider.decide(first.model_copy(update={"hint": "ERSTER-HINWEIS"}))
    history = [step(1, decision.action, StepOutcome.EXECUTED)]
    second = context(history, screen=screen_2560(), image=shot(2))
    decider.decide(second.model_copy(update={"hint": "ZWEITER-HINWEIS"}))

    text = all_text(client.requests[1])
    assert "ERSTER-HINWEIS" not in text
    assert text.count("Hint for this step: ") == 1
    assert "Hint for this step: ZWEITER-HINWEIS" in text


# --- Property ------------------------------------------------------------------------------------


@settings(max_examples=40, suppress_health_check=[HealthCheck.too_slow])
@given(
    hint=st.text(alphabet=st.characters(exclude_categories=["Cs"]), min_size=1, max_size=80),
    done=st.integers(min_value=0, max_value=5),
)
def test_last_user_message_always_ends_with_exact_hint_then_image(hint: str, done: int) -> None:
    last = _last_user(_final_request(done, hint=hint))

    parts = parts_of(last)
    assert parts[-1]["type"] == "image_url"
    assert parts[-2] == {"type": "text", "text": f"Hint for this step: {hint}"}


def test_default_context_has_no_hint() -> None:
    ctx: DecisionContext = context()

    assert ctx.hint is None
