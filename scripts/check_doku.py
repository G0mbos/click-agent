"""Prüft die Form der versionierten Doku (Regel R2).

Aufruf:
    uv run python scripts/check_doku.py [--root <projektverzeichnis>]

Ohne `--root` gilt das aktuelle Arbeitsverzeichnis als Projektwurzel (pre-commit ruft das
Skript ohne Argumente aus dem Projektwurzelverzeichnis auf).

Prüft das feste Format von `docs/PROTOKOLL.md` und Herkunftsformeln („Entscheidung des
Nutzers“) in `CLAUDE.md`, `README.md` und `docs/**/*.md`. Exit 1 mit der Liste aller Fehler im
Format `datei:zeile: meldung` (Datei mit `/` relativ zur Projektwurzel), sonst Exit 0.
Spezifikation: docs/HARNESS-REGELN.md, Abschnitt „Spezifikation `scripts/check_doku.py`“.
"""

from __future__ import annotations

import argparse
import datetime as dt
import io
import re
import sys
from collections.abc import Iterator, Sequence
from pathlib import Path

from check_doc_refs import CODE_SPAN, FENCE

PROTOKOLL = "docs/PROTOKOLL.md"
FIELDS = ("Problem", "Ansätze", "Gewählt", "Verworfen", "Ergebnis")
REQUIRED = ("Problem", "Gewählt")

HEADING = re.compile(r"^## (\d{4}-\d{2}-\d{2}) \u2013 (\S.*)$")
FIELD = re.compile(r"^\*\*([^*]+):\*\*(.*)$")
ORIGIN = re.compile(
    r"\b(Entscheidung|Entscheidungen|Vorgabe|Wunsch|Angabe|Wahl|Idee) des Nutzers\b"
    r"|\bVorgabe Nutzer\b|\(Nutzer\b|\bNutzer (will|wollte|möchte|wünscht)\b",
    re.IGNORECASE,
)


def doc_files(root: Path) -> list[Path]:
    """CLAUDE.md und README.md (falls vorhanden) sowie alle docs/**/*.md."""
    files = [root / name for name in ("CLAUDE.md", "README.md") if (root / name).is_file()]
    files.extend(sorted((root / "docs").glob("**/*.md")))
    return files


def lines_outside_code_blocks(text: str) -> Iterator[tuple[int, str]]:
    """Zeilen (mit Nummer ab 1) außerhalb von Code-Blöcken, unverändert."""
    fence: str | None = None
    for number, line in enumerate(text.splitlines(), start=1):
        match = FENCE.match(line)
        if fence is None and match:
            fence = match.group(1)
        elif fence is not None and match and match.group(1).startswith(fence):
            fence = None
        elif fence is None:
            yield number, line


def check_origin_phrases(relative: str, text: str) -> list[str]:
    """Herkunftsformeln außerhalb von Code-Blöcken und Code-Spans."""
    return [
        f"{relative}:{number}: Herkunftsformel '{match.group(0)}' gehört nicht in die Doku"
        for number, line in lines_outside_code_blocks(text)
        if (match := ORIGIN.search(CODE_SPAN.sub("", line)))
    ]


def check_heading(relative: str, number: int, line: str) -> list[str]:
    """Form `## JJJJ-MM-TT`, Gedankenstrich, Titel; das Datum muss gültig sein."""
    match = HEADING.match(line.rstrip())
    if match:
        try:
            dt.date.fromisoformat(match.group(1))
            return []
        except ValueError:
            pass
    return [f"{relative}:{number}: Überschrift muss `## JJJJ-MM-TT \u2013 Titel` lauten"]


def check_protokoll(relative: str, text: str) -> list[str]:
    """Format der Einträge: Überschrift, erlaubte und gezählte Felder, Problem ohne `?`."""
    errors: list[str] = []
    in_entry = False
    heading_line = 0
    counts: dict[str, int] = {}
    problem: tuple[int, list[str]] | None = None  # Zeile des Feldes, Textzeilen
    collecting = False

    def finish_entry() -> None:
        errors.extend(
            f"{relative}:{heading_line}: Pflichtfeld **{name}:** fehlt"
            for name in REQUIRED
            if not counts.get(name)
        )
        if problem is not None and "".join(problem[1]).rstrip().endswith("?"):
            errors.append(f"{relative}:{problem[0]}: Problem ist eine Frage, es muss ein Satz sein")

    for number, line in lines_outside_code_blocks(text):
        if line.startswith("## "):
            if in_entry:
                finish_entry()
            in_entry, heading_line, counts, problem, collecting = True, number, {}, None, False
            errors.extend(check_heading(relative, number, line))
            continue
        if not in_entry:
            continue
        if re.match(r"^#{3,}\s", line):
            errors.append(f"{relative}:{number}: Überschriften ab Ebene 3 sind im Eintrag verboten")
            collecting = False
            continue
        field = FIELD.match(line)
        if field:
            name = field.group(1)
            collecting = False
            if name not in FIELDS:
                errors.append(f"{relative}:{number}: Unbekanntes Feld **{name}:**")
                continue
            counts[name] = counts.get(name, 0) + 1
            if counts[name] > 1:
                errors.append(f"{relative}:{number}: Feld **{name}:** kommt mehrfach vor")
            elif name == "Problem":
                problem, collecting = (number, [field.group(2)]), True
        elif collecting and problem is not None and line.strip():
            problem[1].append(" " + line)
        else:
            collecting = False
    if in_entry:
        finish_entry()
    return errors


def main(argv: Sequence[str] | None = None) -> int:
    """Führt die Prüfung aus; `argv` ohne Programmnamen, `None` heißt `sys.argv[1:]`."""
    parser = argparse.ArgumentParser(description="Prüft die Form der versionierten Doku.")
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="Projektwurzel")
    root: Path = parser.parse_args(argv).root

    errors: list[str] = []
    if not (root / PROTOKOLL).is_file():
        errors.append(f"{PROTOKOLL}:1: Datei fehlt")
    for file in doc_files(root):
        relative = file.relative_to(root).as_posix()
        text = file.read_text(encoding="utf-8")
        if relative == PROTOKOLL:
            errors.extend(check_protokoll(relative, text))
        errors.extend(check_origin_phrases(relative, text))

    for error in errors:
        print(error)
    return 1 if errors else 0


if __name__ == "__main__":
    if isinstance(sys.stdout, io.TextIOWrapper):  # Windows: Standard ist cp1252
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
