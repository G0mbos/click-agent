"""Hilfen für Tests des Claude-Adapters im Browser-Modus (docs/SPEC-BROWSER-TOOLSET.md, 7).

Baut auf `claude_fakes` auf: gleicher Fake-Client, gleicher Fake-Scaler, gleicher Bildschirm
2560x1600 (Bild 1280x800, Bildpunkt (x, y) → Bildschirm (2x+1, 2y+1)).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from anthropic.types import Message
from claude_fakes import (
    FakeImageScaler,
    FakeMessagesClient,
    big_screen,
    observation,
)

from click_agent.core.protocols import (
    DecisionContext,
    Observation,
    PageElement,
    PageSnapshot,
    StepRecord,
)
from click_agent.deciders.claude import ClaudeConfig, ClaudeDecider
from click_agent.domain.actions import ActionKind
from click_agent.domain.task import Task

BROWSER_TOOLSET_TYPE = "browser_toolset_20260801"
BROWSER_ENABLED = (
    "read_page",
    "get_page_text",
    "screenshot",
    "left_click",
    "form_input",
    "type",
    "key",
    "wait",
)
STALE_TEXT = "is stale or not found on the current page. Re-read the page to get fresh references."
READ_FAILED_TEXT = "Die Seite konnte nicht gelesen werden."
NOT_EXECUTED_TEXT = "Not executed: an earlier action in this turn failed."
PROMPT_SENTENCES = (
    "Lies die Webseite zuerst mit read_page und handle über Refs.",
    "Nutze screenshot und Koordinaten nur, wenn der Baum nicht reicht.",
)

TREE = (
    '- heading "Bestellung" [level=1]\n'
    '- textbox "Name" [ref_1]\n'
    '- button "Bestellen" [ref_2]\n'
    '- button "Mehr" [ref_3]\n'
    '- button "Mehr" [ref_4]\n'
    '- checkbox "AGB" [ref_5]\n'
    '- spinbutton "Menge" [ref_6]'
)
PAGE_TEXT = "Bestellung\nName\nBestellen\nMehr\nMehr\nAGB\nMenge"

ALL_KINDS = frozenset(
    {
        ActionKind.CLICK,
        ActionKind.DRAG,
        ActionKind.SCROLL,
        ActionKind.TYPE_TEXT,
        ActionKind.KEY,
        ActionKind.WAIT,
        ActionKind.CLICK_REF,
        ActionKind.FILL_REF,
    }
)


def elements() -> tuple[PageElement, ...]:
    return (
        PageElement(ref="ref_1", role="textbox", name="Name", nth=0),
        PageElement(ref="ref_2", role="button", name="Bestellen", nth=0),
        PageElement(ref="ref_3", role="button", name="Mehr", nth=0),
        PageElement(ref="ref_4", role="button", name="Mehr", nth=1),
        PageElement(ref="ref_5", role="checkbox", name="AGB", nth=0),
        PageElement(ref="ref_6", role="spinbutton", name="Menge", nth=0),
    )


def page(
    tree: str = TREE, text: str = PAGE_TEXT, items: tuple[PageElement, ...] | None = None
) -> PageSnapshot:
    return PageSnapshot(tree=tree, text=text, elements=elements() if items is None else items)


def browser_observation(
    snapshot: PageSnapshot | None = None, *, no_page: bool = False, fingerprint: str = "fp-b"
) -> Observation:
    base = observation(big_screen(), fingerprint=fingerprint)
    return Observation(
        fingerprint=base.fingerprint,
        size=base.size,
        image=base.image,
        page=None if no_page else (snapshot if snapshot is not None else page()),
    )


def browser_task(goal: str = "Bestelle einen Kaffee für Max") -> Task:
    return Task(id="t-web", goal=goal, screen=big_screen(), allowed_kinds=ALL_KINDS)


def browser_context(
    history: Sequence[StepRecord] = (),
    *,
    obs: Observation | None = None,
    task: Task | None = None,
) -> DecisionContext:
    return DecisionContext(
        task=task if task is not None else browser_task(),
        observation=obs if obs is not None else browser_observation(),
        history=tuple(history),
    )


def browser_use(
    name: str, tool_input: Mapping[str, object] | None = None, *, block_id: str = "toolu_b1"
) -> dict[str, object]:
    """`tool_use`-Block eines Browser-Members (`toolset_name: "browser"`)."""
    return {
        "type": "tool_use",
        "id": block_id,
        "name": name,
        "input": dict(tool_input or {}),
        "toolset_name": "browser",
    }


def ref(value: str) -> dict[str, object]:
    return {"type": "ref", "ref": value}


def coordinate(x: int, y: int) -> dict[str, object]:
    return {"type": "coordinate", "x": x, "y": y}


def make_browser_decider(
    replies: Sequence[Message | Exception] = (),
) -> tuple[ClaudeDecider, FakeMessagesClient, FakeImageScaler]:
    client = FakeMessagesClient(replies)
    scaler = FakeImageScaler()
    return ClaudeDecider(ClaudeConfig(toolset="browser"), client, scaler), client, scaler
