"""Optionaler Live-Test: Zuordnen mit echtem GUI-Owl (docs/SPEC-ZUORDNEN.md, Abschnitte 3 und 7).

Läuft nur mit `-m e2e`. Übersprungen, wenn `GUI_OWL_API_KEY` fehlt oder der Server (z. B. der
SSH-Tunnel auf 127.0.0.1:8000) nicht erreichbar ist. Erwartung: Der Porto-Text wird dem Plan
`barbuchung` zugeordnet; jedes Feld hat einen Wert oder eine Frage, und alle Werte ohne Frage
erfüllen Format und Muster. Ein Text ohne passenden Plan ergibt `kein_plan`.
"""

from __future__ import annotations

import contextlib
import re
from pathlib import Path

import openai
import pytest
from pydantic import SecretStr, ValidationError

from click_agent.assign import Assignment, CatalogEntry, assign, build_catalog
from click_agent.deciders.gui_owl import GuiOwlConfig
from click_agent.deciders.gui_owl_client import GuiOwlSettings, OpenAIChatClient, build_openai
from click_agent.ui.plan import load_templates
from click_agent.values import normalize

pytestmark = pytest.mark.e2e

PROJECT_ROOT = Path(__file__).resolve().parents[2]
TASKS = PROJECT_ROOT / "sandbox" / "tasks"
CONTAINER_URL = "http://host.docker.internal:8000/v1"
HOST_URL = "http://127.0.0.1:8000/v1"
PORTO_TEXT = "Porto bar bezahlt: 8,50 € am 3.11.2026, Beleg K-0815, Briefmarken, Konto 4910"
OTHER_TEXT = "Öffne den Taschenrechner und rechne 12 mal 7."


@pytest.fixture(scope="module")
def client() -> OpenAIChatClient:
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
    raw = build_openai(settings, GuiOwlConfig())
    try:
        raw.models.list()
    except openai.APIConnectionError:
        pytest.skip("GUI-Owl-Server nicht erreichbar")
    return OpenAIChatClient(raw)


@pytest.fixture(scope="module")
def catalog() -> tuple[CatalogEntry, ...]:
    return build_catalog(load_templates(TASKS), TASKS)


def live_assign(
    text: str, catalog: tuple[CatalogEntry, ...], client: OpenAIChatClient
) -> Assignment:
    return assign(text, catalog, client, GuiOwlConfig().model)


def test_porto_text_is_assigned_to_barbuchung(
    client: OpenAIChatClient, catalog: tuple[CatalogEntry, ...]
) -> None:
    result = live_assign(PORTO_TEXT, catalog, client)
    assert result.status == "ok"
    assert result.plan == "barbuchung"
    assert result.template == "gnucash-porto-plan"
    entry = next(item for item in catalog if item.name == "barbuchung")
    assert {item.name for item in result.fields} == set(entry.plan.placeholders)
    for item in result.fields:
        if item.issue is None:
            assert item.value is not None, item.name
            placeholder = entry.plan.placeholders[item.name]
            assert normalize(placeholder, item.value) == item.value, item.name
            if placeholder.muster is not None:
                assert re.fullmatch(placeholder.muster, item.value), item.name


def test_unrelated_text_gets_no_plan(
    client: OpenAIChatClient, catalog: tuple[CatalogEntry, ...]
) -> None:
    result = live_assign(OTHER_TEXT, catalog, client)
    assert result.status == "kein_plan"
    assert result.fields == ()
