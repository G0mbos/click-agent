"""Gemeinsame Fixtures der e2e-Tests (docs/SPEC-GUI-OWL-ADAPTER.md, Abschnitt 10)."""

from __future__ import annotations

import contextlib
from pathlib import Path

import pytest
from pydantic import SecretStr, ValidationError

from click_agent.deciders.gui_owl import GuiOwlConfig, GuiOwlDecider
from click_agent.deciders.gui_owl_client import GuiOwlSettings, OpenAIChatClient, build_openai
from click_agent.deciders.image_scaler import PillowImageScaler

PROJECT_ROOT = Path(__file__).resolve().parents[2]
CONTAINER_URL = "http://host.docker.internal:8000/v1"
HOST_URL = "http://127.0.0.1:8000/v1"


@pytest.fixture(scope="session")
def gui_owl_decider() -> GuiOwlDecider:
    """Echter GUI-Owl-Decider; Key und URL aus `<Projektwurzel>/.env` bzw. der Umgebung.

    Fehlt der Key, wird übersprungen. Steht die URL auf dem Container-Standard
    (`host.docker.internal`), wird auf dem Host `http://127.0.0.1:8000/v1` genutzt
    (z. B. SSH-Tunnel zum GPU-Server).
    """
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
