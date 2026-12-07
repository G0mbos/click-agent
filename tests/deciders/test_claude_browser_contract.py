"""Contract im Browser-Modus gegen die SDK-Typen von anthropic 2.17.0 (SPEC-BROWSER-TOOLSET, 10).

Der Request läuft durch den echten `anthropic.Anthropic`-Client mit `httpx2.MockTransport` (kein
Netzwerk, keine Kosten). Das SDK prüft dabei, dass alle Schlüssel echte Parameter von
`messages.create` sind. Zusätzlich werden der Toolset-Eintrag und alle `tool_result`-Blöcke
**strikt** gegen `BrowserToolset20260801Param` und `ToolResultBlockParam` geprüft: Pydantic
ignoriert unbekannte Schlüssel in TypedDicts, deshalb werden die Schlüssel selbst verglichen.
"""

from __future__ import annotations

import json
import typing
from collections.abc import Callable, Mapping

import anthropic
import httpx2
from anthropic.types import (
    BrowserToolset20260801Param,
    ImageBlockParam,
    Message,
    TextBlockParam,
    ToolResultBlockParam,
)
from anthropic.types.browser_member_name import BROWSER_MEMBER_NAME_VALUES
from claude_browser_fakes import (
    BROWSER_TOOLSET_TYPE,
    browser_context,
    browser_observation,
    browser_use,
    ref,
)
from claude_fakes import FakeImageScaler, as_dict, as_list, message, message_json, step, tool_use
from pydantic import TypeAdapter

from click_agent.core.protocols import StepOutcome
from click_agent.deciders.claude import ClaudeConfig, ClaudeDecider
from click_agent.domain.actions import ClickRef

API_KEY = "sk-ant-test-GEHEIM-0000"


class SdkClient:
    """Echter SDK-Client als `MessagesClient`; zeichnet Bodies und Header auf."""

    def __init__(self, answers: list[Message]) -> None:
        self.bodies: list[dict[str, object]] = []
        self.headers: list[dict[str, str]] = []
        queue = list(answers)

        def handler(request: httpx2.Request) -> httpx2.Response:
            assert request.url.path == "/v1/messages"
            self.bodies.append(as_dict(json.loads(request.content)))
            self.headers.append({k.lower(): v for k, v in request.headers.items()})
            assert queue, "keine Antwort mehr vorbereitet"
            return httpx2.Response(200, json=message_json(queue.pop(0)))

        self._client = anthropic.Anthropic(
            api_key=API_KEY,
            http_client=anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(handler)),
            max_retries=0,
        )

    def create(self, params: Mapping[str, object]) -> Message:
        create: Callable[..., object] = self._client.messages.create
        result = create(**params)
        assert isinstance(result, Message)
        return result


def _hints(typed_dict: type) -> dict[str, object]:
    return typing.get_type_hints(typed_dict, include_extras=True)


def _required(typed_dict: type) -> set[str]:
    return {k for k, v in _hints(typed_dict).items() if typing.get_origin(v) is typing.Required}


def assert_keys(value: Mapping[str, object], typed_dict: type) -> None:
    """Nur bekannte Schlüssel, alle Pflichtschlüssel da, und Pydantic validiert den Wert."""
    hints = _hints(typed_dict)
    assert set(value) <= set(hints), f"unbekannte Schlüssel: {set(value) - set(hints)}"
    assert _required(typed_dict) <= set(value), f"fehlend: {_required(typed_dict) - set(value)}"
    TypeAdapter(typed_dict).validate_python(dict(value))


def _run_two_steps() -> SdkClient:
    """Lesen, Klick über Ref, dann Ergebnis des Klicks plus „Not executed“ im zweiten decide."""
    client = SdkClient(
        [
            message([browser_use("read_page", {}, block_id="toolu_r")]),
            message([browser_use("get_page_text", {}, block_id="toolu_t")]),
            message([browser_use("screenshot", {}, block_id="toolu_s")]),
            message(
                [
                    browser_use("left_click", {"target": ref("ref_2")}, block_id="toolu_c"),
                    browser_use("type", {"text": "x"}, block_id="toolu_x"),
                    tool_use("finish", {"status": "success", "reason": "x"}, member=False),
                ]
            ),
            message([browser_use("read_page", {}, block_id="toolu_r2")]),
            message([browser_use("wait", {"duration": 1}, block_id="toolu_w")]),
        ]
    )
    decider = ClaudeDecider(ClaudeConfig(toolset="browser"), client, FakeImageScaler())
    first = decider.decide(browser_context())
    assert isinstance(first.action, ClickRef)
    decider.decide(
        browser_context(
            [step(1, first.action, StepOutcome.EXECUTED)],
            obs=browser_observation(no_page=True, fingerprint="fp-2"),
        )
    )
    return client


def _toolset_entries(body: Mapping[str, object]) -> list[dict[str, object]]:
    tools = [as_dict(t) for t in as_list(body["tools"])]
    return [t for t in tools if t.get("type") == BROWSER_TOOLSET_TYPE]


def _tool_results(body: Mapping[str, object]) -> list[dict[str, object]]:
    found: list[dict[str, object]] = []
    for msg in as_list(body["messages"]):
        content = as_dict(msg)["content"]
        if isinstance(content, str):
            continue
        found.extend(
            as_dict(b) for b in as_list(content) if as_dict(b).get("type") == "tool_result"
        )
    return found


def test_every_request_has_one_valid_browser_toolset_entry() -> None:
    client = _run_two_steps()
    assert len(client.bodies) == 6
    for body in client.bodies:
        entries = _toolset_entries(body)
        assert len(entries) == 1
        entry = entries[0]
        assert_keys(entry, BrowserToolset20260801Param)
        configs = as_dict(entry["configs"])
        assert set(configs) <= set(BROWSER_MEMBER_NAME_VALUES)
        for member_config in configs.values():
            assert set(as_dict(member_config)) <= {"enabled", "defer_loading"}


def test_every_tool_result_matches_tool_result_block_param() -> None:
    client = _run_two_steps()
    results = [r for body in client.bodies for r in _tool_results(body)]
    assert len(results) >= 7
    for result in results:
        assert_keys(result, ToolResultBlockParam)
        content = result.get("content", [])
        if isinstance(content, str):
            continue
        for block in as_list(content):
            data = as_dict(block)
            assert data.get("type") in {"text", "image"}, data.get("type")
            assert_keys(data, TextBlockParam if data["type"] == "text" else ImageBlockParam)


def test_browser_member_results_carry_browser_toolset_name_and_custom_tools_none() -> None:
    client = _run_two_steps()
    results = {r["tool_use_id"]: r for r in _tool_results(client.bodies[-1])}
    for member_id in ("toolu_r", "toolu_t", "toolu_s", "toolu_c", "toolu_x", "toolu_r2"):
        assert results[member_id]["toolset_name"] == "browser", member_id
    assert "toolset_name" not in results["toolu_01"]


def test_browser_requests_send_no_beta_header() -> None:
    client = _run_two_steps()
    for headers in client.headers:
        assert "anthropic-beta" not in headers
