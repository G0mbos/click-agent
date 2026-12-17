"""Export der Lauf-Aufzeichnungen ins ms-swift-Trainingsformat (docs/SPEC-TRAININGSDATEN.md, 6).

Gerüst (test-first): nur die öffentliche Schnittstelle, noch keine Logik.
"""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, ConfigDict


class ExportError(ValueError):
    """Eingabeordner fehlen oder sind ungültig, oder der Ausgabeordner ist nicht leer."""


class ExportReport(BaseModel):
    """Ergebnis des Exports: verwendete Läufe (sortiert), verworfene mit Grund, Anzahl Beispiele."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    verwendet: list[str]
    verworfen: dict[str, str]
    beispiele: int


def export_runs(laeufe: Path, aufgaben: Path, plaene: Path, out: Path) -> ExportReport:
    """Schreibt `train.jsonl`, `images/<id>/NNN.png` und `bericht.json` nach `out`."""
    raise NotImplementedError
