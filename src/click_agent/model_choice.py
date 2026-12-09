"""Modellwahl für CLI und Demo-Oberfläche (Spezifikation: docs/SPEC-GUI-OWL-ADAPTER.md).

Neutrales Modul, damit `cli.py` und `ui/plan.py` sich nicht gegenseitig importieren.
"""

from __future__ import annotations

from typing import Literal

type ModelChoice = Literal["claude-haiku-5-5", "claude-sonnet-5-5", "gui-owl"]
