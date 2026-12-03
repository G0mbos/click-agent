"""Prüft, dass Dateien unter tests/ seit einem Basis-Commit nicht geändert wurden (Regel T1).

Aufruf aus dem Projektwurzelverzeichnis (Git-Repo):
    uv run python scripts/check_tests_unchanged.py --base <commit>

Exit 0: keine Änderung bzw. nur neue Dateien. Exit 1: geänderte, gelöschte oder umbenannte
Dateien (je Zeile Git-Buchstabe M/D/R und Pfad mit `/`).
Exit 2: ungültiger Commit oder kein Git-Repo.
Spezifikation: docs/HARNESS-REGELN.md.
"""

from __future__ import annotations

import sys
from collections.abc import Sequence


def main(argv: Sequence[str] | None = None) -> int:
    """Führt die Prüfung aus; `argv` ohne Programmnamen, `None` heißt `sys.argv[1:]`."""
    raise NotImplementedError


if __name__ == "__main__":
    sys.exit(main())
