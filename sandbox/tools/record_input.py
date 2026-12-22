"""Zeichnet Maus- und Tastatureingaben über die X11-RECORD-Extension auf (Baustein 20).

Läuft IM Container mit dem System-python3 (Paket python3-xlib), nicht mit dem Projekt-venv.
Schreibt nach <Ausgabeordner>: events.jsonl (eine Zeile je Ereignis, Format RawEvent in
src/click_agent/recording.py), sNNN.png (Bildschirm bei jedem Klick mit Taste 1 bis 5) und
`done` am Ende. Beendet sauber bei SIGTERM und SIGINT. Kein Modell, nur Mechanik.

Aufruf: record_input.py --out /out/record [--display :99]
"""

from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

from Xlib import XK, X, display
from Xlib.ext import record
from Xlib.protocol import rq

PID_FILE = Path("/tmp/record_input.pid")  # noqa: S108  (Pfad im Container)
READY_FILE = Path("/tmp/record_ready")  # noqa: S108  (Pfad im Container)

SHIFT, LOCK, CONTROL, MOD1, MOD2, MOD4, MOD5 = 0x01, 0x02, 0x04, 0x08, 0x10, 0x40, 0x80
CLICK_BUTTONS = {1, 3}  # Klicks, zu denen ein Bild gehört (Scrollen braucht keins)

XK.load_keysym_group("latin1")
XK.load_keysym_group("latin2")
XK.load_keysym_group("miscellany")
XK.load_keysym_group("xkb")
XK.load_keysym_group("xf86")


# Namen wie xev/xdotool; python-xlib hat keine Tabelle für latin9 (Euro), und
# keysym_to_string liefert Zeichen statt Namen. Bei Alias-Namen gelten diese:
PREFERRED_NAMES = {
    0x20AC: "EuroSign",
    0xFF55: "Page_Up",
    0xFF56: "Page_Down",
    0x27: "apostrophe",
    0x60: "grave",
}


def _build_names() -> dict[int, str]:
    names: dict[int, str] = {}
    for attribute in sorted(dir(XK)):
        value = getattr(XK, attribute)
        if attribute.startswith("XK_") and isinstance(value, int):
            names.setdefault(value, attribute[3:])
    return {**names, **PREFERRED_NAMES}


KEYSYM_NAMES = _build_names()


def keysym_name(keysym: int) -> str | None:
    return KEYSYM_NAMES.get(keysym)


def resolve_keysym(disp: display.Display, keycode: int, state: int) -> str | None:
    """Keysym der Taste mit Shift-, AltGr- und Num-Zustand (Level wie bei der X-Tastatur)."""
    base = disp.keycode_to_keysym(keycode, 0)
    shifted = bool(state & SHIFT)
    base_name = keysym_name(base) or ""
    if base_name.startswith("KP_"):
        shifted = bool(state & MOD2) != shifted  # Num-Lock dreht die Ebene des Ziffernblocks
    else:
        upper = disp.keycode_to_keysym(keycode, 1)
        if state & LOCK and base != upper and 0x61 <= base <= 0x7A:
            shifted = not shifted  # Caps-Lock wirkt nur auf Buchstaben
    index = (2 if state & MOD5 else 0) + (1 if shifted else 0)
    keysym = disp.keycode_to_keysym(keycode, index)
    if keysym == 0 and index:
        keysym = disp.keycode_to_keysym(keycode, index & 2)
    return keysym_name(keysym) if keysym else None


def modifiers_from(state: int) -> list[str]:
    pairs = ((CONTROL, "ctrl"), (MOD1, "alt"), (SHIFT, "shift"), (MOD4, "super"))
    return [name for mask, name in pairs if state & mask]


class Recorder:
    def __init__(self, out: Path, display_name: str) -> None:
        self.out = out
        self.start = time.monotonic()
        self.images = 0
        self.captures: list[subprocess.Popen[bytes]] = []
        self.display_name = display_name
        self.data = display.Display(display_name)
        self.control = display.Display(display_name)
        self.events = (out / "events.jsonl").open("w", encoding="utf-8")

    def write(self, data: dict[str, object]) -> None:
        data["t"] = round(time.monotonic() - self.start, 3)
        self.events.write(json.dumps(data, ensure_ascii=False) + "\n")
        self.events.flush()

    def capture(self) -> str:
        """Startet den Screenshot sofort (ohne zu warten); gibt den Dateinamen zurück."""
        self.images += 1
        name = f"s{self.images:03d}.png"
        process = subprocess.Popen(  # noqa: S603  (feste Argumente, keine Shell)
            ["import", "-window", "root", f"png:{self.out / name}"],  # noqa: S607
            env={**os.environ, "DISPLAY": self.display_name},
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        self.captures.append(process)
        return name

    def on_event(self, event: object) -> None:
        kind = event.type
        state = event.state
        if kind == X.ButtonPress:
            button = event.detail
            image = self.capture() if button in CLICK_BUTTONS else None
            data: dict[str, object] = {
                "kind": "press",
                "x": max(event.root_x, 0),
                "y": max(event.root_y, 0),
                "button": button,
            }
            if image is not None:
                data["bild"] = image
            self.write(data)
        elif kind == X.KeyPress:
            keysym = resolve_keysym(self.data, event.detail, state)
            if keysym is not None:
                self.write({"kind": "key", "keysym": keysym, "modifiers": modifiers_from(state)})

    def handler(self, reply: object) -> None:
        if reply.category != record.FromServer or reply.client_swapped:
            return
        data = reply.data
        while len(data):
            event, data = rq.EventField(None).parse_binary_value(
                data, self.data.display, None, None
            )
            self.on_event(event)

    def run(self) -> None:
        context = self.data.record_create_context(
            0,
            [record.AllClients],
            [
                {
                    "core_requests": (0, 0),
                    "core_replies": (0, 0),
                    "ext_requests": (0, 0, 0, 0),
                    "ext_replies": (0, 0, 0, 0),
                    "delivered_events": (0, 0),
                    "device_events": (X.KeyPress, X.ButtonPress),
                    "errors": (0, 0),
                    "client_started": False,
                    "client_died": False,
                }
            ],
        )

        def stop(_signum: int, _frame: object) -> None:
            self.control.record_disable_context(context)
            self.control.flush()

        signal.signal(signal.SIGTERM, stop)
        signal.signal(signal.SIGINT, stop)
        READY_FILE.write_text("ok\n", encoding="utf-8")
        try:
            self.data.record_enable_context(context, self.handler)
        finally:
            self.data.record_free_context(context)
            for process in self.captures:
                process.wait(timeout=30)
            self.events.close()
            (self.out / "done").write_text("ok\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--display", default=os.environ.get("DISPLAY", ":99"))
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    PID_FILE.write_text(f"{os.getpid()}\n", encoding="utf-8")
    Recorder(args.out, args.display).run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
