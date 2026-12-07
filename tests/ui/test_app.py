"""Webserver (docs/SPEC-DEMO-UI.md, Abschnitte 8 und 11.6, 11.7).

TestClient von Starlette (nutzt httpx2), kein echter Server, kein Modell. Einzige Netzwerkstelle:
ein lokaler Fake-TCP-Server auf 127.0.0.1, Port 0, als VNC-Gegenstelle für den WebSocket-Proxy.
Alles, was blockieren könnte, läuft in Daemon-Threads mit Timeout.
"""

from __future__ import annotations

import asyncio
import json
import queue
import re
import socket
import threading
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from ui_fakes import (
    EDITOR_GOAL,
    WAIT,
    WEB_GOAL,
    FakeRunnerFactory,
    Script,
    blocking,
    confirming,
    drain,
    emit,
    plan,
    recorded,
    session,
    templates,
    until,
)
from ui_fakes import result as result_ok

from click_agent.core.runner import RunResult
from click_agent.core.state_machine import RunEvent, RunState
from click_agent.domain.actions import Click, Point
from click_agent.ui.app import create_app, event_stream
from click_agent.ui.session import RunnerHooks, RunSession

BASE = "http://localhost:8080"
ORIGIN = {"origin": "http://localhost:8080"}
BANNER = b"RFB 003.008\n"
END = re.compile(r'"type":\s*"end"')
# Markanter Test-Key (Abschnitt 11.7).
# gitleaks:allow (Test-Dummy, kein echter Key)
DUMMY_KEY = "sk-ant-api03-UIDEMOLEAKCHECK0000000000000000000000000000"  # gitleaks:allow


# --- Fake-VNC-Server ------------------------------------------------------------------------------


@dataclass
class FakeVnc:
    """Nimmt eine Verbindung an, sendet das RFB-Banner und protokolliert empfangene Bytes."""

    port: int = 0
    received: queue.Queue[bytes] = field(default_factory=queue.Queue)
    to_send: queue.Queue[bytes | None] = field(default_factory=queue.Queue)
    closed_by_peer: threading.Event = field(default_factory=threading.Event)
    connections: int = 0
    _sock: socket.socket | None = None

    def start(self) -> None:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.bind(("127.0.0.1", 0))
        sock.listen(1)
        sock.settimeout(WAIT)
        self._sock = sock
        self.port = sock.getsockname()[1]
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self) -> None:
        assert self._sock is not None
        try:
            conn, _ = self._sock.accept()
        except OSError:
            return
        self.connections += 1
        conn.settimeout(0.05)
        with conn:
            conn.sendall(BANNER)
            deadline_loops = int(WAIT / 0.05) * 2
            for _ in range(deadline_loops):
                try:
                    outgoing = self.to_send.get_nowait()
                except queue.Empty:
                    outgoing = b""
                if outgoing is None:
                    return  # Server schließt
                if outgoing:
                    conn.sendall(outgoing)
                try:
                    data = conn.recv(4096)
                except TimeoutError:
                    continue
                except OSError:
                    self.closed_by_peer.set()
                    return
                if not data:
                    self.closed_by_peer.set()
                    return
                self.received.put(data)

    def stop(self) -> None:
        if self._sock is not None:
            self._sock.close()

    @property
    def address(self) -> str:
        return f"127.0.0.1:{self.port}"


def collect(source: queue.Queue[bytes], size: int) -> bytes:
    data = b""
    while len(data) < size:
        data += source.get(timeout=WAIT)
    return data


def in_thread(work: Callable[[], None]) -> None:
    """Führt `work` mit Timeout aus; Ausnahmen werden im Test erneut geworfen."""
    errors: list[BaseException] = []

    def target() -> None:
        try:
            work()
        except BaseException as exc:  # an den Test weiterreichen
            errors.append(exc)

    thread = threading.Thread(target=target, daemon=True)
    thread.start()
    thread.join(WAIT * 2)
    assert not thread.is_alive(), "WebSocket-Ablauf hängt"
    if errors:
        raise errors[0]


# --- App-Aufbau -----------------------------------------------------------------------------------


@dataclass
class Env:
    client: TestClient
    session: RunSession
    factory: FakeRunnerFactory
    novnc: Path
    vnc: FakeVnc


@pytest.fixture
def make_env(tmp_path: Path) -> Iterator[Callable[[Script | None], Env]]:
    releases: list[threading.Event] = []
    servers: list[FakeVnc] = []

    def build(script: Script | None = None) -> Env:
        if script is None:
            release = threading.Event()
            releases.append(release)
            script = blocking(release)
        run_session, factory = session(script)
        novnc = tmp_path / "novnc"
        (novnc / "core").mkdir(parents=True, exist_ok=True)
        (novnc / "core" / "rfb.js").write_bytes(b"export default class RFB {}\n")
        (tmp_path / "geheim.txt").write_text("GEHEIMER-INHALT", encoding="utf-8")
        vnc = FakeVnc()
        vnc.start()
        servers.append(vnc)
        app = create_app(
            run_session,
            templates(),
            allowed_hosts=["localhost", "127.0.0.1"],
            allowed_origins=["http://localhost:8080", "http://127.0.0.1:8080"],
            novnc_dir=novnc,
            vnc_address=vnc.address,
        )
        client = TestClient(app, base_url=BASE)
        return Env(client, run_session, factory, novnc, vnc)

    yield build
    for release in releases:
        release.set()
    for server in servers:
        server.stop()


@pytest.fixture
def env(make_env: Callable[[Script | None], Env]) -> Env:
    return make_env(None)


def start_body(goal: str = EDITOR_GOAL, name: str = "editor", cost: str = "0.10") -> dict[str, str]:
    return {"template": name, "goal": goal, "max_cost_usd": cost}


# --- Host-Allowlist -------------------------------------------------------------------------------


def test_foreign_host_gets_400(env: Env) -> None:
    client = TestClient(env.client.app, base_url="http://evil.example:8080")
    assert client.get("/api/templates").status_code == 400


@pytest.mark.parametrize("host", ["localhost:8080", "127.0.0.1:8080"])
def test_allowed_hosts_are_served(env: Env, host: str) -> None:
    client = TestClient(env.client.app, base_url=f"http://{host}")
    assert client.get("/api/templates").status_code == 200


# --- Origin und Content-Type ----------------------------------------------------------------------


POSTS: list[tuple[str, dict[str, object]]] = [
    ("/api/start", dict(start_body())),
    ("/api/stop", {}),
    ("/api/confirm", {"request_id": 1, "approved": True}),
    ("/api/answer", {"request_id": 1, "text": "Konto 42"}),  # docs/SPEC-RUECKFRAGE.md, 1
]


@pytest.mark.parametrize(("path", "body"), POSTS)
def test_post_without_origin_gets_403(env: Env, path: str, body: dict[str, object]) -> None:
    assert env.client.post(path, json=body).status_code == 403


@pytest.mark.parametrize(("path", "body"), POSTS)
@pytest.mark.parametrize("origin", ["http://evil.example", "http://localhost:9999", "null"])
def test_post_with_foreign_origin_gets_403(
    env: Env, path: str, body: dict[str, object], origin: str
) -> None:
    response = env.client.post(path, json=body, headers={"origin": origin})
    assert response.status_code == 403


def test_rejected_start_does_not_run(env: Env) -> None:
    env.client.post("/api/start", json=start_body(), headers={"origin": "http://evil.example"})
    env.client.post("/api/start", json=start_body())
    assert env.factory.plans == []


@pytest.mark.parametrize(("path", "body"), POSTS)
@pytest.mark.parametrize(
    "content_type", ["text/plain", "application/x-www-form-urlencoded", "multipart/form-data"]
)
def test_post_with_wrong_content_type_gets_415(
    env: Env, path: str, body: dict[str, object], content_type: str
) -> None:
    response = env.client.post(
        path,
        content=json.dumps(body).encode(),
        headers={**ORIGIN, "content-type": content_type},
    )
    assert response.status_code == 415


def test_post_without_content_type_gets_415(env: Env) -> None:
    response = env.client.post(
        "/api/start", content=json.dumps(start_body()).encode(), headers=ORIGIN
    )
    assert response.status_code == 415


def test_second_allowed_origin_is_accepted(env: Env) -> None:
    response = env.client.post("/api/stop", json={}, headers={"origin": "http://127.0.0.1:8080"})
    assert response.status_code == 202


def test_no_cors_headers(env: Env) -> None:
    responses = [
        env.client.get("/api/templates", headers=ORIGIN),
        env.client.post("/api/stop", json={}, headers=ORIGIN),
        env.client.options(
            "/api/start", headers={**ORIGIN, "access-control-request-method": "POST"}
        ),
    ]
    for response in responses:
        assert not any(h.lower().startswith("access-control-") for h in response.headers)


# --- Start, Stopp, Rückfrage ----------------------------------------------------------------------


def test_start_gets_202_and_runs_the_plan(env: Env) -> None:
    response = env.client.post("/api/start", json=start_body(cost="0.05"), headers=ORIGIN)
    assert response.status_code == 202
    assert response.json() == {"ok": True}
    assert env.factory.started.wait(WAIT)
    run_plan = env.factory.plans[0]
    assert run_plan.verified is True
    assert str(run_plan.budget.max_cost_usd) in {"0.05", "0.050"}


def test_second_start_gets_409(env: Env) -> None:
    assert env.client.post("/api/start", json=start_body(), headers=ORIGIN).status_code == 202
    assert env.factory.started.wait(WAIT)
    assert env.client.post("/api/start", json=start_body(), headers=ORIGIN).status_code == 409
    assert len(env.factory.plans) == 1


@pytest.mark.parametrize(
    "body",
    [
        start_body(name="gibtsnicht"),
        start_body(goal=""),
        start_body(goal="x" * 501),
        start_body(cost="0"),
        start_body(cost="0.31"),
        {**start_body(), "max_steps": 99},
        {"goal": EDITOR_GOAL, "max_cost_usd": "0.10"},
    ],
)
def test_invalid_start_gets_422(env: Env, body: dict[str, object]) -> None:
    response = env.client.post("/api/start", json=body, headers=ORIGIN)
    assert response.status_code == 422
    assert env.factory.plans == []


@pytest.mark.parametrize(
    "body",
    [
        start_body(name="VORLAGE-MARKER-123"),
        start_body(goal="ZIEL-MARKER-456" + "x" * 500),
        start_body(goal="ZIEL-MARKER-789", cost="9.87654"),
        {**start_body(goal="ZIEL-MARKER-000"), "FELD-MARKER-111": "WERT-MARKER-222"},
    ],
)
def test_422_message_does_not_echo_input_values(env: Env, body: dict[str, object]) -> None:
    response = env.client.post("/api/start", json=body, headers=ORIGIN)
    assert response.status_code == 422
    for marker in ("VORLAGE-MARKER", "ZIEL-MARKER", "9.87654", "WERT-MARKER"):
        assert marker not in response.text


def test_cost_as_json_number_gets_422(env: Env) -> None:
    body = {"template": "editor", "goal": EDITOR_GOAL, "max_cost_usd": 0.1}
    assert env.client.post("/api/start", json=body, headers=ORIGIN).status_code == 422
    assert env.factory.plans == []


# --- Reihenfolge der Prüfungen (Abschnitt 13.14): Host, Origin, Content-Type, JSON ----------------


def test_foreign_host_wins_over_missing_origin_and_content_type(env: Env) -> None:
    client = TestClient(env.client.app, base_url="http://evil.example:8080")
    response = client.post("/api/start", content=b"x", headers={"content-type": "text/plain"})
    assert response.status_code == 400


def test_foreign_origin_wins_over_wrong_content_type(env: Env) -> None:
    response = env.client.post(
        "/api/start",
        content=b"{kein json",
        headers={"origin": "http://evil.example", "content-type": "text/plain"},
    )
    assert response.status_code == 403


def test_missing_origin_wins_over_wrong_content_type(env: Env) -> None:
    response = env.client.post(
        "/api/start", content=b"{kein json", headers={"content-type": "text/plain"}
    )
    assert response.status_code == 403


def test_wrong_content_type_wins_over_invalid_json(env: Env) -> None:
    response = env.client.post(
        "/api/start", content=b"{kein json", headers={**ORIGIN, "content-type": "text/plain"}
    )
    assert response.status_code == 415


def test_invalid_json_gets_422(env: Env) -> None:
    response = env.client.post(
        "/api/start", content=b"{kein json", headers={**ORIGIN, "content-type": "application/json"}
    )
    assert response.status_code == 422


def test_stop_gets_202_without_run(env: Env) -> None:
    assert env.client.post("/api/stop", json={}, headers=ORIGIN).status_code == 202


def test_stop_reaches_the_session(make_env: Callable[[Script | None], Env]) -> None:
    answers: list[bool] = []
    e = make_env(confirming(answers))
    sub = e.session.subscribe()
    assert e.client.post("/api/start", json=start_body(), headers=ORIGIN).status_code == 202
    until(sub, "confirm_request")
    assert e.client.post("/api/stop", json={}, headers=ORIGIN).status_code == 202
    done = until(sub, "confirm_done")[-1]
    assert done["by"] == "stop"
    assert answers == [False]


def test_confirm_without_open_request_gets_409(env: Env) -> None:
    response = env.client.post(
        "/api/confirm", json={"request_id": 1, "approved": True}, headers=ORIGIN
    )
    assert response.status_code == 409


def test_confirm_with_open_request_gets_200(make_env: Callable[[Script | None], Env]) -> None:
    answers: list[bool] = []
    e = make_env(confirming(answers))
    sub = e.session.subscribe()
    e.client.post("/api/start", json=start_body(), headers=ORIGIN)
    request_id = until(sub, "confirm_request")[-1]["request_id"]
    assert isinstance(request_id, int)
    wrong = e.client.post(
        "/api/confirm", json={"request_id": request_id + 1, "approved": True}, headers=ORIGIN
    )
    assert wrong.status_code == 409
    right = e.client.post(
        "/api/confirm", json={"request_id": request_id, "approved": True}, headers=ORIGIN
    )
    assert right.status_code == 200
    until(sub, "end")
    assert answers == [True]


# --- Antwort auf ask_human (docs/SPEC-RUECKFRAGE.md, Abschnitt 1) ------------------------------


def asking(answers: list[str | None]) -> Script:
    def script(hooks: RunnerHooks) -> RunResult:
        answers.append(hooks.human.ask("Welches Konto?"))
        return result_ok()

    return script


def test_answer_with_open_request_gets_200(make_env: Callable[[Script | None], Env]) -> None:
    answers: list[str | None] = []
    e = make_env(asking(answers))
    sub = e.session.subscribe()
    e.client.post("/api/start", json=start_body(), headers=ORIGIN)
    request_id = until(sub, "input_request")[-1]["request_id"]
    assert isinstance(request_id, int)
    response = e.client.post(
        "/api/answer", json={"request_id": request_id, "text": "Konto 42"}, headers=ORIGIN
    )
    assert response.status_code == 200
    until(sub, "end")
    assert answers == ["Konto 42"]


@pytest.mark.parametrize("text", ["", "x" * 2001], ids=["leer", "zu-lang"])
def test_answer_with_invalid_text_gets_422_and_keeps_waiting(
    make_env: Callable[[Script | None], Env], text: str
) -> None:
    answers: list[str | None] = []
    e = make_env(asking(answers))
    sub = e.session.subscribe()
    e.client.post("/api/start", json=start_body(), headers=ORIGIN)
    request_id = until(sub, "input_request")[-1]["request_id"]
    assert isinstance(request_id, int)
    response = e.client.post(
        "/api/answer", json={"request_id": request_id, "text": text}, headers=ORIGIN
    )
    assert response.status_code == 422
    assert answers == []
    ok = e.client.post(
        "/api/answer", json={"request_id": request_id, "text": "x" * 2000}, headers=ORIGIN
    )
    assert ok.status_code == 200
    until(sub, "end")
    assert answers == ["x" * 2000]


# --- Vorlagen und Dateien -------------------------------------------------------------------------


def test_templates_sorted_by_name_with_title_fallback(env: Env) -> None:
    response = env.client.get("/api/templates")
    assert response.status_code == 200
    assert response.json() == [
        {"name": "editor", "title": "Mousepad", "goal": EDITOR_GOAL},
        {"name": "web", "title": "web", "goal": WEB_GOAL},
    ]


def test_index_is_served(env: Env) -> None:
    response = env.client.get("/")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert "app.js" in response.text


def test_static_app_js_is_served(env: Env) -> None:
    assert env.client.get("/static/app.js").status_code == 200


def test_novnc_files_come_from_novnc_dir(env: Env) -> None:
    response = env.client.get("/novnc/core/rfb.js")
    assert response.status_code == 200
    assert response.text == "export default class RFB {}\n"


@pytest.mark.parametrize(
    "path",
    [
        "/novnc/%2e%2e/geheim.txt",
        "/novnc/core/%2e%2e/%2e%2e/geheim.txt",
        "/novnc/..%2fgeheim.txt",
        "/novnc/%2e%2e%2fgeheim.txt",
    ],
)
def test_novnc_path_traversal_gets_404(env: Env, path: str) -> None:
    response = env.client.get(path)
    assert response.status_code == 404
    assert "GEHEIMER-INHALT" not in response.text


def test_unknown_novnc_file_gets_404(env: Env) -> None:
    assert env.client.get("/novnc/core/gibtsnicht.js").status_code == 404


# --- WebSocket ------------------------------------------------------------------------------------


@pytest.mark.parametrize("headers", [{}, {"origin": "http://evil.example"}])
def test_websocket_without_allowed_origin_is_rejected(env: Env, headers: dict[str, str]) -> None:
    def work() -> None:
        with (
            pytest.raises(WebSocketDisconnect),
            env.client.websocket_connect("/vnc", headers=headers) as ws,
        ):
            ws.receive_bytes()

    in_thread(work)


def test_websocket_proxy_forwards_bytes_both_ways(env: Env) -> None:
    def work() -> None:
        with env.client.websocket_connect("/vnc", headers=ORIGIN, subprotocols=["binary"]) as ws:
            assert ws.receive_bytes() == BANNER
            ws.send_bytes(b"RFB 003.008\n")
            assert collect(env.vnc.received, len(BANNER)) == BANNER
            env.vnc.to_send.put(b"\x00\x01\x02")
            assert ws.receive_bytes() == b"\x00\x01\x02"

    in_thread(work)


def test_websocket_accepts_binary_subprotocol(env: Env) -> None:
    def work() -> None:
        with env.client.websocket_connect("/vnc", headers=ORIGIN, subprotocols=["binary"]) as ws:
            assert ws.accepted_subprotocol == "binary"
            ws.receive_bytes()

    in_thread(work)


def test_closing_vnc_side_closes_websocket(env: Env) -> None:
    def work() -> None:
        with env.client.websocket_connect("/vnc", headers=ORIGIN) as ws:
            assert ws.receive_bytes() == BANNER
            env.vnc.to_send.put(None)
            with pytest.raises(WebSocketDisconnect):
                ws.receive_bytes()

    in_thread(work)


def test_closing_websocket_closes_vnc_side(env: Env) -> None:
    def work() -> None:
        with env.client.websocket_connect("/vnc", headers=ORIGIN) as ws:
            assert ws.receive_bytes() == BANNER
            ws.close()
        assert env.vnc.closed_by_peer.wait(WAIT)

    in_thread(work)


# --- SSE ------------------------------------------------------------------------------------------


def read_stream(run_session: RunSession, ping_seconds: float, want_pings: int) -> str:
    """Liest aus `event_stream`, bis ein `end` und `want_pings` Pings da sind."""
    sub = run_session.subscribe()

    async def consume() -> str:
        text = ""
        stream = event_stream(sub, ping_seconds)
        try:
            async for chunk in stream:
                text += chunk.decode() if isinstance(chunk, bytes) else str(chunk)
                if END.search(text) and text.count(": ping") >= want_pings:
                    return text
        finally:
            aclose = getattr(stream, "aclose", None)
            if aclose is not None:
                await aclose()
        return text

    try:
        return asyncio.run(asyncio.wait_for(consume(), WAIT))
    finally:
        run_session.unsubscribe(sub)


def parse_sse(text: str) -> tuple[list[tuple[int, dict[str, object]]], int]:
    events: list[tuple[int, dict[str, object]]] = []
    pings = 0
    for block in text.replace("\r\n", "\n").split("\n\n"):
        lines = [line for line in block.split("\n") if line]
        if not lines:
            continue
        if all(line.startswith(":") for line in lines):
            assert all(line.strip() == ": ping" for line in lines)
            pings += len(lines)
            continue
        ids = [line[len("id: ") :] for line in lines if line.startswith("id: ")]
        data = [line[len("data: ") :] for line in lines if line.startswith("data: ")]
        assert len(ids) == 1, block
        assert len(data) == 1, block
        loaded = json.loads(data[0])
        assert isinstance(loaded, dict)
        events.append((int(ids[0]), loaded))
    return events, pings


def test_event_stream_sends_id_and_data_per_event() -> None:
    run_session, _ = session(
        emit(
            [
                recorded(
                    1,
                    RunState.DECIDE,
                    RunEvent.DECIDED,
                    RunState.POLICY,
                    action=Click(point=Point(x=5, y=6)),
                    rationale="Satz.",
                )
            ]
        )
    )
    sub = run_session.subscribe()
    run_session.start(plan())
    until(sub, "end")
    events, _ = parse_sse(read_stream(run_session, 60.0, 0))
    assert [e["type"] for _, e in events] == ["run_started", "decision", "end"]
    assert [i for i, _ in events] == [1, 2, 3]
    assert all(i == e["id"] for i, e in events if "id" in e)


def test_event_stream_sends_ping_comments() -> None:
    run_session, _ = session()
    sub = run_session.subscribe()
    run_session.start(plan())
    until(sub, "end")
    _, pings = parse_sse(read_stream(run_session, 0.05, 2))
    assert pings >= 2


def test_event_stream_does_not_end_after_end_event() -> None:
    run_session, _ = session()
    sub = run_session.subscribe()
    run_session.start(plan())
    until(sub, "end")
    # Nach `end` kommen weiter Pings: der Strom läuft weiter.
    text = read_stream(run_session, 0.05, 3)
    assert text.rstrip().endswith(": ping") or text.count(": ping") >= 3


# --- Sicherheit: kein API-Key in Antworten und Ereignissen (11.7) ---------------------------------


def test_api_key_never_appears_in_responses_or_events(
    make_env: Callable[[Script | None], Env], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", DUMMY_KEY)

    calls: list[int] = []

    def script(hooks: RunnerHooks) -> RunResult:
        calls.append(1)
        raise RuntimeError(f"Fehler mit {DUMMY_KEY}")

    e = make_env(script)
    sub = e.session.subscribe()
    texts = [
        e.client.get("/").text,
        e.client.get("/api/templates").text,
        e.client.post("/api/start", json=start_body(goal="x" * 501), headers=ORIGIN).text,
        e.client.post("/api/start", json=start_body(), headers=ORIGIN).text,
    ]
    events = until(sub, "end") + drain(sub)
    texts += [
        e.client.post("/api/stop", json={}, headers=ORIGIN).text,
        e.client.post(
            "/api/confirm", json={"request_id": 1, "approved": True}, headers=ORIGIN
        ).text,
    ]
    assert calls == [1]
    for text in texts:
        assert DUMMY_KEY not in text
        assert "UIDEMOLEAKCHECK" not in text
    dumped = json.dumps(events)
    assert "UIDEMOLEAKCHECK" not in dumped
