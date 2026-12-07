"""Prüft, dass Dateien unter tests/ seit einem Basis-Commit nicht geändert wurden (Regel T1).

Aufruf aus dem Projektwurzelverzeichnis (Git-Repo):
    uv run python scripts/check_tests_unchanged.py --base <commit>

Exit 0: keine Änderung bzw. nur neue Dateien. Exit 1: geänderte, gelöschte oder umbenannte
Dateien (je Zeile Git-Buchstabe M/D/R und Pfad mit `/`).
Exit 2: ungültiger Commit oder kein Git-Repo.
Spezifikation: docs/HARNESS-REGELN.md.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from collections.abc import Sequence

EXIT_OK = 0
EXIT_CHANGED = 1
EXIT_ERROR = 2

TESTS_PATHSPEC = ":/tests"  # `:/` = relativ zur Repo-Wurzel, unabhängig vom Arbeitsverzeichnis
ADDED = "A"


class GitError(Exception):
    """Ein git-Aufruf ist fehlgeschlagen (kein Repo, unbekannter Commit, git fehlt)."""


def run_git(*args: str) -> str:
    """Führt git im aktuellen Verzeichnis aus und liefert stdout."""
    git = shutil.which("git")
    if git is None:
        raise GitError("git ist nicht installiert")
    result = subprocess.run(  # noqa: S603  # feste Argumente, kein shell=True
        [git, *args], capture_output=True, text=True, encoding="utf-8", check=False
    )
    if result.returncode != 0:
        raise GitError(result.stderr.strip() or f"git {args[0]} schlug fehl")
    return result.stdout


def parse_name_status(output: str) -> dict[str, str]:
    """Liest `git diff --name-status -z`; Ergebnis: Pfad (im Basis-Commit) → Zeile zum Ausgeben.

    Neue Dateien (`A`) fehlen im Ergebnis, denn sie dürfen dazukommen. Bei Umbenennungen
    (`R`, mit altem und neuem Pfad) zählt der alte Pfad, weil er im Basis-Commit existierte.
    """
    tokens = output.split("\0")
    changes: dict[str, str] = {}
    index = 0
    while index < len(tokens) and tokens[index]:
        status = tokens[index]
        letter = status[0]
        if letter in "RC":
            old_path, new_path = tokens[index + 1], tokens[index + 2]
            index += 3
            if letter == "R":
                changes[old_path] = f"R {old_path} -> {new_path}"
        else:
            path = tokens[index + 1]
            index += 2
            if letter != ADDED:
                changes[path] = f"{letter} {path}"
    return changes


def changed_test_files(base: str) -> list[str]:
    """Geänderte, gelöschte oder umbenannte Testdateien gegenüber `base` (Index und Arbeitskopie).

    Zwei Vergleiche, weil eine Änderung im Index auch dann zählt, wenn die Arbeitskopie sie
    wieder zurückgesetzt hat.
    """
    diff_args = ["--name-status", "-z", "-M", base, "--", TESTS_PATHSPEC]
    staged = run_git("diff", "--cached", *diff_args)
    in_worktree = run_git("diff", *diff_args)
    changes = parse_name_status(staged)
    for path, line in parse_name_status(in_worktree).items():
        changes.setdefault(path, line)
    return [changes[path] for path in sorted(changes)]


def main(argv: Sequence[str] | None = None) -> int:
    """Führt die Prüfung aus; `argv` ohne Programmnamen, `None` heißt `sys.argv[1:]`."""
    parser = argparse.ArgumentParser(
        description="Prüft, dass vorgegebene Tests seit --base unverändert sind."
    )
    parser.add_argument("--base", required=True, help="Commit mit den Tests vom test-writer")
    base = parser.parse_args(argv).base

    try:
        if base.startswith("-"):
            raise GitError(f"ungültiger Commit-Name: {base!r}")
        run_git("rev-parse", "--verify", f"{base}^{{commit}}")
        changes = changed_test_files(base)
    except GitError as error:
        print(f"check_tests_unchanged: {error}", file=sys.stderr)
        return EXIT_ERROR

    if not changes:
        return EXIT_OK
    print(f"Vorgegebene Tests seit {base} verändert (Regel T1):")
    for line in changes:
        print(line)
    return EXIT_CHANGED


if __name__ == "__main__":
    sys.exit(main())
