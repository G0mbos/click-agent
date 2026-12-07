"""Refs für den Accessibility Tree vergeben (docs/SPEC-BROWSER-TOOLSET.md, Abschnitt 5).

Reine Funktionen: Eingabe ist der Text von Playwrights `aria_snapshot()`, Ausgabe ein
`PageSnapshot` ohne Seitentext. Die Refs vergibt der Harness selbst, pro Lauf stabil.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from click_agent.core.protocols import PageElement, PageSnapshot

MAX_TREE_CHARS = 50_000
TRUNCATION_MARKER = "[gekürzt: Baum länger als 50.000 Zeichen]"

INTERACTIVE_ROLES: frozenset[str] = frozenset(
    {
        "button",
        "link",
        "textbox",
        "searchbox",
        "spinbutton",
        "checkbox",
        "radio",
        "combobox",
        "listbox",
        "option",
        "slider",
        "switch",
        "tab",
        "menuitem",
    }
)

# `- role "name"` mit optionalem Rest (`: Wert`, `:`, `[Attribute]`). Ein unvollständiger Name
# (`- button "offen`) passt absichtlich nicht: lieber keine Ref als eine mit falschem Namen.
_LINE = re.compile(
    r'(?P<indent> *)- (?P<role>[a-z]+)(?: "(?P<name>(?:[^"\\]|\\.)*)")?(?P<rest>(?! ")(?:[ :].*)?)',
    re.DOTALL,
)
_ESCAPE = re.compile(r'\\(["\\])')

type _Key = tuple[str, str, int]


@dataclass
class RefRegistry:
    """Hält pro Lauf die vergebenen Nummern; Nummern werden nie wiederverwendet."""

    limit: int = 999_999
    _numbers: dict[_Key, int] = field(default_factory=dict)
    _next: int = 1

    def number_for(self, key: _Key) -> int | None:
        """Bekannte Nummer, sonst die nächste freie; `None`, wenn das Limit erreicht ist."""
        known = self._numbers.get(key)
        if known is not None:
            return known
        if self._next > self.limit:
            return None
        number = self._next
        self._numbers[key] = number
        self._next += 1
        return number

    def copy(self) -> RefRegistry:
        clone = RefRegistry(limit=self.limit)
        clone._numbers = dict(self._numbers)  # eigene Klasse
        clone._next = self._next
        return clone

    def adopt(self, other: RefRegistry) -> None:
        self._numbers = other._numbers  # eigene Klasse
        self._next = other._next


def _render(lines: list[str], registry: RefRegistry) -> tuple[list[str], list[PageElement]]:
    """Annotiert die Zeilen und vergibt dabei Nummern aus der Registry."""
    seen: dict[tuple[str, str], int] = {}
    out: list[str] = []
    elements: list[PageElement] = []
    for line in lines:
        match = _LINE.fullmatch(line)
        if match is None or match["role"] not in INTERACTIVE_ROLES:
            out.append(line)
            continue
        role = match["role"]
        raw_name = match["name"]
        name = _ESCAPE.sub(r"\1", raw_name) if raw_name is not None else ""
        nth = seen.get((role, name), 0)
        seen[(role, name)] = nth + 1
        number = registry.number_for((role, name, nth))
        if number is None:
            out.append(line)
            continue
        ref = f"ref_{number}"
        head = f"{match['indent']}- {role}"
        if raw_name is not None:
            head += f' "{raw_name}"'
        out.append(f"{head} [{ref}]{match['rest']}")
        elements.append(PageElement(ref=ref, role=role, name=name, nth=nth))
    return out, elements


def annotate(snapshot: str, registry: RefRegistry) -> PageSnapshot:
    """Vergibt Refs an interaktive Zeilen; `text` bleibt leer (setzt die Umgebung)."""
    lines = snapshot.split("\n")
    trial = registry.copy()
    out, elements = _render(lines, trial)
    if len("\n".join(out)) <= MAX_TREE_CHARS:
        registry.adopt(trial)
        return PageSnapshot(tree="\n".join(out), text="", elements=tuple(elements))
    # Zu lang: nur ganze führende Zeilen behalten, der Marker zählt mit. Nummern der
    # abgeschnittenen Zeilen werden nicht verbraucht, darum wird auf der echten Registry neu
    # gerendert.
    keep = 0
    length = len(TRUNCATION_MARKER)
    for line in out:
        length += len(line) + 1
        if length > MAX_TREE_CHARS:
            break
        keep += 1
    kept, kept_elements = _render(lines[:keep], registry)
    tree = "\n".join([*kept, TRUNCATION_MARKER])
    return PageSnapshot(tree=tree, text="", elements=tuple(kept_elements))
