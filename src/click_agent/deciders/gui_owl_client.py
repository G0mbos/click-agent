"""Echter GUI-Owl-Client über das OpenAI-SDK (Spezifikation: docs/SPEC-GUI-OWL-ADAPTER.md)."""

from __future__ import annotations

from collections.abc import Mapping

import httpx2
import openai
from openai.types.chat import ChatCompletion
from pydantic import SecretStr
from pydantic_settings import BaseSettings

from click_agent.deciders.gui_owl import GuiOwlConfig


class GuiOwlSettings(BaseSettings):
    gui_owl_api_key: SecretStr
    gui_owl_base_url: str = "http://localhost:8000/v1"


def build_openai(
    settings: GuiOwlSettings,
    config: GuiOwlConfig,
    *,
    http_client: httpx2.Client | None = None,
) -> openai.OpenAI:
    raise NotImplementedError


class OpenAIChatClient:
    def __init__(self, client: openai.OpenAI) -> None:
        self._client = client

    def create(self, params: Mapping[str, object]) -> ChatCompletion:
        raise NotImplementedError
