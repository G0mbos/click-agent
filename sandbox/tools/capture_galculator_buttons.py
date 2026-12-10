"""Misst die Tasten des galculator über AT-SPI und macht einen Screenshot (einmalig).

Zweck: Referenzdaten für tests/e2e/test_gui_owl_calibration.py (SPEC-GUI-OWL-ADAPTER, 10).
Das Skript läuft IM Container mit dem System-python3 (Paket python3-gi), nicht mit dem Projekt-venv.
Es schreibt nach <Ausgabeordner>: galculator-1280x800.png und galculator-buttons.json
(Liste von {label, left, top, width, height}, alles ganze Zahlen in Bildschirmpixeln).
Tasten ohne Namen oder mit doppeltem Namen werden weggelassen und im Log gemeldet.

Aufruf (Git Bash im Repo-Wurzelordner; Image vorher bauen:
docker build -t click-agent-sandbox -f sandbox/Dockerfile .):

  mkdir -p out/calibration && MSYS_NO_PATHCONV=1 docker run --rm --user root \
    --entrypoint bash -v "$(pwd -W):/repo" -v "$(pwd -W)/out/calibration:/out" \
    click-agent-sandbox -c '
      set -e
      apt-get update -qq && apt-get install -y -qq --no-install-recommends \
        at-spi2-core python3-gi gir1.2-atspi-2.0 dbus-x11 >/dev/null
      export DISPLAY=:99 NO_AT_BRIDGE=0 GTK_MODULES=gail:atk-bridge GSETTINGS_BACKEND=memory
      Xvfb :99 -screen 0 1280x800x24 -nolisten tcp & sleep 2
      exec dbus-run-session -- bash -c "
        openbox >/dev/null 2>&1 &
        /usr/libexec/at-spi-bus-launcher --launch-immediately >/dev/null 2>&1 &
        sleep 2
        xdotool mousemove 100 100 click 1
        galculator >/dev/null 2>&1 &
        sleep 3
        exec /usr/bin/python3 /repo/sandbox/tools/capture_galculator_buttons.py /out"'

Windows ohne Git Bash: `$(pwd -W)` durch den absoluten Pfad ersetzen (z. B. D:/bsd421).
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import gi

gi.require_version("Atspi", "2.0")
from gi.repository import Atspi  # noqa: E402

SCREEN_W = 1280
SCREEN_H = 800
APP_NAME = "galculator"
PNG_NAME = "galculator-1280x800.png"
JSON_NAME = "galculator-buttons.json"


def find_app() -> object:
    desktop = Atspi.get_desktop(0)
    for i in range(desktop.get_child_count()):
        app = desktop.get_child_at_index(i)
        if app is not None and (app.get_name() or "").lower() == APP_NAME:
            return app
    raise SystemExit("galculator nicht im AT-SPI-Baum gefunden")


def walk(node: object, found: list[object]) -> None:
    # galculator meldet seine Tasten als TOGGLE_BUTTON (GtkToggleButton), nicht als PUSH_BUTTON.
    if node.get_role() in (Atspi.Role.PUSH_BUTTON, Atspi.Role.TOGGLE_BUTTON):
        states = node.get_state_set()
        if states.contains(Atspi.StateType.SHOWING) and states.contains(Atspi.StateType.VISIBLE):
            found.append(node)
    for i in range(node.get_child_count()):
        child = node.get_child_at_index(i)
        if child is not None:
            walk(child, found)


def collect(app: object) -> list[dict[str, int | str]]:
    nodes: list[object] = []
    walk(app, nodes)
    names = [(n.get_name() or "").strip() for n in nodes]
    result: list[dict[str, int | str]] = []
    for node, name in zip(nodes, names, strict=True):
        ext = node.get_extents(Atspi.CoordType.SCREEN)
        if not name:
            print(f"WEGGELASSEN (leerer Name): {ext.x},{ext.y} {ext.width}x{ext.height}")
            continue
        if names.count(name) > 1:
            print(f"WEGGELASSEN (doppelter Name): {name!r} bei {ext.x},{ext.y}")
            continue
        left, top, width, height = int(ext.x), int(ext.y), int(ext.width), int(ext.height)
        if left < 0 or top < 0 or left + width > SCREEN_W or top + height > SCREEN_H:
            print(f"WEGGELASSEN (ausserhalb 1280x800): {name!r} {left},{top} {width}x{height}")
            continue
        result.append({"label": name, "left": left, "top": top, "width": width, "height": height})
    return result


def main() -> None:
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "/out")
    out.mkdir(parents=True, exist_ok=True)
    buttons = collect(find_app())
    (out / JSON_NAME).write_text(
        json.dumps(buttons, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    # Feste Argumente, nur der Ausgabepfad variiert; einmaliges Werkzeug im Wegwerf-Container.
    subprocess.run(  # noqa: S603
        ["/usr/bin/import", "-window", "root", f"png:{out / PNG_NAME}"], check=True
    )
    print(f"{len(buttons)} Tasten: {[b['label'] for b in buttons]}")


if __name__ == "__main__":
    main()
