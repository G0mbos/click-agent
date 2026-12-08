"""Prüft Form der versionierten Doku (Regel R2).

Spezifikation: docs/HARNESS-REGELN.md, Abschnitt „Spezifikation `scripts/check_doku.py`
(R2, 2026-12-08)“. Stub: Die Implementierung folgt (Test-first).
"""

from __future__ import annotations

import sys
from collections.abc import Sequence


def main(argv: Sequence[str] | None = None) -> int:
    """Prüft `docs/PROTOKOLL.md` und Herkunftsformeln; Exit 1 bei Fehlern, sonst 0."""
    raise NotImplementedError


if __name__ == "__main__":
    sys.exit(main())
