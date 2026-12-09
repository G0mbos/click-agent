"""Kalibrierung gegen den echten GUI-Owl-Server (docs/SPEC-GUI-OWL-ADAPTER.md, Abschnitt 10).

Kostenlos (eigener Server), aber Netz nötig. Nur manuell starten:
`uv run pytest -m e2e -s --no-cov tests/e2e/test_gui_owl_live.py`.

- Key und URL aus `<Projektwurzel>/.env` bzw. der Umgebung; fehlt der Key, wird übersprungen.
- Steht die URL auf dem Container-Standard (`host.docker.internal`), nimmt der Test auf dem Host
  `http://127.0.0.1:8000/v1` (z. B. SSH-Tunnel zum GPU-Server).
- Synthetischer Screenshot 1280x800 mit beschrifteten Zielen; pro Ziel ein `decide` mit
  „Click on <Label>“. Erwartet: `Click`, Abstand zur Zielmitte höchstens 15 px.
"""

from __future__ import annotations

import contextlib
import io
import math
from pathlib import Path

import pytest
from PIL import Image, ImageDraw
from pydantic import SecretStr, ValidationError

from click_agent.core.protocols import DecisionContext, Observation
from click_agent.deciders.gui_owl import GuiOwlConfig, GuiOwlDecider
from click_agent.deciders.gui_owl_client import GuiOwlSettings, OpenAIChatClient, build_openai
from click_agent.deciders.image_scaler import PillowImageScaler
from click_agent.domain.actions import ActionKind, Click
from click_agent.domain.task import ScreenSize, Task

pytestmark = pytest.mark.e2e

PROJECT_ROOT = Path(__file__).resolve().parents[2]
CONTAINER_URL = "http://host.docker.internal:8000/v1"
HOST_URL = "http://127.0.0.1:8000/v1"
WIDTH = 1280
HEIGHT = 800
MAX_DISTANCE = 15.0

# Label, linke obere Ecke, Größe: über den ganzen Bildschirm verteilt, auch an den Rändern.
TARGETS: list[tuple[str, int, int, int, int]] = [
    ("Save", 40, 30, 140, 60),
    ("Cancel", 1100, 30, 140, 60),
    ("Apply", 570, 370, 140, 60),
    ("Delete", 40, 710, 140, 60),
    ("Help", 1100, 710, 140, 60),
    ("Print", 300, 200, 140, 60),
    ("Export", 840, 520, 140, 60),
]


@pytest.fixture(scope="module")
def decider() -> GuiOwlDecider:
    assert (PROJECT_ROOT / "pyproject.toml").is_file(), "Projektwurzel nicht gefunden"
    settings: GuiOwlSettings | None = None
    # Meldung bewusst verwerfen: Sie könnte Teile des Keys enthalten.
    with contextlib.suppress(ValidationError):
        settings = GuiOwlSettings(_env_file=PROJECT_ROOT / ".env")
    if settings is None:
        pytest.skip("GUI_OWL_API_KEY fehlt oder ist ungültig")
    if settings.gui_owl_base_url == CONTAINER_URL:
        settings = GuiOwlSettings(
            gui_owl_api_key=SecretStr(settings.gui_owl_api_key.get_secret_value()),
            gui_owl_base_url=HOST_URL,
            _env_file=None,
        )
    config = GuiOwlConfig()
    return GuiOwlDecider(
        config, OpenAIChatClient(build_openai(settings, config)), PillowImageScaler()
    )


def _screenshot() -> bytes:
    image = Image.new("RGB", (WIDTH, HEIGHT), (245, 245, 245))
    draw = ImageDraw.Draw(image)
    for label, left, top, width, height in TARGETS:
        draw.rectangle(
            (left, top, left + width, top + height),
            fill=(30, 90, 220),
            outline=(10, 40, 120),
            width=3,
        )
        draw.text(
            (left + width // 2, top + height // 2),
            label,
            fill=(255, 255, 255),
            font_size=24,
            anchor="mm",
        )
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _context(label: str) -> DecisionContext:
    screen = ScreenSize(width=WIDTH, height=HEIGHT)
    task = Task(
        id=f"e2e-kalibrierung-{label.lower()}",
        goal=f"Click on {label}",
        screen=screen,
        allowed_kinds=frozenset({ActionKind.CLICK}),
    )
    observation = Observation(fingerprint=f"fp-{label}", size=screen, image=_screenshot())
    return DecisionContext(task=task, observation=observation, history=())


@pytest.mark.parametrize(
    ("label", "left", "top", "width", "height"), TARGETS, ids=[t[0] for t in TARGETS]
)
def test_click_lands_within_15_px_of_target_center(
    decider: GuiOwlDecider, label: str, left: int, top: int, width: int, height: int
) -> None:
    decision = decider.decide(_context(label))
    print(f"{label}: {decision.action!r} ({decision.rationale})")
    assert isinstance(decision.action, Click)
    center_x = left + width / 2
    center_y = top + height / 2
    distance = math.hypot(decision.action.point.x - center_x, decision.action.point.y - center_y)
    assert distance <= MAX_DISTANCE, f"{label}: {distance:.1f} px von der Mitte entfernt"
