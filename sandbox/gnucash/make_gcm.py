"""Erzeugt die GnuCash-Zustandsdatei `<buch>.gcm` aus der SQLite-Datei (docs/SPEC-GNUCASH.md, 13).

Aufruf: make_gcm.py <buch.gnucash> <startzustand> <ziel.gcm>
Läuft im Container mit dem System-Python (3.11), nur Standardbibliothek. Die Datenbank wird nur
lesend geöffnet; Fehlermeldungen enthalten nie Dateiinhalt.
"""

from __future__ import annotations

import sqlite3
import sys
from collections.abc import Sequence
from pathlib import Path

ZUSTAENDE = ("aufgeklappt", "kasse-offen", "fremdes-konto")
_REGISTER = {"kasse-offen": "1000 Kasse", "fremdes-konto": "4910 Porto"}


class GcmError(Exception):
    """Startzustand unbekannt oder Datenbank nicht wie erwartet."""


Konto = tuple[str, str, str | None]  # (guid, name, parent_guid)


def _lese(db: Path) -> tuple[str, str, str, list[Konto]]:
    """Buch-GUID, Root-GUID, Template-Root-GUID und alle Konten (nur lesend)."""
    try:
        con = sqlite3.connect(f"{db.resolve().as_uri()}?mode=ro", uri=True)
    except (sqlite3.Error, OSError, ValueError) as error:
        raise GcmError("Datenbank nicht lesbar") from error
    try:
        buecher = con.execute(
            "SELECT guid, root_account_guid, root_template_guid FROM books"
        ).fetchall()
        konten = con.execute("SELECT guid, name, parent_guid FROM accounts").fetchall()
    except sqlite3.Error as error:
        raise GcmError("Datenbank ist kein gueltiges GnuCash-Buch") from error
    finally:
        con.close()
    if len(buecher) != 1:
        raise GcmError(f"Erwartet genau ein Buch, gefunden: {len(buecher)}")
    guid, root, template = (str(x) for x in buecher[0])
    return (
        guid,
        root,
        template,
        [(str(g), str(n), None if p is None else str(p)) for g, n, p in konten],
    )


def _volle_namen(root: str, konten: Sequence[Konto]) -> dict[str, str]:
    """Volle Namen („:“-getrennt) aller Konten unterhalb des Root-Kontos (ohne Root selbst)."""
    kinder: dict[str, list[Konto]] = {}
    for konto in konten:
        if konto[2] is not None:
            kinder.setdefault(konto[2], []).append(konto)
    ergebnis: dict[str, str] = {}
    offen = [(root, "")]
    while offen:
        guid, praefix = offen.pop()
        for kind_guid, name, _ in kinder.get(guid, []):
            if kind_guid in ergebnis:
                continue
            voll = f"{praefix}:{name}" if praefix else name
            ergebnis[kind_guid] = voll
            offen.append((kind_guid, voll))
    return ergebnis


def build_gcm(db: Path, zustand: str) -> str:
    """Text der `.gcm` für den Startzustand."""
    if zustand not in ZUSTAENDE:
        raise GcmError(f"Unbekannter Startzustand (erlaubt: {', '.join(ZUSTAENDE)})")
    buch, root, _template, konten = _lese(db)
    namen = _volle_namen(root, konten)
    zeilen = ["[Top]", f"BookGuid={buch}", "WindowCount=1", "", "[Window 1]"]
    if zustand == "aufgeklappt":
        zeilen += ["PageCount=1", "FirstPage=1", "PageOrder=1;"]
        offen = sorted(namen.values())
    else:
        zeilen += ["PageCount=2", "FirstPage=1", "PageOrder=2;1;"]
        offen = []
    zeilen += ["", "[Page 1]", "PageType=GncPluginPageAccountTree", "PageName=Konten"]
    zeilen.append(f"NumberOfOpenAccounts={len(offen)}")
    zeilen += [f"OpenAccount{i}={name}" for i, name in enumerate(offen, start=1)]
    if zustand != "aufgeklappt":
        kurz = _REGISTER[zustand]
        treffer = [guid for guid, name, _ in konten if name == kurz and guid in namen]
        if len(treffer) != 1:
            raise GcmError(f"Konto '{kurz}' nicht eindeutig vorhanden ({len(treffer)} Treffer)")
        zeilen += [
            "",
            "[Page 2]",
            "PageType=GncPluginPageRegister",
            f"PageName={kurz}",
            "RegisterType=Account",
            f"AccountGuid={treffer[0]}",
            f"AccountName={namen[treffer[0]]}",
            "RegisterStyle=Ledger",
            "DoubleLineMode=false",
        ]
    return "\n".join(zeilen) + "\n"


def main(argv: Sequence[str]) -> int:
    if len(argv) != 3:
        print("Aufruf: make_gcm.py <buch.gnucash> <startzustand> <ziel.gcm>", file=sys.stderr)
        return 2
    try:
        text = build_gcm(Path(argv[0]), argv[1])
        with Path(argv[2]).open("w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
    except GcmError as error:
        print(f"make_gcm: {error}", file=sys.stderr)
        return 2
    except OSError as error:
        print(f"make_gcm: Ziel nicht schreibbar ({type(error).__name__})", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
