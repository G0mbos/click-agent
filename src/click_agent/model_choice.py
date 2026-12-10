"""Modellwahl für CLI und Demo-Oberfläche (Spezifikation: docs/SPEC-GUI-OWL-ADAPTER.md).

Neutrales Modul, damit `cli.py` und `ui/plan.py` sich nicht gegenseitig importieren.
"""

from __future__ import annotations

from typing import Literal

type ModelChoice = Literal["claude-haiku-5-5", "claude-sonnet-5-5", "gui-owl"]

DEFAULT_MODEL: ModelChoice = "claude-haiku-5-5"

MODEL_TITLES: dict[ModelChoice, str] = {
    "claude-haiku-5-5": "Claude Haiku 5.5",
    "claude-sonnet-5-5": "Claude Sonnet 5.5",
    "gui-owl": "GUI-Owl 1.5 (lokal)",
}

# Umgebungsvariable mit dem Key des Modells (Meldungen nennen nur den Namen, nie den Wert).
KEY_VARIABLES: dict[ModelChoice, str] = {
    "claude-haiku-5-5": "ANTHROPIC_API_KEY",
    "claude-sonnet-5-5": "ANTHROPIC_API_KEY",
    "gui-owl": "GUI_OWL_API_KEY",
}
