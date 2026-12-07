"""Fakes und Bausteine für die Tests des Claude-Adapters (SPEC-CLAUDE-ADAPTER.md, Abschnitt 10).

Name `claude_fakes` statt `fakes`: Die Testverzeichnisse haben kein `__init__.py`, ein zweites
`fakes.py` würde mit `tests/core/fakes.py` kollidieren (pytest „import file mismatch“, mypy
„Duplicate module“). Aus demselben Grund sind die Fakes für Umgebung, Bestätigung und Zielprüfung
hier klein nachgebaut statt aus `tests/core/fakes.py` importiert (der Import klappt in pytest nur,
wenn `tests/core` zuvor gesammelt wurde).

Keine Domänenobjekte auf Modulebene (mutmut-Regel), nur Funktionen und Klassen.
"""

from __future__ import annotations

import base64
import copy
from collections.abc import Mapping, Sequence
from decimal import Decimal

import httpx2
from anthropic.types import Message
from pydantic import BaseModel

from click_agent.core.protocols import (
    DecisionContext,
    Observation,
    RecordedEvent,
    StepOutcome,
    StepRecord,
)
from click_agent.deciders.claude import ClaudeConfig, ClaudeDecider, ClaudeModel
from click_agent.domain.actions import Action, ActionKind, ExecutableAction
from click_agent.domain.geometry import ImageSize
from click_agent.domain.task import ScreenSize, Task

# Bytes, die der Fake-Scaler liefert; jedes Bild im Request muss genau diese Bytes tragen.
FAKE_PNG = b"\x89PNG\r\n\x1a\nFAKE-SCALED"
# Rohbild der Beobachtung (unverkleinert); darf nie direkt im Request landen.
RAW_SCREENSHOT = b"\x89PNG\r\n\x1a\nRAW-SCREENSHOT"

TOOLSET_TYPE = "computer_toolset_20260801"
DISABLED_MEMBERS = (
    "zoom",
    "mouse_move",
    "left_mouse_down",
    "left_mouse_up",
    "hold_key",
    "cursor_position",
)
ENABLED_MEMBERS = (
    "left_click",
    "right_click",
    "middle_click",
    "double_click",
    "triple_click",
    "left_click_drag",
    "scroll",
    "type",
    "key",
    "wait",
    "screenshot",
)
CUSTOM_TOOLS = ("finish", "ask_human")
EXECUTABLE_KINDS = frozenset(
    {
        ActionKind.CLICK,
        ActionKind.DRAG,
        ActionKind.SCROLL,
        ActionKind.TYPE_TEXT,
        ActionKind.KEY,
        ActionKind.WAIT,
    }
)


# --- Normalisierung -------------------------------------------------------------------------


def plain(value: object) -> object:
    """Tiefe Kopie als reine Daten; Pydantic-Modelle werden zu dicts, `None`-Felder fallen weg.

    So lassen sich Requests vergleichen, egal ob der Adapter SDK-Objekte oder dicts übergibt.
    """
    if isinstance(value, BaseModel):
        return plain(value.model_dump(mode="json", exclude_none=True))
    if isinstance(value, Mapping):
        return {str(k): plain(v) for k, v in value.items() if v is not None}
    if isinstance(value, list | tuple):
        return [plain(v) for v in value]
    return copy.deepcopy(value)


def as_dict(value: object) -> dict[str, object]:
    assert isinstance(value, dict), f"dict erwartet, nicht {type(value).__name__}"
    return value


def as_list(value: object) -> list[object]:
    assert isinstance(value, list), f"Liste erwartet, nicht {type(value).__name__}"
    return value


def messages_of(request: Mapping[str, object]) -> list[dict[str, object]]:
    return [as_dict(m) for m in as_list(request["messages"])]


def blocks_of(message: Mapping[str, object]) -> list[dict[str, object]]:
    """Inhaltsblöcke einer Nachricht; ein reiner String zählt als ein Text-Block."""
    content = message["content"]
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    return [as_dict(b) for b in as_list(content)]


def image_bytes(block: Mapping[str, object]) -> bytes:
    """Prüft das Bildformat aus Abschnitt 4 und liefert die dekodierten Bytes."""
    assert block["type"] == "image"
    source = as_dict(block["source"])
    assert source["type"] == "base64"
    assert source["media_type"] == "image/png"
    data = source["data"]
    assert isinstance(data, str)
    return base64.b64decode(data)


def images_in(blocks: Sequence[Mapping[str, object]]) -> list[bytes]:
    return [image_bytes(b) for b in blocks if b.get("type") == "image"]


def texts_in(blocks: Sequence[Mapping[str, object]]) -> list[str]:
    result: list[str] = []
    for b in blocks:
        if b.get("type") == "text":
            text = b["text"]
            assert isinstance(text, str)
            result.append(text)
    return result


def tool_results(message: Mapping[str, object]) -> list[dict[str, object]]:
    return [b for b in blocks_of(message) if b.get("type") == "tool_result"]


def result_blocks(result: Mapping[str, object]) -> list[dict[str, object]]:
    """Inhalt eines `tool_result` als Blockliste (String → ein Text-Block)."""
    content = result.get("content", [])
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    return [as_dict(b) for b in as_list(content)]


def all_images(request: Mapping[str, object]) -> list[bytes]:
    """Alle Bilder eines Requests, auch die in `tool_result`-Inhalten."""
    found: list[bytes] = []
    for message in messages_of(request):
        for block in blocks_of(message):
            if block.get("type") == "image":
                found.append(image_bytes(block))
            if block.get("type") == "tool_result":
                found.extend(images_in(result_blocks(block)))
    return found


# --- Antworten bauen ------------------------------------------------------------------------


def tool_use(
    name: str,
    tool_input: Mapping[str, object] | None = None,
    *,
    block_id: str = "toolu_01",
    member: bool | None = None,
) -> dict[str, object]:
    """`tool_use`-Block; Toolset-Member tragen `toolset_name: "computer"` (Recherche, 3)."""
    is_member = name not in CUSTOM_TOOLS if member is None else member
    block: dict[str, object] = {
        "type": "tool_use",
        "id": block_id,
        "name": name,
        "input": dict(tool_input or {}),
    }
    if is_member:
        block["toolset_name"] = "computer"
    return block


def text(value: str) -> dict[str, object]:
    return {"type": "text", "text": value}


def thinking(value: str = "Ich überlege.", signature: str = "sig-abc123") -> dict[str, object]:
    return {"type": "thinking", "thinking": value, "signature": signature}


def redacted(data: str = "redacted-blob") -> dict[str, object]:
    return {"type": "redacted_thinking", "data": data}


def sdk_usage(
    input_tokens: int = 100,
    output_tokens: int = 50,
    **extra: object,
) -> dict[str, object]:
    return {"input_tokens": input_tokens, "output_tokens": output_tokens, **extra}


def message(
    content: Sequence[Mapping[str, object]],
    *,
    stop_reason: str | None = "tool_use",
    usage: Mapping[str, object] | None = None,
    stop_details: Mapping[str, object] | None = None,
    model: str = "claude-sonnet-5-5",
    message_id: str = "msg_01",
) -> Message:
    data: dict[str, object] = {
        "id": message_id,
        "type": "message",
        "role": "assistant",
        "model": model,
        "content": [dict(b) for b in content],
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "usage": dict(usage) if usage is not None else sdk_usage(),
    }
    if stop_details is not None:
        data["stop_details"] = dict(stop_details)
    return Message.model_validate(data)


def message_json(msg: Message) -> dict[str, object]:
    return msg.model_dump(mode="json")


def sonnet_cost(input_tokens: int, output_tokens: int) -> Decimal:
    """Sonnet 5.5 ohne Cache: 2 $ Input, 10 $ Output pro Million (Abschnitt 7)."""
    return (Decimal(input_tokens) * 2 + Decimal(output_tokens) * 10) / Decimal(1_000_000)


# --- Fakes ----------------------------------------------------------------------------------


class FakeMessagesClient:
    """Liefert vorbereitete Antworten der Reihe nach oder wirft vorbereitete Ausnahmen.

    Jeder Request wird als tiefe, normalisierte Kopie (`plain`) gespeichert; spätere Änderungen
    des Adapters an seinen eigenen Listen verfälschen die Aufzeichnung also nicht.
    """

    def __init__(self, replies: Sequence[Message | Exception] = ()) -> None:
        self._replies = list(replies)
        self.requests: list[dict[str, object]] = []

    def add(self, *replies: Message | Exception) -> None:
        self._replies.extend(replies)

    def create(self, params: Mapping[str, object]) -> Message:
        self.requests.append(as_dict(plain(params)))
        assert self._replies, "Fake-Client: keine vorbereitete Antwort mehr"
        reply = self._replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


class FakeImageScaler:
    """Liefert immer `FAKE_PNG` und protokolliert Eingabe-Bytes und gewünschte Größe."""

    def __init__(self) -> None:
        self.calls: list[tuple[bytes, ImageSize]] = []

    def scale(self, png: bytes, size: ImageSize) -> bytes:
        self.calls.append((png, size))
        return FAKE_PNG


def make_decider(
    replies: Sequence[Message | Exception] = (),
    *,
    model: ClaudeModel = "claude-sonnet-5-5",
    max_tokens: int = 16000,
) -> tuple[ClaudeDecider, FakeMessagesClient, FakeImageScaler]:
    client = FakeMessagesClient(replies)
    scaler = FakeImageScaler()
    config = ClaudeConfig(model=model, max_tokens=max_tokens)
    return ClaudeDecider(config, client, scaler), client, scaler


# --- Kontext bauen --------------------------------------------------------------------------


def big_screen() -> ScreenSize:
    """2560x1600 → Bild 1280x800 (Faktor 1/2): Bildpunkt (x, y) → Bildschirm (2x+1, 2y+1)."""
    return ScreenSize(width=2560, height=1600)


def make_task(screen: ScreenSize | None = None, goal: str = "Öffne die Datei bericht.txt") -> Task:
    return Task(
        id="t-claude",
        goal=goal,
        screen=screen if screen is not None else big_screen(),
        allowed_kinds=EXECUTABLE_KINDS,
    )


def observation(
    size: ScreenSize | None = None, image: bytes = RAW_SCREENSHOT, fingerprint: str = "fp-0"
) -> Observation:
    return Observation(
        fingerprint=fingerprint, size=size if size is not None else big_screen(), image=image
    )


def step(number: int, action: Action | None, outcome: StepOutcome, detail: str = "") -> StepRecord:
    return StepRecord(step=number, action=action, outcome=outcome, detail=detail)


def context(
    history: Sequence[StepRecord] = (),
    *,
    task: Task | None = None,
    obs: Observation | None = None,
) -> DecisionContext:
    the_task = task if task is not None else make_task()
    return DecisionContext(
        task=the_task,
        observation=obs if obs is not None else observation(the_task.screen),
        history=tuple(history),
    )


# --- Fakes für `run` --------------------------------------------------------------------------


class SimpleEnvironment:
    """Jede Beobachtung hat einen neuen Fingerprint (keine Schleifenerkennung)."""

    def __init__(self, screen: ScreenSize) -> None:
        self.screen = screen
        self.executed: list[ExecutableAction] = []
        self._count = 0

    def observe(self) -> Observation:
        self._count += 1
        return Observation(fingerprint=f"fp-{self._count}", size=self.screen, image=RAW_SCREENSHOT)

    def execute(self, action: ExecutableAction) -> None:
        self.executed.append(action)


class ApprovingGate:
    def confirm(self, action: ExecutableAction, reason: str) -> bool:
        return True

    def ask(self, question: str) -> str | None:
        return None  # keine Antwort: Lauf endet in BRAUCHT_INPUT (SPEC-RUECKFRAGE, 1)


class FixedGoalCheck:
    def __init__(self, result: bool = True) -> None:
        self.result = result

    def check(self, task: Task) -> bool:
        return self.result


class TickingClock:
    def __init__(self) -> None:
        self._now = 1000.0

    def now(self) -> float:
        self._now += 0.001
        return self._now


class ListRecorder:
    def __init__(self) -> None:
        self.events: list[RecordedEvent] = []

    def append(self, event: RecordedEvent) -> None:
        self.events.append(event)


# --- HTTP (Contract) ------------------------------------------------------------------------

API_URL = "https://api.anthropic.com/v1/messages"


def status_response(status: int, error_type: str = "api_error") -> httpx2.Response:
    return httpx2.Response(
        status,
        json={"type": "error", "error": {"type": error_type, "message": "Fehler im Test"}},
        headers={"request-id": "req_test"},
    )
