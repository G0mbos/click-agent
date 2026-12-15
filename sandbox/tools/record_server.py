"""noVNC im Browser mit Eingabe für die Vorführung (Baustein 20, nur im Aufnahmemodus).

Eine Seite `/vnc.html` (noVNC ohne `viewOnly`), die Skripte unter `/novnc/` und ein
WebSocket-Proxy `/vnc` zu x11vnc (127.0.0.1:5900). Der Container veröffentlicht den Port nur auf
127.0.0.1 des Hosts. Schutz gegen fremde Seiten: der Host-Header muss 127.0.0.1 oder localhost
sein, und der Origin des WebSockets muss zum Host-Header passen.

Läuft mit dem Projekt-venv (starlette, uvicorn). Aufruf: record_server.py [--port 6080]
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
from pathlib import Path

import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import HTMLResponse, Response
from starlette.routing import Mount, Route, WebSocketRoute
from starlette.staticfiles import StaticFiles
from starlette.websockets import WebSocket, WebSocketDisconnect

NOVNC = Path("/opt/novnc")
HOSTS = {"127.0.0.1", "localhost"}

PAGE = """<!doctype html>
<html lang="de"><head><meta charset="utf-8"><title>Vorführung aufzeichnen</title>
<style>html,body,#screen{margin:0;height:100%;background:#222}</style></head>
<body><div id="screen"></div>
<script type="module">
import RFB from '/novnc/core/rfb.js';
const scheme = location.protocol === 'https:' ? 'wss' : 'ws';
const rfb = new RFB(document.getElementById('screen'), `${scheme}://${location.host}/vnc`);
rfb.viewOnly = false;
rfb.scaleViewport = false;
rfb.resizeSession = false;
rfb.focusOnClick = true;
</script></body></html>
"""


def _host_ok(host_header: str) -> bool:
    return host_header.rsplit(":", 1)[0].lower() in HOSTS


async def page(request: Request) -> Response:
    if not _host_ok(request.headers.get("host", "")):
        return Response("Invalid host header", status_code=400)
    return HTMLResponse(PAGE)


async def vnc(websocket: WebSocket) -> None:
    host = websocket.headers.get("host", "")
    if not _host_ok(host) or websocket.headers.get("origin") != f"http://{host}":
        await websocket.close(code=1008)
        return
    try:
        reader, writer = await asyncio.open_connection("127.0.0.1", 5900)
    except OSError:
        await websocket.close(code=1011)
        return
    subprotocol = "binary" if "binary" in websocket.scope.get("subprotocols", []) else None
    await websocket.accept(subprotocol=subprotocol)

    async def to_vnc() -> None:
        with contextlib.suppress(WebSocketDisconnect, ConnectionError):
            async for data in websocket.iter_bytes():
                writer.write(data)
                await writer.drain()

    async def to_browser() -> None:
        with contextlib.suppress(WebSocketDisconnect, ConnectionError, RuntimeError):
            while data := await reader.read(65536):
                await websocket.send_bytes(data)

    tasks = [asyncio.create_task(to_vnc()), asyncio.create_task(to_browser())]
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for task in tasks:
            task.cancel()
        writer.close()
        with contextlib.suppress(RuntimeError, WebSocketDisconnect):
            await websocket.close()


app = Starlette(
    routes=[
        Route("/vnc.html", page),
        Route("/", page),
        WebSocketRoute("/vnc", vnc),
        Mount("/novnc", StaticFiles(directory=NOVNC, check_dir=False), name="novnc"),
    ]
)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=6080)
    args = parser.parse_args()
    # 0.0.0.0 im Container: Docker veröffentlicht den Port nur auf 127.0.0.1 des Hosts.
    uvicorn.run(app, host="0.0.0.0", port=args.port, log_level="warning")  # noqa: S104


if __name__ == "__main__":
    main()
