"""Echter GUI-Owl-Client über das OpenAI-SDK (Spezifikation: docs/SPEC-GUI-OWL-ADAPTER.md)."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Final

import httpx2
import openai
from openai.types.chat import ChatCompletion
from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from click_agent.deciders.gui_owl import GuiOwlConfig

# Das SDK wiederholt bei Verbindungsfehlern, 408, 409, 429 und 5xx (Spezifikation 2).
API_MAX_RETRIES: Final = 2

# Sichtbare ASCII-Zeichen 0x21-0x7E, mindestens eins.
_KEY_PATTERN: Final = re.compile(r"[!-~]+")
# Nur diese Adressen: Der Key soll nie an fremde Hosts gehen (Spezifikation 2).
_URL_PATTERN: Final = re.compile(
    r"http://(host\.docker\.internal|127\.0\.0\.1|localhost):[0-9]{2,5}/v1"
)
# Modellname des vLLM-Servers (`--served-model-name`).
_MODEL_PATTERN: Final = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")


class GuiOwlSettings(BaseSettings):
    """Key und Basis-URL kommen aus der Umgebung oder aus einer explizit übergebenen `.env`."""

    model_config = SettingsConfigDict(
        extra="ignore",
        frozen=True,
        hide_input_in_errors=True,
        env_file_encoding="utf-8",
    )

    gui_owl_api_key: SecretStr
    gui_owl_base_url: str = "http://host.docker.internal:8000/v1"
    gui_owl_model: str = "gui-owl-1.5-8b"

    @field_validator("gui_owl_api_key")
    @classmethod
    def _check_key(cls, value: SecretStr) -> SecretStr:
        # Die Meldung enthält den Wert bewusst nie.
        if _KEY_PATTERN.fullmatch(value.get_secret_value()) is None:
            raise ValueError(
                "API-Key leer oder mit unerlaubten Zeichen (erlaubt: sichtbares ASCII)"
            )
        return value

    @field_validator("gui_owl_base_url")
    @classmethod
    def _check_url(cls, value: str) -> str:
        if _URL_PATTERN.fullmatch(value) is None:
            raise ValueError(
                "GUI_OWL_BASE_URL: erlaubt nur http://host.docker.internal, 127.0.0.1 oder "
                "localhost mit Port und Pfad /v1"
            )
        return value

    @field_validator("gui_owl_model")
    @classmethod
    def _check_model(cls, value: str) -> str:
        if _MODEL_PATTERN.fullmatch(value) is None:
            raise ValueError(
                "GUI_OWL_MODEL: erlaubt sind Buchstaben, Ziffern, Punkt, Unterstrich und "
                "Bindestrich (1 bis 64 Zeichen, erstes Zeichen Buchstabe oder Ziffer)"
            )
        return value


def build_openai(
    settings: GuiOwlSettings,
    config: GuiOwlConfig,
    *,
    http_client: httpx2.Client | None = None,
) -> openai.OpenAI:
    # Key und URL nur aus den Einstellungen, nie aus OPENAI_*-Variablen der Umgebung.
    return openai.OpenAI(
        api_key=settings.gui_owl_api_key.get_secret_value(),
        base_url=settings.gui_owl_base_url,
        max_retries=API_MAX_RETRIES,
        timeout=config.timeout_seconds,
        http_client=http_client,
    )


class OpenAIChatClient:
    def __init__(self, client: openai.OpenAI) -> None:
        self._client = client

    def create(self, params: Mapping[str, object]) -> ChatCompletion:
        if "stream" in params:
            raise ValueError("Der Parameter 'stream' wird nicht unterstützt")
        return self._client.post("/chat/completions", cast_to=ChatCompletion, body=dict(params))
