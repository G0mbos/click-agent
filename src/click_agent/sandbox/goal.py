"""Zielprüfung über eine Datei (Spezifikation: docs/SPEC-SANDBOX.md, Abschnitt 6)."""

from __future__ import annotations

from pathlib import Path

from click_agent.domain.task import Task


class FileGoalCheck:
    def __init__(self, path: Path, contains: tuple[str, ...]) -> None:
        if not contains:
            raise ValueError("contains darf nicht leer sein")
        self._path = path
        self._contains = contains

    def check(self, task: Task) -> bool:
        try:
            content = self._path.read_text(encoding="utf-8")
        except (OSError, ValueError):
            return False
        return all(part in content for part in self._contains)
