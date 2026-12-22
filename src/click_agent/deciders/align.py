"""Buchungstext angleichen (docs/SPEC-PLANER.md, Abschnitt 16)."""

from __future__ import annotations

from collections.abc import Sequence

from click_agent.core.protocols import Decider, Decision, DecisionContext


def align_text(typed: str, expected: Sequence[str]) -> str:
    """Erster Wert aus `expected`, zu dem `typed` als Ganzes passt, sonst `typed`."""
    raise NotImplementedError


class AlignDecider:
    """Umhüllt einen `Decider` und gleicht getippten Text an die erwarteten Werte an."""

    def __init__(self, inner: Decider, expected: Sequence[str]) -> None:
        self._inner = inner
        self._expected = tuple(expected)

    def decide(self, ctx: DecisionContext) -> Decision:
        raise NotImplementedError
