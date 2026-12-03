"""Prüft Verweise in CLAUDE.md, docs/**/*.md und .claude/rules/**/*.md (Regel R1).

Aufruf:
    uv run python scripts/check_doc_refs.py [--root <projektverzeichnis>]

Ohne `--root` gilt das aktuelle Arbeitsverzeichnis als Projektwurzel (pre-commit ruft das
Skript ohne Argumente aus dem Projektwurzelverzeichnis auf).

Exit 1 mit der Liste aller Fehler im Format `datei:zeile: meldung` (Datei mit `/` relativ zur
Projektwurzel), sonst Exit 0. Spezifikation: docs/HARNESS-REGELN.md.
"""

from __future__ import annotations

import argparse
import re
import sys
from collections.abc import Iterator, Sequence
from pathlib import Path
from urllib.parse import unquote

CLAUDE_MD = "CLAUDE.md"
CLAUDE_MD_MAX_LINES = 200

# `[text](ziel)` und `![alt](ziel)`: das Ziel reicht bis zur schließenden Klammer.
LINK = re.compile(r"\]\(([^)]*)\)")
CODE_SPAN = re.compile(r"(`+).+?\1")
# `@pfad` am Wortanfang (nicht Teil einer E-Mail-Adresse wie `a@b.de`).
AT_IMPORT = re.compile(r"(?<![\w@])@(\S+)")
EXTERNAL = re.compile(r"^([A-Za-z][A-Za-z0-9+.-]+:|#)")  # http:, mailto:, reiner #anker
TRAILING_PUNCTUATION = ".,;:!?)"
FENCE = re.compile(r"^\s*(`{3,}|~{3,})")


def markdown_files(root: Path) -> list[Path]:
    """CLAUDE.md (falls vorhanden), alle docs/**/*.md und .claude/rules/**/*.md."""
    files = [root / CLAUDE_MD] if (root / CLAUDE_MD).is_file() else []
    for pattern_root in (root / "docs", root / ".claude" / "rules"):
        files.extend(sorted(pattern_root.glob("**/*.md")))
    return files


def prose_lines(text: str) -> Iterator[tuple[int, str]]:
    """Zeilen (mit Nummer ab 1) außerhalb von Code-Blöcken, ohne Code-Spans."""
    fence: str | None = None
    for number, line in enumerate(text.splitlines(), start=1):
        match = FENCE.match(line)
        if fence is None and match:
            fence = match.group(1)
        elif fence is not None and match and match.group(1).startswith(fence):
            fence = None
        elif fence is None:
            yield number, CODE_SPAN.sub("", line)


def link_target(raw: str) -> str | None:
    """Lokaler Pfad aus dem Klammerinhalt eines Links; `None` bei externen Zielen und Ankern."""
    parts = raw.strip().split()
    if not parts or EXTERNAL.match(parts[0]):  # Rest wäre der Titel (`"Titel"`)
        return None
    path = unquote(parts[0].split("#")[0])
    return path or None


def import_target(raw: str) -> str | None:
    """Pfad aus einem `@`-Import; `None`, wenn es nur eine Erwähnung ist (`@name`)."""
    path = raw.rstrip(TRAILING_PUNCTUATION)
    return path if "/" in path or Path(path).suffix else None


def check_file(root: Path, file: Path) -> list[str]:
    """Alle Fehler einer Datei als `datei:zeile: meldung`."""
    relative = file.relative_to(root).as_posix()
    errors: list[str] = []
    text = file.read_text(encoding="utf-8")
    for number, line in prose_lines(text):
        targets = [link_target(raw) for raw in LINK.findall(line)]
        targets += [import_target(raw) for raw in AT_IMPORT.findall(line)]
        for target in filter(None, targets):
            if not (file.parent / target).exists():
                errors.append(
                    f"{relative}:{number}: Verweis auf nicht existierendes Ziel '{target}'"
                )
    if relative == CLAUDE_MD and len(text.splitlines()) > CLAUDE_MD_MAX_LINES:
        errors.append(
            f"{relative}:{CLAUDE_MD_MAX_LINES + 1}: {CLAUDE_MD} hat mehr als "
            f"{CLAUDE_MD_MAX_LINES} Zeilen; Ausführliches gehört nach docs/"
        )
    return errors


def main(argv: Sequence[str] | None = None) -> int:
    """Führt die Prüfung aus; `argv` ohne Programmnamen, `None` heißt `sys.argv[1:]`."""
    parser = argparse.ArgumentParser(description="Prüft lokale Verweise in den Markdown-Dateien.")
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="Projektwurzel")
    root: Path = parser.parse_args(argv).root

    errors: list[str] = []
    if not (root / CLAUDE_MD).is_file():
        errors.append(f"{CLAUDE_MD}:1: Datei fehlt")
    for file in markdown_files(root):
        errors.extend(check_file(root, file))

    for error in errors:
        print(error)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
