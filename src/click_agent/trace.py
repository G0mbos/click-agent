"""Lauf-Aufzeichnung: pro Schritt Bild und Entscheidung (docs/SPEC-TRAININGSDATEN.md, Abschnitt 6).

Gerüst: nur die Schnittstelle, die Logik folgt durch den developer.
"""

from __future__ import annotations

from pathlib import Path

from click_agent.core.protocols import Decider, Decision, DecisionContext


class TraceError(ValueError):
    """Der Ausgabeordner der Aufzeichnung ist nicht nutzbar (belegt, Datei, Bild existiert)."""


class TraceDecider:
    """Hüllt einen Decider und schreibt je Entscheidung `NNN.png` und eine Zeile `trace.jsonl`."""

    inner: Decider
    out_dir: Path

    def __init__(self, inner: Decider, out_dir: Path) -> None:
        raise NotImplementedError

    def decide(self, ctx: DecisionContext) -> Decision:
        raise NotImplementedError
