"""Statische Seite (docs/SPEC-DEMO-UI.md, Abschnitte 9 und 11.8).

Die zwei Prüfungen aus 11.8: `index.html` lädt `app.js` als ES-Modul, und `app.js` enthält kein
`innerHTML` (Ereignistexte nur per `textContent`). Dazu der Hinweis der Endkarte (Abschnitt 9,
Version 1.4), nur über seinen Text; wann er erscheint, prüft kein Test (kein Browser in den Tests).
"""

from __future__ import annotations

import re
from pathlib import Path

STATIC = Path(__file__).resolve().parents[2] / "src" / "click_agent" / "ui" / "static"


def test_index_loads_app_js_as_module() -> None:
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    tags = [t for t in re.findall(r"<script\b[^>]*>", html, re.IGNORECASE) if "app.js" in t]
    assert len(tags) == 1, tags
    assert re.search(r"""\btype\s*=\s*["']module["']""", tags[0], re.IGNORECASE)


def test_app_js_never_uses_inner_html() -> None:
    script = (STATIC / "app.js").read_text(encoding="utf-8")
    assert "innerhtml" not in script.lower()


def test_end_card_note_says_confirmed_by_human() -> None:
    """Abschnitt 9 (Version 1.4): „vom Menschen bestätigt“ statt „vom Modell gemeldet“."""
    script = (STATIC / "app.js").read_text(encoding="utf-8").lower()
    assert "vom menschen bestätigt" in script
    assert "meldung des modells" not in script
    assert "vom modell gemeldet" not in script
