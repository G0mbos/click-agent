"""Demo-Server für die Sandbox: ein Bestellformular, nur Standardbibliothek."""

from __future__ import annotations

import html
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs

HOST = "127.0.0.1"
PORT = 8000
FORM = Path(__file__).with_name("form.html")
ORDER_FILE = Path("/out/bestellung.txt")
MAX_BODY = 10_000


class Handler(BaseHTTPRequestHandler):
    def _send(self, status: int, body: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        if self.path == "/":
            self._send(200, FORM.read_bytes())
        else:
            self._send(404, b"Nicht gefunden")

    def do_POST(self) -> None:
        if self.path != "/bestellen":
            self._send(404, b"Nicht gefunden")
            return
        length = min(int(self.headers.get("Content-Length", "0") or 0), MAX_BODY)
        data = parse_qs(self.rfile.read(length).decode("utf-8", "replace"))

        def field(name: str) -> str:
            return data.get(name, [""])[0].replace("\r", " ").replace("\n", " ").strip()

        values = {
            "name": field("name"),
            "email": field("email"),
            "produkt": field("produkt"),
            "menge": field("menge"),
            "agb": "ja" if "agb" in data else "nein",
        }
        ORDER_FILE.write_text(
            "".join(f"{key}={value}\n" for key, value in values.items()), encoding="utf-8"
        )
        items = "".join(
            f"<li>{html.escape(key)}: {html.escape(value)}</li>" for key, value in values.items()
        )
        page = (
            '<!doctype html><html lang="de"><head><meta charset="utf-8">'
            "<title>Danke</title></head>"
            '<body style="font-family:sans-serif;font-size:28px;margin:40px">'
            f"<h1>Danke für Ihre Bestellung</h1><ul>{items}</ul></body></html>"
        )
        self._send(200, page.encode())

    def log_message(self, format: str, *args: object) -> None:
        return


def main() -> None:
    HTTPServer((HOST, PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
