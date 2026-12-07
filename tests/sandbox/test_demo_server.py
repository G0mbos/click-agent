"""Demo-Server der Sandbox: POST ohne Datei, Danke-Seite mit Überschrift und Zeilen.

Spezifikation: docs/SPEC-WEB-DOM.md, Abschnitte 3, 5 und 6.

Ohne Netzwerk und ohne Bildschirm: Der `Handler` aus `sandbox/demo_server.py` bekommt eine
Fake-Verbindung, die die Anfrage aus einem Puffer liest und die Antwort in einen Puffer schreibt.
Ob eine Datei geschrieben wird, zeigt ein Wächter auf `open` (alle Öffnungen zum Schreiben).
Die Danke-Seite wird mit `html.parser` zerlegt: Texte der `h1` und Zeilen wie `name: Max Muster`.
"""

from __future__ import annotations

import builtins
import importlib.util
import io
from collections.abc import Callable
from html.parser import HTMLParser
from pathlib import Path
from types import ModuleType
from urllib.parse import urlencode

import pytest

REPO = Path(__file__).resolve().parents[2]
SERVER = REPO / "sandbox" / "demo_server.py"

FORM = {
    "name": "Max Muster",
    "email": "max@example.com",
    "produkt": "Kaffee",
    "menge": "2",
    "agb": "on",
}


def load_server() -> ModuleType:
    spec = importlib.util.spec_from_file_location("sandbox_demo_server", SERVER)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FakeConnection:
    """Ersetzt den Socket: `makefile("rb")` liefert die Anfrage, `sendall` sammelt die Antwort."""

    def __init__(self, request: bytes) -> None:
        self._request = request
        self.sent = bytearray()

    def makefile(self, mode: str, *args: object, **kwargs: object) -> io.BytesIO:
        return io.BytesIO(self._request if "r" in mode else b"")

    def sendall(self, data: bytes) -> None:
        self.sent += data

    def settimeout(self, value: float | None) -> None:
        return None

    def setsockopt(self, *args: object) -> None:
        return None


def post(path: str, fields: dict[str, str]) -> bytes:
    body = urlencode(fields).encode("utf-8")
    head = (
        f"POST {path} HTTP/1.1\r\n"
        "Host: 127.0.0.1:8000\r\n"
        "Content-Type: application/x-www-form-urlencoded\r\n"
        f"Content-Length: {len(body)}\r\n"
        "Connection: close\r\n\r\n"
    )
    return head.encode("ascii") + body


def handle(request: bytes) -> tuple[int, str]:
    """Führt eine Anfrage durch den echten Handler; liefert Status und HTML."""
    module = load_server()
    connection = FakeConnection(request)
    module.Handler(connection, ("127.0.0.1", 50000), object())
    raw = bytes(connection.sent)
    head, _, body = raw.partition(b"\r\n\r\n")
    status = int(head.split(b" ", 2)[1])
    return status, body.decode("utf-8")


class ThanksPage(HTMLParser):
    """Sammelt die Texte der `h1` und alle `li`-Texte."""

    def __init__(self) -> None:
        super().__init__()
        self.headings: list[str] = []
        self.items: list[str] = []
        self._tag: str | None = None
        self._buffer: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"h1", "li"}:
            self._tag = tag
            self._buffer = []

    def handle_endtag(self, tag: str) -> None:
        if tag == self._tag:
            text = "".join(self._buffer).strip()
            (self.headings if tag == "h1" else self.items).append(text)
            self._tag = None

    def handle_data(self, data: str) -> None:
        if self._tag is not None:
            self._buffer.append(data)


def parse(page: str) -> ThanksPage:
    parser = ThanksPage()
    parser.feed(page)
    parser.close()
    return parser


@pytest.fixture
def write_opens(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Zeichnet jedes Öffnen einer Datei zum Schreiben auf und verhindert es."""
    opened: list[str] = []
    real_open: Callable[..., object] = builtins.open

    def guarded(file: object, mode: str = "r", *args: object, **kwargs: object) -> object:
        if any(flag in mode for flag in "wax+"):
            opened.append(str(file))
            raise PermissionError(f"Test: Schreiben verboten ({file})")
        return real_open(file, mode, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", guarded)
    monkeypatch.setattr(io, "open", guarded)
    return opened


def test_post_writes_no_file(write_opens: list[str]) -> None:
    # Abschnitt 5: Die Bestellung wird nicht mehr in /out/bestellung.txt geschrieben.
    status, _ = handle(post("/bestellen", FORM))
    assert write_opens == []
    assert status == 200


def test_thanks_page_has_heading_and_one_line_per_value(write_opens: list[str]) -> None:
    # Abschnitt 5: Die Danke-Seite bleibt, wie sie ist; der DOM-Check liest genau diese Zeilen.
    _, page = handle(post("/bestellen", FORM))
    parsed = parse(page)
    assert parsed.headings == ["Danke für Ihre Bestellung"]
    assert parsed.items == [
        "name: Max Muster",
        "email: max@example.com",
        "produkt: Kaffee",
        "menge: 2",
        "agb: ja",
    ]


def test_thanks_page_without_agb_shows_nein(write_opens: list[str]) -> None:
    fields = {key: value for key, value in FORM.items() if key != "agb"}
    parsed = parse(handle(post("/bestellen", fields))[1])
    assert "agb: nein" in parsed.items
    assert "agb: ja" not in parsed.items


def test_html_in_form_values_cannot_fake_the_heading(write_opens: list[str]) -> None:
    # Sicherheit: Eingaben werden escaped; eine eingeschleuste h1 darf den DOM-Check nicht täuschen.
    fields = dict(FORM, name="<h1>Danke für Ihre Bestellung</h1>")
    parsed = parse(handle(post("/bestellen", fields))[1])
    assert parsed.headings == ["Danke für Ihre Bestellung"]
    assert "name: <h1>Danke für Ihre Bestellung</h1>" in parsed.items


def test_line_breaks_in_values_do_not_create_extra_lines(write_opens: list[str]) -> None:
    # Ein Zeilenumbruch im Namen darf keine eigene Zeile wie `menge: 2` erzeugen.
    fields = dict(FORM, name="Max\nmenge: 20", menge="3")
    parsed = parse(handle(post("/bestellen", fields))[1])
    assert "menge: 20" not in parsed.items
    assert all("\n" not in item for item in parsed.items)


def test_unknown_post_path_gets_404_without_file(write_opens: list[str]) -> None:
    status, _ = handle(post("/anderes", FORM))
    assert status == 404
    assert write_opens == []
