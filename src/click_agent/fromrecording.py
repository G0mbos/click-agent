"""Plan aus einer korrigierten Vorführung (`schritte.txt`) erzeugen (Baustein 20).

Spezifikation: docs/SPEC-TRAININGSDATEN.md. Die Schritte stammen vom Nutzer, darum trägt
der Plan `quelle: nutzer`. Fehlermeldungen nennen Zeilennummer bzw. „Schritt N“, nie
Inhalte aus Text-Schritten (könnten echte Werte sein).

Gerüst: nur Signaturen, die Logik folgt (Test-first).
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from click_agent.planfile import Placeholder, Plan, PlanCheck, PlanStep


class SchritteError(ValueError):
    """`schritte.txt` oder Vorlage ungültig; die Meldung nennt nie Inhalte aus Text-Schritten."""


class PlanSpeicherError(ValueError):
    """Plan nicht gespeichert: ungültiger Name, existiert bereits oder Plandatei unlesbar."""


class PlanVorlage(BaseModel):
    """Beschreibung, Platzhalter und Prüfungen für einen aufgezeichneten Plan (ohne Schritte)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    description: str
    placeholders: dict[str, Placeholder]
    checks: tuple[PlanCheck, ...] = ()


def parse_schritte(text: str) -> tuple[PlanStep, ...]:
    raise NotImplementedError


def load_vorlage(path: Path) -> PlanVorlage:
    raise NotImplementedError


def build_plan(steps: Sequence[PlanStep], vorlage: PlanVorlage) -> Plan:
    raise NotImplementedError


def save_recorded_plan(name: str, plan: Plan, plans_dir: Path) -> Path:
    raise NotImplementedError
