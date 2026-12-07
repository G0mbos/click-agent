"""Live-Test gegen die echte Claude-API (docs/SPEC-CLAUDE-CLIENT.md, Abschnitt 7).

**Kostet Geld** (laut Recherche etwa 0,1-0,2 Cent pro Lauf). Nur manuell starten, nach Rückfrage
beim Nutzer: `uv run pytest -m e2e -s --no-cov tests/e2e/test_claude_live.py`.

- Der Key kommt aus `<Projektwurzel>/.env` bzw. der Umgebung; `os.environ` bleibt unverändert.
- Fehlt der Key oder ist er ungültig, wird übersprungen, ohne die Fehlermeldung auszugeben.
- Genau ein `decide` mit Haiku 5.5 auf einem Pillow-Screenshot 1280x800 mit einem Knopf „OK“.
"""

from __future__ import annotations

import contextlib
import io
from decimal import Decimal
from pathlib import Path

import pytest
from PIL import Image, ImageDraw
from pydantic import ValidationError

from click_agent.core.protocols import DecisionContext, DecisionError, Observation, Usage
from click_agent.deciders.claude import ClaudeConfig, ClaudeDecider, ClaudeFatalError
from click_agent.deciders.claude_client import (
    AnthropicMessagesClient,
    ClaudeSettings,
    build_anthropic,
)
from click_agent.deciders.image_scaler import PillowImageScaler
from click_agent.domain.actions import ActionKind
from click_agent.domain.task import ScreenSize, Task

pytestmark = pytest.mark.e2e

PROJECT_ROOT = Path(__file__).resolve().parents[2]
MAX_COST = Decimal("0.02")
SCREEN_WIDTH = 1280
SCREEN_HEIGHT = 800


@pytest.fixture
def live_settings() -> ClaudeSettings:
    assert (PROJECT_ROOT / "pyproject.toml").is_file(), "Projektwurzel nicht gefunden"
    settings: ClaudeSettings | None = None
    # Meldung bewusst verwerfen: Sie soll nie ausgegeben werden (Abschnitt 7).
    with contextlib.suppress(ValidationError):
        settings = ClaudeSettings(_env_file=PROJECT_ROOT / ".env")
    if settings is None:
        pytest.skip("ANTHROPIC_API_KEY fehlt oder ist ungültig")
    return settings


def _screenshot_with_ok_button() -> bytes:
    image = Image.new("RGB", (SCREEN_WIDTH, SCREEN_HEIGHT), (240, 240, 240))
    draw = ImageDraw.Draw(image)
    draw.rectangle((560, 360, 720, 440), fill=(30, 90, 220), outline=(10, 40, 120), width=3)
    draw.text((632, 392), "OK", fill=(255, 255, 255), font_size=28)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _context() -> DecisionContext:
    screen = ScreenSize(width=SCREEN_WIDTH, height=SCREEN_HEIGHT)
    task = Task(
        id="e2e-ok-knopf",
        goal="Klicke auf den Knopf OK.",
        screen=screen,
        allowed_kinds=frozenset({ActionKind.CLICK}),
    )
    observation = Observation(
        fingerprint="fp-live-1", size=screen, image=_screenshot_with_ok_button()
    )
    return DecisionContext(task=task, observation=observation, history=())


def _report(usage: Usage) -> None:
    # Ausgabe mit -s, um die Kosten nachzuvollziehen (Abschnitt 7).
    print(
        f"Usage: input_tokens={usage.input_tokens} output_tokens={usage.output_tokens} "
        f"cost_usd={usage.cost_usd}"
    )


def test_one_live_decision_with_haiku(live_settings: ClaudeSettings) -> None:
    config = ClaudeConfig(model="claude-haiku-5-5")
    client = AnthropicMessagesClient(build_anthropic(live_settings, config))
    decider = ClaudeDecider(config, client, PillowImageScaler())

    usage: Usage | None
    try:
        decision = decider.decide(_context())
    except ClaudeFatalError as exc:
        pytest.fail(f"Dauerhafter Fehler der API: {type(exc).__name__}")
    except DecisionError as exc:
        print(f"DecisionError: {exc}")
        usage = exc.usage
    else:
        print(f"Aktion: {decision.action!r}")
        usage = decision.usage

    assert usage is not None, "DecisionError ohne Usage: Die API hat nicht geantwortet"
    _report(usage)
    assert usage.input_tokens > 0
    assert usage.cost_usd < MAX_COST
