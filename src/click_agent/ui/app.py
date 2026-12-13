"""Webserver der Demo-Oberfläche (Spezifikation: docs/SPEC-DEMO-UI.md, Abschnitt 8 und 13).

Ein Prozess, ein Port: Seite, API, Server-Sent Events und ein WebSocket-Proxy zu x11vnc.
Sicherheit: Host-Allowlist, Origin-Prüfung für POST und WebSocket, nur JSON, keine CORS-Header.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import queue
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from pathlib import Path
from typing import Annotated

import anyio
import openai
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError
from starlette.applications import Starlette
from starlette.datastructures import Headers
from starlette.middleware import Middleware
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response, StreamingResponse
from starlette.routing import Mount, Route, WebSocketRoute
from starlette.staticfiles import StaticFiles
from starlette.types import ASGIApp, Receive, Scope, Send
from starlette.websockets import WebSocket, WebSocketDisconnect

from click_agent.assign import Assignment, CatalogEntry, check_start, clean_text
from click_agent.cli import TaskFile
from click_agent.model_choice import KEY_VARIABLES, MODEL_TITLES, ModelChoice
from click_agent.ui.plan import StartRequest, assigned_run_plan, build_run_plan
from click_agent.ui.session import RunSession, SessionBusy, Subscription

STATIC_DIR = Path(__file__).resolve().parent / "static"
PING_SECONDS = 15.0
_POLL_SECONDS = 0.5  # so lange blockiert ein Worker-Thread höchstens in `Subscription.get`
_CHUNK = 65536


class _ConfirmRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    request_id: int
    approved: bool


class _AnswerRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    request_id: int
    text: str = Field(min_length=1, max_length=2000)


class _AssignRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    goal: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


_ASSIGN_UNREACHABLE: dict[str, object] = {
    "status": "nicht_erreichbar",
    "plan": None,
    "template": None,
    "title": None,
    "fields": [],
}
_ASSIGN_FAILED: dict[str, object] = {
    "status": "fehler",
    "plan": None,
    "template": None,
    "title": None,
    "fields": [],
}
_UNREACHABLE = (openai.APIConnectionError, openai.APITimeoutError, openai.AuthenticationError)


def _error(status: int, message: str, **extra: object) -> JSONResponse:
    return JSONResponse({"ok": False, "error": message, **extra}, status_code=status)


def _field_names(error: ValidationError, model: type[BaseModel]) -> list[str]:
    """Namen der fehlerhaften Felder; nur bekannte Namen, nie Eingabewerte."""
    known = set(model.model_fields)
    names = {str(e["loc"][0]) for e in error.errors() if e["loc"] and e["loc"][0] in known}
    return sorted(names)


async def event_stream(sub: Subscription, ping_seconds: float) -> AsyncIterator[bytes]:
    """SSE-Strom: `id:`/`data:` pro Ereignis, alle `ping_seconds` ein Kommentar `: ping`.

    Endet nicht nach dem `end`-Ereignis; weitere Läufe folgen im selben Strom.
    """
    waited = 0.0
    while True:
        step = min(_POLL_SECONDS, ping_seconds - waited)
        try:
            event = await anyio.to_thread.run_sync(sub.get, step)
        except queue.Empty:
            waited += step
            if waited >= ping_seconds:
                waited = 0.0
                yield b": ping\n\n"
            continue
        waited = 0.0
        data = json.dumps(event, ensure_ascii=False)
        yield f"id: {event['id']}\ndata: {data}\n\n".encode()


class HostAllowlistMiddleware:
    """Host-Allowlist gegen DNS-Rebinding: fremder Host gibt 400.

    Gilt nur für HTTP. Der WebSocket ist durch die strengere Origin-Prüfung geschützt (ein
    Rebinding-Angreifer hat einen fremden Origin); so bleibt der Test-Client ohne echten Host
    nutzbar.
    """

    def __init__(self, app: ASGIApp, allowed_hosts: Sequence[str]) -> None:
        self._app = app
        self._hosts = frozenset(host.lower() for host in allowed_hosts)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            host = Headers(scope=scope).get("host", "").rsplit(":", 1)[0].lower()
            if host not in self._hosts:
                await Response("Invalid host header", status_code=400)(scope, receive, send)
                return
        await self._app(scope, receive, send)


def create_app(
    session: RunSession,
    templates: dict[str, TaskFile],
    *,
    allowed_hosts: Sequence[str],
    allowed_origins: Sequence[str],
    novnc_dir: Path,
    vnc_address: str,
    models: Sequence[ModelChoice] = ("claude-haiku-5-5",),
    catalog: Sequence[CatalogEntry] = (),
    assigner: Callable[[str], Assignment] | None = None,
) -> Starlette:
    origins = frozenset(allowed_origins)
    vnc_host, _, vnc_port = vnc_address.rpartition(":")

    async def guard(request: Request) -> Response | None:
        """Prüfungen für POST in der Reihenfolge Origin (403), Content-Type (415)."""
        if request.headers.get("origin") not in origins:
            return _error(403, "Origin nicht erlaubt.")
        media_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
        if media_type != "application/json":
            return _error(415, "Nur application/json ist erlaubt.")
        return None

    async def read_model[M: BaseModel](request: Request, model: type[M]) -> M | Response:
        try:
            return model.model_validate(await request.json())
        except ValidationError as error:
            return _error(422, "Ungültige Anfrage.", fields=_field_names(error, model))
        except ValueError:  # kein gültiges JSON
            return _error(422, "Ungültige Anfrage.", fields=[])

    def post(
        handler: Callable[[Request], Awaitable[Response]],
    ) -> Callable[[Request], Awaitable[Response]]:
        async def wrapped(request: Request) -> Response:
            rejected = await guard(request)
            return rejected if rejected is not None else await handler(request)

        return wrapped

    async def index(request: Request) -> Response:
        return FileResponse(STATIC_DIR / "index.html")

    async def list_templates(request: Request) -> Response:
        return JSONResponse(
            [
                {"name": name, "title": tpl.title or tpl.task.id, "goal": tpl.task.goal}
                for name, tpl in sorted(templates.items())
            ]
        )

    async def list_models(request: Request) -> Response:
        return JSONResponse([{"name": name, "title": MODEL_TITLES[name]} for name in models])

    @post
    async def start(request: Request) -> Response:
        parsed = await read_model(request, StartRequest)
        if isinstance(parsed, Response):
            return parsed
        template = templates.get(parsed.template)
        if template is None:
            return _error(422, "Ungültige Anfrage.", fields=["template"])
        if parsed.model not in models:
            return _error(
                400,
                f"Modell nicht verfügbar: {KEY_VARIABLES[parsed.model]} fehlt oder ist ungültig.",
            )
        run_plan = build_run_plan(template, parsed.template, parsed)
        if parsed.plan is not None:
            entry = next((e for e in catalog if e.name == parsed.plan.name), None)
            if entry is None or entry.template_name != parsed.template:
                return _error(422, "Ungültige Anfrage.", fields=["plan"])
            try:  # der Seite wird nicht vertraut: alles erneut prüfen (SPEC-ZUORDNEN, 6)
                values = check_start(entry, parsed.goal, parsed.plan.values, parsed.plan.confirmed)
                run_plan = assigned_run_plan(run_plan, entry, template, values)
            except ValueError:
                return _error(422, "Ungültige Anfrage.", fields=["plan"])
        try:
            session.start(run_plan)
        except SessionBusy:
            return _error(409, "Es läuft bereits ein Lauf.")
        return JSONResponse({"ok": True}, status_code=202)

    @post
    async def assign(request: Request) -> Response:
        parsed = await read_model(request, _AssignRequest)
        if isinstance(parsed, Response):
            return parsed
        try:
            clean_text(parsed.goal)
        except ValueError:
            return _error(422, "Ungültige Anfrage.", fields=["goal"])
        # Nie 500 und nie Text oder Werte in Antwort oder Log (SPEC-ZUORDNEN, 2).
        if assigner is None:
            return JSONResponse(_ASSIGN_UNREACHABLE)
        try:
            result = await anyio.to_thread.run_sync(assigner, parsed.goal)
        except _UNREACHABLE:
            return JSONResponse(_ASSIGN_UNREACHABLE)
        except Exception:
            return JSONResponse(_ASSIGN_FAILED)
        template = templates.get(result.template) if result.template is not None else None
        if result.status == "ok" and template is None:
            return JSONResponse(_ASSIGN_FAILED)
        return JSONResponse(
            {
                "status": result.status,
                "plan": result.plan,
                "template": result.template,
                "title": None if template is None else template.title or template.task.id,
                "fields": [
                    {
                        "name": f.name,
                        "beschreibung": f.beschreibung,
                        "value": f.value,
                        "raw": f.raw,
                        "issue": f.issue,
                    }
                    for f in result.fields
                ],
            }
        )

    @post
    async def stop(request: Request) -> Response:
        session.stop()
        return JSONResponse({"ok": True}, status_code=202)

    @post
    async def confirm(request: Request) -> Response:
        parsed = await read_model(request, _ConfirmRequest)
        if isinstance(parsed, Response):
            return parsed
        if not session.answer(parsed.request_id, parsed.approved):
            return _error(409, "Keine passende offene Rückfrage.")
        return JSONResponse({"ok": True})

    @post
    async def answer(request: Request) -> Response:
        parsed = await read_model(request, _AnswerRequest)
        if isinstance(parsed, Response):
            return parsed
        if not session.answer_text(parsed.request_id, parsed.text):
            return _error(409, "Keine passende offene Rückfrage.")
        return JSONResponse({"ok": True})

    async def events(request: Request) -> Response:
        sub = session.subscribe()

        async def stream() -> AsyncIterator[bytes]:
            try:
                async for chunk in event_stream(sub, PING_SECONDS):
                    yield chunk
            finally:
                session.unsubscribe(sub)

        return StreamingResponse(
            stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    async def vnc(websocket: WebSocket) -> None:
        if websocket.headers.get("origin") not in origins:
            await websocket.close(code=1008)  # vor `accept`
            return
        try:
            reader, writer = await asyncio.open_connection(vnc_host, int(vnc_port))
        except OSError:
            await websocket.close(code=1011)
            return
        subprotocol = "binary" if "binary" in websocket.scope.get("subprotocols", []) else None
        await websocket.accept(subprotocol=subprotocol)

        async def to_vnc() -> None:
            try:
                async for data in websocket.iter_bytes():
                    writer.write(data)
                    await writer.drain()
            except (WebSocketDisconnect, ConnectionError):
                return

        async def to_browser() -> None:
            try:
                while data := await reader.read(_CHUNK):
                    await websocket.send_bytes(data)
            except (WebSocketDisconnect, ConnectionError, RuntimeError):
                return

        try:
            async with anyio.create_task_group() as group:

                async def run(work: Callable[[], Awaitable[None]]) -> None:
                    await work()
                    group.cancel_scope.cancel()  # schließt eine Seite, wird auch die andere beendet

                group.start_soon(run, to_vnc)
                group.start_soon(run, to_browser)
        finally:
            writer.close()
            with contextlib.suppress(RuntimeError, WebSocketDisconnect):  # schon zu
                await websocket.close()

    return Starlette(
        routes=[
            Route("/", index),
            Route("/api/templates", list_templates),
            Route("/api/models", list_models),
            Route("/api/start", start, methods=["POST"]),
            Route("/api/assign", assign, methods=["POST"]),
            Route("/api/stop", stop, methods=["POST"]),
            Route("/api/confirm", confirm, methods=["POST"]),
            Route("/api/answer", answer, methods=["POST"]),
            Route("/api/events", events),
            WebSocketRoute("/vnc", vnc),
            Mount("/static", StaticFiles(directory=STATIC_DIR), name="static"),
            Mount("/novnc", StaticFiles(directory=novnc_dir, check_dir=False), name="novnc"),
        ],
        middleware=[Middleware(HostAllowlistMiddleware, allowed_hosts=allowed_hosts)],
    )
