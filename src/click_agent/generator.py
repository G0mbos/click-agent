"""Generator für Trainingsaufgaben `barbuchung` (Spezifikation: docs/SPEC-TRAININGSDATEN.md, 6/7).

Gerüst: nur Schnittstelle, die Logik folgt durch den developer.
"""

from __future__ import annotations

import random
from collections.abc import Sequence
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

type Split = Literal["training", "messung-a", "messung-b", "messung-d"]


class GeneratorError(ValueError):
    """Eingaben für den Generator ungültig oder Ausgabeordner nicht leer."""


class Auftraege(BaseModel):
    """Aufgabentexte mit den Platzhaltern {datum} {beleg} {text} {gegenkonto} {betrag}."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    quelle: Literal["nutzer"]
    training: tuple[str, ...] = Field(min_length=1)
    zurueckgehalten: tuple[str, ...] = Field(min_length=1)


class Konto(BaseModel):
    """Gegenkonto aus der Konten-CSV; `zurueckgehalten` = nur für Messung B."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    code: str
    text: str
    zurueckgehalten: bool


def load_auftraege(path: Path) -> Auftraege:
    raise NotImplementedError


def load_konten(path: Path) -> tuple[Konto, ...]:
    raise NotImplementedError


def erzeuge_werte(rng: random.Random, konten: Sequence[Konto], split: Split) -> dict[str, str]:
    raise NotImplementedError


def erzeuge(
    *,
    aufgabe: Path,
    auftraege: Path,
    konten: Path,
    split: Split,
    anzahl: int,
    seed: int,
    out: Path,
) -> list[str]:
    raise NotImplementedError
