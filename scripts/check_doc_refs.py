"""Prüft Verweise in CLAUDE.md, docs/**/*.md und .claude/rules/**/*.md (Regel R1).

Aufruf:
    uv run python scripts/check_doc_refs.py [--root <projektverzeichnis>]

Ohne `--root` gilt das aktuelle Arbeitsverzeichnis als Projektwurzel (pre-commit ruft das
Skript ohne Argumente aus dem Projektwurzelverzeichnis auf).

Exit 1 mit der Liste aller Fehler im Format `datei:zeile: meldung` (Datei mit `/` relativ zur
Projektwurzel), sonst Exit 0. Spezifikation: docs/HARNESS-REGELN.md.
"""

from __future__ import annotations

import sys
from collections.abc import Sequence


def main(argv: Sequence[str] | None = None) -> int:
    """Führt die Prüfung aus; `argv` ohne Programmnamen, `None` heißt `sys.argv[1:]`."""
    raise NotImplementedError


if __name__ == "__main__":
    sys.exit(main())
