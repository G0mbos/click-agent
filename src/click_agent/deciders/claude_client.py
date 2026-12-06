"""Echter Claude-Client: Einstellungen, Fabrik und Wrapper für `MessagesClient`.

Spezifikation: docs/SPEC-CLAUDE-CLIENT.md (Version 1.1).
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Final, override

import anthropic
import httpx2
from anthropic.types import Message
from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from click_agent.deciders.claude import ClaudeConfig

API_BASE_URL: Final = "https://api.anthropic.com"
# Das SDK wiederholt bei 408/409/429/5xx/529 und Verbindungsfehlern (Spezifikation Robustheit, 3).
API_MAX_RETRIES: Final = 3

# Sichtbare ASCII-Zeichen 0x21-0x7E, mindestens eins (Spezifikation 10.1).
_KEY_PATTERN: Final = re.compile(r"[!-~]+")


class ClaudeSettings(BaseSettings):
    """Der API-Key kommt aus der Umgebung oder aus einer explizit übergebenen `.env`."""

    model_config = SettingsConfigDict(
        extra="ignore",
        frozen=True,
        hide_input_in_errors=True,
        env_file_encoding="utf-8",
    )

    anthropic_api_key: SecretStr

    @field_validator("anthropic_api_key")
    @classmethod
    def _check_key(cls, value: SecretStr) -> SecretStr:
        # Die Meldung enthält den Wert bewusst nie.
        if _KEY_PATTERN.fullmatch(value.get_secret_value()) is None:
            raise ValueError(
                "API-Key leer oder mit unerlaubten Zeichen (erlaubt: sichtbares ASCII)"
            )
        return value


class _XApiKeyAnthropic(anthropic.Anthropic):
    """SDK 2.17.0 sendet den Key sonst als `Authorization: Bearer`.

    Die Spezifikation (Abschnitt 6.4 und 10.2) verlangt `x-api-key` und keinen
    Authorization-Header, auch wenn `ANTHROPIC_AUTH_TOKEN` gesetzt ist.
    """

    @property
    @override
    def auth_headers(self) -> dict[str, str]:
        return {} if self.api_key is None else {"x-api-key": self.api_key}


def build_anthropic(
    settings: ClaudeSettings,
    config: ClaudeConfig,
    *,
    http_client: httpx2.Client | None = None,
) -> anthropic.Anthropic:
    key = settings.anthropic_api_key.get_secret_value()
    return _XApiKeyAnthropic(
        api_key=key,
        base_url=API_BASE_URL,
        max_retries=API_MAX_RETRIES,
        timeout=config.timeout_seconds,
        open_telemetry=False,
        http_client=http_client,
    )


class AnthropicMessagesClient:
    def __init__(self, client: anthropic.Anthropic) -> None:
        self._client = client

    def create(self, params: Mapping[str, object]) -> Message:
        if "stream" in params:
            raise ValueError("Der Parameter 'stream' wird nicht unterstützt")
        return self._client.post("/v1/messages", cast_to=Message, body=dict(params))
