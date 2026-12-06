"""`build_anthropic`: feste, sichere Optionen des SDK-Clients (SPEC-CLAUDE-CLIENT.md, 4 und 6.3).

Retries seit SPEC-ROBUSTHEIT.md 1.0, Abschnitt 3: `max_retries == API_MAX_RETRIES` statt 0.

Es wird kein Request gesendet; geprüft werden nur die öffentlichen Attribute des Clients.
"""

from __future__ import annotations

from pathlib import Path

import anthropic
import httpx2
import pytest
from pydantic import SecretStr

from click_agent.deciders import claude_client
from click_agent.deciders.claude import ClaudeConfig
from click_agent.deciders.claude_client import API_BASE_URL, ClaudeSettings, build_anthropic

KEY = "sk-test-GEHEIM-1234567890"  # gitleaks:allow (Test-Dummy, kein echter Key)
ENV_KEY = "sk-test-UMGEBUNG-5555555555"


@pytest.fixture(autouse=True)
def _isolated(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_BASE_URL", "ANTHROPIC_AUTH_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)


def _settings(key: str = KEY) -> ClaudeSettings:
    return ClaudeSettings(anthropic_api_key=SecretStr(key), _env_file=None)


def _handler(request: httpx2.Request) -> httpx2.Response:
    raise AssertionError("In diesen Tests darf kein Request gesendet werden")


def test_api_base_url_is_official_anthropic_host() -> None:
    assert API_BASE_URL == "https://api.anthropic.com"


def test_factory_returns_anthropic_client() -> None:
    assert isinstance(build_anthropic(_settings(), ClaudeConfig()), anthropic.Anthropic)


def test_client_retries_api_max_retries_times() -> None:
    client = build_anthropic(_settings(), ClaudeConfig())
    assert client.max_retries == claude_client.API_MAX_RETRIES


@pytest.mark.parametrize("seconds", [0.5, 12.5, 90.0, 600.0])
def test_client_timeout_comes_from_config(seconds: float) -> None:
    client = build_anthropic(_settings(), ClaudeConfig(timeout_seconds=seconds))
    assert client.timeout == seconds


def test_client_uses_key_from_settings() -> None:
    client = build_anthropic(_settings(), ClaudeConfig())
    assert client.api_key == KEY


def test_client_ignores_api_key_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", ENV_KEY)
    client = build_anthropic(_settings(), ClaudeConfig())
    assert client.api_key == KEY


def test_client_uses_official_base_url() -> None:
    client = build_anthropic(_settings(), ClaudeConfig())
    assert str(client.base_url).startswith(API_BASE_URL)


def test_base_url_from_environment_is_ignored(monkeypatch: pytest.MonkeyPatch) -> None:
    """`ANTHROPIC_BASE_URL` darf den Key nicht an einen fremden Host lenken (Abschnitt 4)."""
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://evil.example")
    client = build_anthropic(_settings(), ClaudeConfig())
    assert str(client.base_url).startswith(API_BASE_URL)
    assert "evil" not in str(client.base_url)


def test_options_hold_with_test_http_client(monkeypatch: pytest.MonkeyPatch) -> None:
    """Auch mit eigenem `http_client` (nur für Tests) gelten Key, Host, Retries und Timeout."""
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://evil.example")
    monkeypatch.setenv("ANTHROPIC_API_KEY", ENV_KEY)
    http_client = anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(_handler))
    client = build_anthropic(
        _settings(), ClaudeConfig(timeout_seconds=7.0), http_client=http_client
    )
    assert client.api_key == KEY
    assert str(client.base_url).startswith(API_BASE_URL)
    assert client.max_retries == claude_client.API_MAX_RETRIES
    assert client.timeout == 7.0


def test_auth_token_from_environment_is_ignored(monkeypatch: pytest.MonkeyPatch) -> None:
    """Klarstellung 1.1, Abschnitt 10.2: Zugangsdaten kommen nur aus den Settings."""
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "tok-test-FREMD-9999999999")
    client = build_anthropic(_settings(), ClaudeConfig())
    assert client.auth_token is None
    assert client.api_key == KEY
