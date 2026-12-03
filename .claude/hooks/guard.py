"""PreToolUse-Hook für Claude Code: erzwingt die Regeln G1-G3, T1, D1, D2 und C1.

Spezifikation: docs/HARNESS-REGELN.md, Abschnitt "Spezifikation .claude/hooks/guard.py".
Nur Python-Standardbibliothek.
"""

from __future__ import annotations

import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Literal


@dataclass(frozen=True)
class Decision:
    """Entscheidung des Guards für einen Tool-Aufruf."""

    action: Literal["allow", "deny", "ask"]
    rule: str | None
    reason: str


def decide(
    payload: Mapping[str, object], *, project_dir: Path, current_branch: str | None
) -> Decision:
    """Bewertet einen PreToolUse-Payload; reine Funktion ohne Seiteneffekte."""
    raise NotImplementedError


def main() -> int:
    """Liest den Hook-Payload von stdin, gibt die Entscheidung aus und liefert den Exit-Code."""
    raise NotImplementedError


if __name__ == "__main__":
    sys.exit(main())
