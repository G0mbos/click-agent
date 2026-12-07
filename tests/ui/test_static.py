"""Statische Seite (docs/SPEC-DEMO-UI.md, Abschnitte 9 und 11.8).

Nur die zwei Prüfungen aus 11.8: `index.html` lädt `app.js` als ES-Modul, und `app.js` enthält kein
`innerHTML` (Ereignistexte nur per `textContent`).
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
