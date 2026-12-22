"""Buchungstext angleichen (docs/SPEC-PLANER.md, Abschnitt 16)."""

from __future__ import annotations

from collections.abc import Sequence

from click_agent.core.protocols import Decider, Decision, DecisionContext
from click_agent.domain.actions import TypeText

_NOTE = "(Text an Vorgabe angeglichen)"


def _same(left: str, right: str) -> bool:
    """Gleich bis auf Groß-/Kleinschreibung, Zeichen für Zeichen („SS“ passt nicht zu „ß“)."""
    return len(left) == len(right) and all(
        a.lower() == b.lower() for a, b in zip(left, right, strict=True)
    )


def _letters_end(text: str, start: int) -> int:
    end = start
    while end < len(text) and text[end].isalpha():
        end += 1
    return end


def _own_word(text: str, start: int, end: int) -> bool:
    return (start == 0 or text[start - 1].isspace()) and (end == len(text) or text[end].isspace())


def _matches(typed: str, value: str) -> bool:
    """Ein Durchlauf ohne Zurücksetzen (kein Regex), damit die Laufzeit linear bleibt."""
    i = j = 0
    while i < len(value):
        if value[i].isalpha() and (i == 0 or not value[i - 1].isalpha()):
            end = _letters_end(value, i)
            if value.startswith(".", end):
                if (
                    _same(value[i:end], "u")
                    and _own_word(value, i, end + 1)
                    and _same(typed[j : j + 3], "und")
                ):
                    i, j = end + 1, j + 3
                    continue
                length = end - i
                typed_end = _letters_end(typed, j)
                if (
                    length >= 3
                    and typed_end - j > length
                    and _same(typed[j : j + length], value[i:end])
                    and not typed.startswith(".", typed_end)
                ):
                    i, j = end + 1, typed_end
                    continue
        if j >= len(typed) or not _same(typed[j], value[i]):
            return False
        i, j = i + 1, j + 1
    return j == len(typed)


def align_text(typed: str, expected: Sequence[str]) -> str:
    """Erster Wert aus `expected`, zu dem `typed` als Ganzes passt, sonst `typed`.

    Ein exakter Treffer geht vor, damit ein schon richtiger Text nie ersetzt wird.
    """
    if typed in expected:
        return typed
    return next((value for value in expected if _matches(typed, value)), typed)


class AlignDecider:
    """Umhüllt einen `Decider` und gleicht getippten Text an die erwarteten Werte an."""

    def __init__(self, inner: Decider, expected: Sequence[str]) -> None:
        self._inner = inner
        self._expected = tuple(expected)

    def decide(self, ctx: DecisionContext) -> Decision:
        decision = self._inner.decide(ctx)
        action = decision.action
        if not isinstance(action, TypeText):
            return decision
        text = align_text(action.text, self._expected)
        if text == action.text:
            return decision
        return decision.model_copy(
            update={
                "action": action.model_copy(update={"text": text}),
                "rationale": f"{decision.rationale} {_NOTE}".strip(),
            }
        )
