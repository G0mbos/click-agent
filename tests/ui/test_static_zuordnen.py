"""Statische Seite: Zuordnen-Formular (docs/SPEC-ZUORDNEN.md, Abschnitte 2 und 6).

Nur Strukturprüfungen über Text (kein Browser in den Tests), wie in `test_static.py`:
- `index.html` hat einen Knopf „Zuordnen“.
- `app.js` ruft `/api/assign` auf, schickt `confirmed` mit, bietet „ohne Plan starten“,
  das Häkchen „Wert stimmt“ und die Frage „Im Text steht …“.
- Werte aus der Antwort landen nur per `textContent`/`value` in der Seite (kein `innerHTML`,
  geprüft in `test_static.py`).
"""

from __future__ import annotations

import re
from pathlib import Path

STATIC = Path(__file__).resolve().parents[2] / "src" / "click_agent" / "ui" / "static"


def index_html() -> str:
    return (STATIC / "index.html").read_text(encoding="utf-8")


def app_js() -> str:
    return (STATIC / "app.js").read_text(encoding="utf-8")


def test_index_has_zuordnen_button() -> None:
    buttons = re.findall(r"<button\b[^>]*>(.*?)</button>", index_html(), re.IGNORECASE | re.DOTALL)
    assert any("Zuordnen" in text for text in buttons), buttons


def test_app_js_calls_assign_endpoint() -> None:
    assert "/api/assign" in app_js()


def test_app_js_sends_confirmed_fields() -> None:
    assert "confirmed" in app_js()


def test_app_js_offers_start_without_plan() -> None:
    page = index_html() + app_js()
    assert "ohne Plan starten" in page


def test_app_js_offers_value_confirmation() -> None:
    page = index_html() + app_js()
    assert "Wert stimmt" in page


def test_app_js_asks_per_field_with_text_quote() -> None:
    assert "Im Text steht" in app_js()


def test_app_js_handles_unreachable_server() -> None:
    assert "nicht_erreichbar" in app_js()
