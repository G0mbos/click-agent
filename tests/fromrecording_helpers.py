"""Hilfen für die Tests zu click_agent.fromrecording (Plan aus schritte.txt).

Keine Domänenobjekte auf Modulebene (mutmut-Regel, docs/TEST-STRATEGIE.md), nur Funktionen.
"""

from __future__ import annotations

from collections.abc import Sequence

DASH = "\u2013"


def doc(steps: Sequence[tuple[str, str]], *, header: bool = True, action: str = "") -> str:
    """Baut eine schritte.txt im Format von `render_text` aus (Art, Ziel)-Paaren."""
    lines: list[str] = []
    if header:
        lines.append("# Vorführung barbuchung \u2013 automatisch erzeugt, bitte prüfen\n")
        lines.append("# Platzhalter: {datum} {betrag} {text} {beleg} {gegenkonto}\n")
        lines.append("\n")
    for number, (art, ziel) in enumerate(steps, start=1):
        lines.append(f"{number}. Aktion: {art}\n")
        lines.append(f"   Ziel: {ziel}\n")
        lines.append(f"   Action:{action}\n")
    return "".join(lines)


def corrected_barbuchung() -> str:
    """Korrigierte Vorführung mit 18 Schritten wie out/vorfuehrung-1, Zielnamen ausgedacht."""
    return (
        "# Vorführung barbuchung \u2013 automatisch aus Eingaben erzeugt, bitte prüfen\n"
        "# Platzhalter: {datum} {betrag} {text} {beleg} {gegenkonto}\n"
        "\n"
        "1. Aktion: Klick\n"
        f"   Ziel: Expand arrow next to Assets [GUI-Owl] (x=7, y=179) {DASH} Bild s001.png\n"
        "   Action:\n"
        "2. Aktion: Klick\n"
        f"   Ziel: Expand arrow next to Current Assets (x=29, y=229) {DASH} Bild s002.png\n"
        "   Action:\n"
        "3. Aktion: Doppelklick\n"
        f"   Ziel: Account row 1000 Cash [GUI-Owl] (x=100, y=246) {DASH} Bild s003.png\n"
        "   Action:\n"
        "4. Aktion: Text\n"
        '   Ziel: "{datum}"\n'
        "   Action:\n"
        "5. Aktion: Klick\n"
        f"   Ziel: Num cell of the empty row [GUI-Owl] (x=139, y=190) {DASH} Bild s005.png\n"
        "   Action:\n"
        "6. Aktion: Text\n"
        '   Ziel: "{beleg}"\n'
        "   Action:\n"
        "7. Aktion: Klick\n"
        f"   Ziel: Description cell of the empty row (x=204, y=190) {DASH} Bild s006.png\n"
        "   Action:\n"
        "8. Aktion: Text\n"
        '   Ziel: "{text}"\n'
        "   Action:\n"
        "9. Aktion: Klick\n"
        f"   Ziel: Transfer cell of the empty row (x=536, y=191) {DASH} Bild s007.png\n"
        "   Action:\n"
        "10. Aktion: Text\n"
        '   Ziel: "{gegenkonto}"\n'
        "   Action:\n"
        "11. Aktion: Klick\n"
        f"   Ziel: First entry of the account list (x=552, y=212) {DASH} Bild s008.png\n"
        "   Action:\n"
        "# Statt Scrollen: 3x Tab zum Feld Ausgabe.\n"
        "12. Aktion: Taste\n"
        "   Ziel: Tab\n"
        "   Action:\n"
        "13. Aktion: Taste\n"
        "   Ziel: Tab\n"
        "   Action:\n"
        "14. Aktion: Taste\n"
        "   Ziel: Tab\n"
        "   Action:\n"
        "15. Aktion: Text\n"
        '   Ziel: "{betrag}"\n'
        "   Action:\n"
        "16. Aktion: Taste\n"
        "   Ziel: Return\n"
        "   Action:\n"
        "17. Aktion: Taste\n"
        "   Ziel: ctrl+s\n"
        "   Action:\n"
        "18. Aktion: Klick\n"
        f"   Ziel: Close button of the register tab (x=262, y=129) {DASH} Bild s011.png\n"
        "   Action:\n"
    )


def vorlage_yaml(*, extra: str = "") -> str:
    """Kleine gültige Vorlage mit Kurzform und Langform für Platzhalter."""
    base = (
        "description: Testvorlage\n"
        "placeholders:\n"
        "  beleg: Belegnummer\n"
        "  betrag:\n"
        "    beschreibung: Geldbetrag\n"
        "    format: betrag\n"
        "checks:\n"
        "  - query: SELECT count(*) FROM transactions WHERE num=:beleg\n"
        '    equals: "1"\n'
    )
    return "".join((base, extra))
