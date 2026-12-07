"""Browser-Umgebung: Desktop-Screenshot plus Accessibility Tree (docs/SPEC-BROWSER-TOOLSET.md, 6).

`BrowserEnvironment` ergänzt die `X11Environment` um die Seitensicht und um Aktionen über Refs.
Alles andere (Klick auf Koordinaten, Tasten, Warten) läuft unverändert über xdotool.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Protocol

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

from click_agent.core.protocols import ExecutionError, Observation
from click_agent.domain.actions import ClickRef, ExecutableAction, FillRef
from click_agent.sandbox.page_tree import RefRegistry, annotate
from click_agent.sandbox.x11 import X11Environment

if TYPE_CHECKING:
    from playwright.sync_api import Locator, Page


class PageDriver(Protocol):
    """Zugriff auf die eine offene Seite; darf Ausnahmen werfen."""

    def aria_snapshot(self) -> str: ...

    def visible_text(self) -> str: ...

    def click(self, role: str, name: str, nth: int) -> None: ...

    def fill(self, role: str, name: str, nth: int, value: str | bool) -> None: ...


class BrowserEnvironment:
    def __init__(self, x11: X11Environment, driver: PageDriver) -> None:
        self._x11 = x11
        self._driver = driver
        self._registry = RefRegistry()

    def observe(self) -> Observation:
        observation = self._x11.observe()
        try:
            page = annotate(self._driver.aria_snapshot(), self._registry)
            page = page.model_copy(update={"text": self._driver.visible_text()})
        except Exception:  # Seite nicht lesbar: der Lauf geht mit Screenshot weiter
            return observation
        return observation.model_copy(update={"page": page})

    def execute(self, action: ExecutableAction) -> None:
        if not isinstance(action, ClickRef | FillRef):
            self._x11.execute(action)
            return
        try:
            if isinstance(action, ClickRef):
                self._driver.click(action.role, action.name, action.nth)
            else:
                self._driver.fill(action.role, action.name, action.nth, action.value)
        except Exception as error:
            raise ExecutionError(str(error)) from error
        self._x11.settle()


_CHECKABLE = frozenset({"checkbox", "radio", "switch"})
_SELECTABLE = frozenset({"combobox", "listbox"})
_TEXTUAL = frozenset({"textbox", "searchbox", "spinbutton"})


class CdpPageDriver:  # pragma: no cover
    # Braucht einen laufenden Chromium mit Debug-Port; wird im Container geprüft (Spezifikation
    # Baustein 11, Abschnitt 10), nicht in den Unit-Tests. Jeder Aufruf verbindet neu und trennt
    # wieder, ohne Browser oder Tab zu schließen (wie `CdpPageReader`).

    def __init__(self, cdp_url: str, *, timeout_ms: int = 5000) -> None:
        self._cdp_url = cdp_url
        self._timeout_ms = timeout_ms

    def aria_snapshot(self) -> str:
        return self._with_page(lambda page: page.locator("body").aria_snapshot())

    def visible_text(self) -> str:
        return self._with_page(
            lambda page: page.locator("body").inner_text(timeout=self._timeout_ms)
        )

    def click(self, role: str, name: str, nth: int) -> None:
        self._with_page(
            lambda page: self._locator(page, role, name, nth).click(timeout=self._timeout_ms)
        )

    def fill(self, role: str, name: str, nth: int, value: str | bool) -> None:
        def run(page: Page) -> None:
            locator = self._locator(page, role, name, nth)
            if role in _CHECKABLE and isinstance(value, bool):
                locator.set_checked(value, timeout=self._timeout_ms)
            elif role in _SELECTABLE and isinstance(value, str):
                try:
                    locator.select_option(label=value, timeout=self._timeout_ms)
                except PlaywrightError:
                    locator.select_option(value=value, timeout=self._timeout_ms)
            elif role in _TEXTUAL and isinstance(value, str):
                locator.fill(value, timeout=self._timeout_ms)
            else:
                msg = f"Rolle {role!r} passt nicht zum Werttyp {type(value).__name__}."
                raise ValueError(msg)

        self._with_page(run)

    @staticmethod
    def _locator(page: Page, role: str, name: str, nth: int) -> Locator:
        # `role` stammt aus einer geprüften Aktion; Playwright erwartet ein Literal.
        matches = page.get_by_role(role, name=name, exact=True)  # type: ignore[arg-type]  # str statt Literal-Rolle, Rolle ist per Regex geprüft
        if matches.count() < nth + 1:
            msg = f"Veraltete Ref: {role} {name!r} (Nr. {nth}) nicht gefunden."
            raise ValueError(msg)
        return matches.nth(nth)

    def _with_page[T](self, work: Callable[[Page], T]) -> T:
        with sync_playwright() as playwright:
            browser = playwright.chromium.connect_over_cdp(self._cdp_url, timeout=self._timeout_ms)
            pages = [page for context in browser.contexts for page in context.pages]
            if len(pages) != 1:
                msg = f"Erwartet genau eine offene Seite, gefunden: {len(pages)}."
                raise ValueError(msg)
            return work(pages[0])
