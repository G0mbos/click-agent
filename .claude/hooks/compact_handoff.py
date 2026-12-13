"""Claude-Code-Hook: schreibt bei jedem Compact automatisch eine Übergabedatei.

Drei Modi als erstes Argument:
- ``pre``   (PreCompact):  Gliederungsanweisung für die Zusammenfassung auf stdout.
- ``post``  (PostCompact): Übergabedatei unter ``<projekt>/.claude/handoffs/`` schreiben.
- ``start`` (SessionStart, source ``compact``): Hinweis auf die Übergabedatei auf stdout.

Fail open: Der Hook endet immer mit Exit 0 und blockiert nie einen Compact.
Nur Standardbibliothek.

Gerüst (test-first): Die Körper folgen durch den developer.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from datetime import date, datetime
from pathlib import Path
from typing import TextIO

# Git-Aufruf: Argumente ohne führendes "git" (z. B. ["status", "--short"]).
# Rückgabe: stdout des Aufrufs oder None bei jedem Fehler.
GitRunner = Callable[[Sequence[str]], str | None]

HANDOFF_DIR = Path(".claude") / "handoffs"
UNKNOWN = "unbekannt"
NO_SUMMARY = "(keine Zusammenfassung geliefert)"
HEADER = "# Übergabe (automatisch beim Compact)"
MAX_INSTRUCTIONS = 10_000
MAX_SLUG = 60


def project_root() -> Path:
    """Projektwurzel: Elternordner von ``.claude`` relativ zu diesem Skript (nicht cwd)."""
    raise NotImplementedError


def instructions() -> str:
    """Feste deutsche Gliederungsanweisung für die Compact-Zusammenfassung (≤ 10.000 Zeichen)."""
    raise NotImplementedError


def branch_slug(branch: str | None) -> str:
    """Branch-Name als Dateinamen-Bestandteil: nur [a-z0-9-], ≤ 60 Zeichen, sonst ``unbekannt``."""
    raise NotImplementedError


def handoff_path(root: Path, today: date, slug: str) -> Path:
    """Erster freie Pfad ``<root>/.claude/handoffs/<JJJJ-MM-TT>-compact-<slug>[-N].md``."""
    raise NotImplementedError


def render_handoff(
    *,
    now: datetime,
    trigger: str,
    session_id: str,
    branch: str,
    last_commit: str,
    status: str,
    summary: str | None,
) -> str:
    """Inhalt der Übergabedatei (Markdown)."""
    raise NotImplementedError


def run_git(args: Sequence[str], cwd: Path) -> str | None:
    """Echter Git-Aufruf per subprocess mit Timeout; jeder Fehler ergibt None."""
    raise NotImplementedError


def write_handoff(payload: Mapping[str, object], root: Path, now: datetime, git: GitRunner) -> Path:
    """Schreibt die Übergabedatei (UTF-8, nie überschreiben) und gibt ihren Pfad zurück."""
    raise NotImplementedError


def session_start_hint(payload: Mapping[str, object], root: Path) -> str | None:
    """Hinweis auf die neueste Übergabedatei dieser Session, nur bei ``source == "compact"``."""
    raise NotImplementedError


def main(
    argv: Sequence[str],
    stdin: TextIO,
    stdout: TextIO,
    stderr: TextIO,
    *,
    root: Path | None = None,
    now: Callable[[], datetime] | None = None,
    git: GitRunner | None = None,
) -> int:
    """Einstieg; ``argv`` ohne Programmnamen (z. B. ``["post"]``). Gibt immer 0 zurück."""
    raise NotImplementedError


if __name__ == "__main__":
    import sys

    sys.exit(main(sys.argv[1:], sys.stdin, sys.stdout, sys.stderr))
