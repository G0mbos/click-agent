"""Fakes und Bausteine für die Tests zu Plan erstellen (docs/SPEC-PLAN-ERSTELLEN.md, Baustein 18).

Kein Modell, kein Docker, kein Netz: GUI-Owl als Fake-`ChatClient`, Claude als Fake-
`ClaudeMessages`, der Probelauf als Fake-`Prober`.

Keine Domänenobjekte auf Modulebene (mutmut-Regel, docs/TEST-STRATEGIE.md), nur Funktionen,
Klassen und einfache Konstanten.

Die Standard-Aufgabe: „Buche die Bankgebühr {betrag} vom {datum} mit dem Text {zweck}.“
Echte Werte (nur lokal): betrag „12,30 €“ → „12,30“, datum „3.11.2026“ → „03.11.2026“,
zweck „Kontofuehrung Dezember“. Beispielwerte von Claude: „2.1.2027“, „7,5“, „Testgebuehr“.
"""

from __future__ import annotations

import base64
import json
import sqlite3
from collections.abc import Mapping, Sequence
from decimal import Decimal
from pathlib import Path

import anthropic
import httpx2
import openai
from anthropic.types import Message
from openai.types.chat import ChatCompletion

from click_agent.plancreate import (
    DRAFT_TOOL,
    Anonymized,
    CheckResult,
    Draft,
    FoundValue,
    ProbeFeedback,
)
from click_agent.planfile import Plan

OWL_MODEL = "gui-owl-1.5-8b"
SONNET = "claude-sonnet-5-5"
HAIKU = "claude-haiku-5-5"
PROGRAM = "gnucash"
OWL_URL = "http://127.0.0.1:8000/v1/chat/completions"
CLAUDE_URL = "https://api.anthropic.com/v1/messages"

# Freitext des Nutzers mit echten Werten (erfundene Testdaten).
USER_TEXT = "Buche die Bankgebühr 12,30 € vom 3.11.2026 mit dem Text Kontofuehrung Dezember."
ANON_TEXT = "Buche die Bankgebühr {betrag} vom {datum} mit dem Text {zweck}."
REAL_RAW = ("12,30 €", "3.11.2026", "Kontofuehrung Dezember")
REAL_VALUES = ("12,30", "03.11.2026", "Kontofuehrung Dezember")


# --- JSON-Hilfen ----------------------------------------------------------------------------------


def plain(value: Mapping[str, object]) -> dict[str, object]:
    """JSON-Rundreise: Tupel werden Listen, so wie der Request über HTTP ankommt."""
    result = json.loads(json.dumps(dict(value), default=str))
    assert isinstance(result, dict)
    return result


def obj(value: object) -> dict[str, object]:
    assert isinstance(value, dict), f"Objekt erwartet, nicht {type(value).__name__}"
    return value


def lst(value: object) -> list[object]:
    assert isinstance(value, list), f"Liste erwartet, nicht {type(value).__name__}"
    return value


def dumped(value: Mapping[str, object]) -> str:
    """Der ganze Request als Text, ohne ASCII-Escapes (sonst fände man „€“ oder „ü“ nicht)."""
    return json.dumps(dict(value), ensure_ascii=False, default=str)


def walk(value: object) -> list[object]:
    """Alle Werte (auch verschachtelte Objekte) eines JSON-Baums."""
    if isinstance(value, dict):
        return [value, *(item for v in value.values() for item in walk(v))]
    if isinstance(value, list):
        return [item for v in value for item in walk(v)]
    return [value]


def text_parts(content: object) -> str:
    """Alle Texte eines Message-Inhalts (einfacher Text oder Liste von Blöcken)."""
    if isinstance(content, str):
        return content
    parts: list[str] = []
    for item in walk(content):
        if isinstance(item, dict) and item.get("type") == "text":
            text = item.get("text")
            assert isinstance(text, str)
            parts.append(text)
    return "\n".join(parts)


def system_text(request: Mapping[str, object]) -> str:
    """System-Prompt als Text; erlaubt sind ein String oder Textblöcke (Prompt Caching)."""
    return text_parts(plain(request)["system"])


def user_text(request: Mapping[str, object]) -> str:
    """Alle Texte aus allen User-Nachrichten."""
    texts = [
        text_parts(message["content"])
        for message in (obj(item) for item in lst(plain(request)["messages"]))
        if message["role"] == "user"
    ]
    return "\n".join(texts)


def all_text(request: Mapping[str, object]) -> str:
    """Texte aus System und allen Nachrichten (auch Tool-Eingaben, als JSON)."""
    return system_text(request) + "\n" + dumped(request)


def leaked(text: str, secrets: Sequence[str]) -> list[str]:
    """Echte Werte, die im Text vorkommen (wörtlich oder als JSON-Escape)."""
    found: list[str] = []
    for secret in secrets:
        escaped = json.dumps(secret)[1:-1]
        if secret in text or escaped in text:
            found.append(secret)
    return found


# --- Standard-Aufgabe -----------------------------------------------------------------------------


def found_values() -> tuple[FoundValue, ...]:
    return (
        FoundValue(name="betrag", typ="betrag", raw="12,30 €", value="12,30"),
        FoundValue(name="datum", typ="datum", raw="3.11.2026", value="03.11.2026"),
        FoundValue(
            name="zweck", typ="text", raw="Kontofuehrung Dezember", value="Kontofuehrung Dezember"
        ),
    )


def anonymized(
    text: str = ANON_TEXT,
    values: tuple[FoundValue, ...] | None = None,
    hints: tuple[str, ...] = (),
) -> Anonymized:
    return Anonymized(text=text, values=found_values() if values is None else values, hints=hints)


def plan_data(**overrides: object) -> dict[str, object]:
    """Planteil des Entwurfs (ohne `name` und `beispielwerte`)."""
    data: dict[str, object] = {
        "description": "Bankgebühr im Bankkonto buchen",
        "placeholders": {
            "datum": {"beschreibung": "Belegdatum", "format": "datum"},
            "betrag": {"beschreibung": "Gebühr", "format": "betrag"},
            "zweck": {"beschreibung": "Buchungstext"},
            "bank": {"beschreibung": "Kontonummer der Bank", "vorgabe": "1200"},
        },
        "steps": [
            {"kind": "key", "keys": ["ctrl", "i"]},
            {"kind": "type_text", "text": "{bank}"},
            {"kind": "key", "keys": ["Return"]},
            {"kind": "type_text", "text": "{datum}"},
            {"kind": "key", "keys": ["Tab"]},
            {"kind": "type_text", "text": "{zweck}"},
            {"kind": "key", "keys": ["Tab"]},
            {"kind": "type_text", "text": "{betrag}"},
            {"kind": "key", "keys": ["Return"]},
        ],
        "checks": [
            {
                "query": "SELECT count(*) FROM transactions WHERE description=:zweck",
                "equals": "1",
            },
            {
                "query": "SELECT description, amount FROM transactions WHERE description=:zweck",
                "equals": "{zweck}|{betrag}",
            },
        ],
    }
    data.update(overrides)
    return data


def sample_input() -> dict[str, str]:
    return {"datum": "2.1.2027", "betrag": "7,5", "zweck": "Testgebuehr"}


def normalized_samples() -> dict[str, str]:
    return {"datum": "02.01.2027", "betrag": "7,50", "zweck": "Testgebuehr"}


def draft_input(**overrides: object) -> dict[str, object]:
    """Eingabe des Tools `plan_entwurf`, wie Claude sie liefert."""
    data: dict[str, object] = {
        "name": "bankgebuehr",
        **plan_data(),
        "beispielwerte": sample_input(),
    }
    data.update(overrides)
    return data


def make_plan(**overrides: object) -> Plan:
    return Plan.model_validate(plan_data(**overrides))


def make_draft(name: str = "bankgebuehr", **overrides: object) -> Draft:
    return Draft(name=name, plan=make_plan(**overrides), samples=normalized_samples())


def probe_values_expected() -> dict[str, str]:
    return {**normalized_samples(), "bank": "1200"}


# --- GUI-Owl (OpenAI-kompatibel) ------------------------------------------------------------------


def completion(content: str | None, finish_reason: str = "stop") -> ChatCompletion:
    return ChatCompletion.model_validate(
        {
            "id": "chatcmpl-test",
            "object": "chat.completion",
            "created": 1_700_000_000,
            "model": OWL_MODEL,
            "choices": [
                {
                    "index": 0,
                    "finish_reason": finish_reason,
                    "message": {"role": "assistant", "content": content},
                }
            ],
            "usage": {"prompt_tokens": 100, "completion_tokens": 5, "total_tokens": 105},
        }
    )


def werte(*items: tuple[str, str, str]) -> list[dict[str, str]]:
    """(wert, name, typ) → Einträge der Antwort von GUI-Owl."""
    return [{"wert": wert, "name": name, "typ": typ} for wert, name, typ in items]


def owl_reply(items: Sequence[Mapping[str, object]]) -> ChatCompletion:
    return completion(json.dumps({"werte": [dict(item) for item in items]}, ensure_ascii=False))


def standard_owl_reply() -> ChatCompletion:
    return owl_reply(
        werte(
            ("12,30 €", "betrag", "betrag"),
            ("3.11.2026", "datum", "datum"),
            ("Kontofuehrung Dezember", "zweck", "text"),
        )
    )


class FakeChatClient:
    """GUI-Owl: liefert vorbereitete Antworten der Reihe nach oder wirft vorbereitete Ausnahmen."""

    def __init__(self, *replies: ChatCompletion | Exception) -> None:
        self._replies = list(replies)
        self.requests: list[dict[str, object]] = []

    def create(self, params: Mapping[str, object]) -> ChatCompletion:
        self.requests.append(plain(params))
        assert self._replies, "Fake-GUI-Owl: keine vorbereitete Antwort mehr"
        reply = self._replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def _owl_request() -> httpx2.Request:
    return httpx2.Request("POST", OWL_URL)


def owl_connection_error() -> openai.APIConnectionError:
    return openai.APIConnectionError(request=_owl_request())


def owl_server_error() -> openai.InternalServerError:
    body = {"error": {"message": "internal", "code": 500}}
    response = httpx2.Response(500, request=_owl_request(), json=body)
    return openai.InternalServerError("Error code: 500", response=response, body=body)


# --- Claude ---------------------------------------------------------------------------------------


def usage(input_tokens: int = 1000, output_tokens: int = 500) -> dict[str, object]:
    return {"input_tokens": input_tokens, "output_tokens": output_tokens}


def message(
    content: Sequence[Mapping[str, object]],
    *,
    usage_data: Mapping[str, object] | None = None,
    stop_reason: str = "tool_use",
    model: str = SONNET,
) -> Message:
    return Message.model_validate(
        {
            "id": "msg_01",
            "type": "message",
            "role": "assistant",
            "model": model,
            "content": [dict(block) for block in content],
            "stop_reason": stop_reason,
            "stop_sequence": None,
            "usage": dict(usage_data) if usage_data is not None else usage(),
        }
    )


def tool_use(
    tool_input: object, name: str = DRAFT_TOOL, block_id: str = "toolu_01"
) -> dict[str, object]:
    return {"type": "tool_use", "id": block_id, "name": name, "input": tool_input}


def draft_reply(
    *, usage_data: Mapping[str, object] | None = None, model: str = SONNET, **overrides: object
) -> Message:
    return message([tool_use(draft_input(**overrides))], usage_data=usage_data, model=model)


def invalid_draft_reply(usage_data: Mapping[str, object] | None = None) -> Message:
    """Entwurf ohne Prüfabfragen → DraftError „Keine Prüfabfragen“."""
    return draft_reply(checks=[], usage_data=usage_data)


def sonnet_cost(input_tokens: int = 1000, output_tokens: int = 500) -> Decimal:
    """Sonnet 5.5 ohne Cache: 2 $ Input, 10 $ Output pro Million Tokens."""
    return (Decimal(input_tokens) * 2 + Decimal(output_tokens) * 10) / Decimal(1_000_000)


class FakeClaude:
    """Claude: liefert vorbereitete Antworten der Reihe nach, speichert jeden Request als JSON."""

    def __init__(self, *replies: Message | Exception) -> None:
        self._replies = list(replies)
        self.requests: list[dict[str, object]] = []

    def create(self, params: Mapping[str, object]) -> Message:
        self.requests.append(plain(params))
        assert self._replies, "Fake-Claude: keine vorbereitete Antwort mehr"
        reply = self._replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def _claude_request() -> httpx2.Request:
    return httpx2.Request("POST", CLAUDE_URL)


def claude_connection_error() -> anthropic.APIConnectionError:
    return anthropic.APIConnectionError(request=_claude_request())


def claude_server_error() -> anthropic.InternalServerError:
    body = {"type": "error", "error": {"type": "api_error", "message": "Test"}}
    response = httpx2.Response(500, request=_claude_request(), json=body)
    return anthropic.InternalServerError("Error code: 500", response=response, body=body)


# --- Probelauf ------------------------------------------------------------------------------------

PNG = b"\x89PNG\r\n\x1a\n" + b"schlussbild"


def png_base64() -> str:
    return base64.b64encode(PNG).decode("ascii")


def feedback(
    ok: bool,
    *,
    screenshot: bytes | None = None,
    end_state: str = "erfolg",
    end_event: str | None = "goal_met",
    last_step: str | None = "Schritt 9/9",
) -> ProbeFeedback:
    return ProbeFeedback(
        end_state=end_state,
        end_event=end_event,
        last_step=last_step,
        checks=(
            CheckResult(
                query="SELECT count(*) FROM transactions WHERE description=:zweck",
                expected="1",
                actual="1" if ok else "0",
                ok=ok,
            ),
        ),
        screenshot=screenshot,
    )


class FakeProber:
    """Probelauf: liefert vorbereitete Rückmeldungen und merkt sich die Entwürfe."""

    def __init__(self, *results: ProbeFeedback) -> None:
        self._results = list(results)
        self.drafts: list[Draft] = []

    def probe(self, draft: Draft) -> ProbeFeedback:
        self.drafts.append(draft)
        assert self._results, "Fake-Prober: keine vorbereitete Rückmeldung mehr"
        return self._results.pop(0)


# --- Dateien --------------------------------------------------------------------------------------


def make_db(path: Path, rows: Sequence[tuple[str | None, str | None, object]]) -> None:
    """SQLite-Datei mit Tabelle `transactions(num, description, amount)`."""
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    try:
        connection.execute("CREATE TABLE transactions (num TEXT, description TEXT, amount)")
        connection.executemany("INSERT INTO transactions VALUES (?, ?, ?)", rows)
        connection.commit()
    finally:
        connection.close()


def event_line(
    seq: int,
    from_state: str,
    to_state: str,
    event: str,
    step: int,
    rationale: str = "",
) -> dict[str, object]:
    """Ein Eintrag im Format von `RecordedEvent` (record/jsonl.py)."""
    return {
        "seq": seq,
        "timestamp": 1000.0 + seq,
        "from_state": from_state,
        "to_state": to_state,
        "event": event,
        "step": step,
        "action": None,
        "fingerprint": None,
        "usage": None,
        "detail": "",
        "rationale": rationale,
    }


def run_events(
    rationales: Sequence[str], *, end: tuple[str, str, str] = ("goal_check", "erfolg", "goal_met")
) -> list[dict[str, object]]:
    """Ein Lauf: je Rationale eine Entscheidung (DECIDE → POLICY), am Ende das Endereignis."""
    events = [event_line(0, "init", "observe", "start", 0)]
    for step, rationale in enumerate(rationales, start=1):
        events.append(event_line(len(events), "observe", "decide", "observed", step - 1))
        events.append(event_line(len(events), "decide", "policy", "decided", step, rationale))
        events.append(event_line(len(events), "execute", "verify", "executed", step))
    events.append(event_line(len(events), end[0], end[1], end[2], len(rationales)))
    return events


def write_events(path: Path, events: Sequence[Mapping[str, object]]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes("".join(json.dumps(dict(event)) + "\n" for event in events).encode("utf-8"))
    return path
