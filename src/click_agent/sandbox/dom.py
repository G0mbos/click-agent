"""Zielprüfung über den gerenderten Text der offenen Browser-Seiten.

Spezifikation: docs/SPEC-WEB-DOM.md, Abschnitt 3. Das Modell sieht weiter nur Screenshots;
den DOM liest allein der Harness, nur lesend und ohne JavaScript.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from click_agent.domain.task import Task


@dataclass(frozen=True)
class PageText:
    headings: tuple[str, ...]  # Texte aller h1
    text: str  # sichtbarer Text von body


class PageReader(Protocol):
    def read_pages(self) -> Sequence[PageText]: ...


class DomGoalCheck:
    """Erfüllt, wenn eine Seite die Überschrift und alle Zeilen ganz enthält."""

    def __init__(self, reader: PageReader, heading: str, lines: tuple[str, ...]) -> None:
        self._reader = reader
        self._heading = heading
        self._lines = lines

    def check(self, task: Task) -> bool:
        try:
            pages = self._reader.read_pages()
        except Exception:  # fail closed: jeder Lesefehler zählt als nicht erfüllt
            return False
        return any(self._matches(page) for page in pages)

    def _matches(self, page: PageText) -> bool:
        if self._heading not in (h.strip() for h in page.headings):
            return False
        # Ganze Zeilen statt Teilstring: "menge: 2" darf nicht auf "menge: 20" passen.
        present = {line.strip() for line in page.text.split("\n")}
        return all(line in present for line in self._lines)


class CdpPageReader:  # pragma: no cover
    # Braucht einen laufenden Chromium mit Debug-Port; wird im Container geprüft (Spezifikation
    # Abschnitt 6), nicht in den Unit-Tests. Die Verbindung öffnet erst `read_pages`.

    def __init__(self, cdp_url: str, *, timeout_ms: int = 5000) -> None:
        self._cdp_url = cdp_url
        self._timeout_ms = timeout_ms

    def read_pages(self) -> Sequence[PageText]:
        from playwright.sync_api import sync_playwright

        pages: list[PageText] = []
        # Der Kontextmanager ruft nur `playwright.stop()`: Das beendet den Treiber und trennt die
        # Verbindung, ohne Browser oder Tabs zu schließen (kein `browser.close()`).
        with sync_playwright() as playwright:
            browser = playwright.chromium.connect_over_cdp(self._cdp_url, timeout=self._timeout_ms)
            for context in browser.contexts:
                for page in context.pages:
                    headings = tuple(page.locator("h1").all_inner_texts())
                    text = page.locator("body").inner_text(timeout=self._timeout_ms)
                    pages.append(PageText(headings=headings, text=text))
        return pages
