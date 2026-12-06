"""`ClaudeSettings`: Laden und Geheimhaltung des API-Keys (SPEC-CLAUDE-CLIENT.md, 3, 6.1, 6.2).

- Jede `.env` liegt in `tmp_path`, das Arbeitsverzeichnis ist `tmp_path`: Die echte `.env` im
  Projekt wird nie gelesen (Garantie 8).
- Der Test-Key ist markant, damit ein Leck in einer Ausgabe eindeutig auffällt.
"""

from __future__ import annotations

import re
import string
from pathlib import Path

import pytest
from hypothesis import HealthCheck, example, given, settings
from hypothesis import strategies as st
from pydantic import SecretStr, ValidationError

from click_agent.deciders.claude_client import ClaudeSettings

ENV_NAME = "ANTHROPIC_API_KEY"
KEY = "sk-test-GEHEIM-1234567890"  # gitleaks:allow (Test-Dummy, kein echter Key)
OTHER_KEY = "sk-test-ANDERS-0987654321"  # gitleaks:allow (Test-Dummy, kein echter Key)
FOREIGN_VALUE = "geheim-xyz-FREMD-4711"

# Ungültige Keys: leer, nur Leerraum, Leerraum am Rand oder innen (Abschnitt 3).
INVALID_KEYS = [
    pytest.param("", id="leer"),
    pytest.param(" ", id="nur-leerzeichen"),
    pytest.param(" \t\n", id="nur-leerraum"),
    pytest.param(f" {KEY}", id="leerzeichen-vorne"),
    pytest.param(f"{KEY} ", id="leerzeichen-hinten"),
    pytest.param(f"{KEY}\n", id="zeilenumbruch-hinten"),
    pytest.param(f"\t{KEY}", id="tab-vorne"),
    pytest.param("sk-test-GEHEIM 1234567890", id="leerzeichen-innen"),
    pytest.param("sk-test-GEHEIM\n1234567890", id="zeilenumbruch-innen"),
    pytest.param("sk-test-GEHEIM\t1234567890", id="tab-innen"),
    pytest.param("sk-test-GEHEIM\r\n1234567890", id="crlf-innen"),
]

# Davon die Keys mit markantem Inhalt (bei "" oder " " ist ein Leck nicht erkennbar).
MARKED_INVALID_KEYS = [
    pytest.param(f" {KEY}", id="leerzeichen-vorne"),
    pytest.param(f"{KEY} ", id="leerzeichen-hinten"),
    pytest.param(f"{KEY}\n", id="zeilenumbruch-hinten"),
    pytest.param("sk-test-GEHEIM 1234567890", id="leerzeichen-innen"),
    pytest.param("sk-test-GEHEIM\n1234567890", id="zeilenumbruch-innen"),
]


# Klarstellung 1.1, Abschnitt 10.1: nur sichtbares ASCII 0x21-0x7E. Alle Fälle sind markant.
NON_ASCII_KEYS = [
    pytest.param("sk-test-GEHEIM\u00a01234567890", id="nbsp-innen"),
    pytest.param(f"\u00a0{KEY}", id="nbsp-vorne"),
    pytest.param(f"{KEY}\u00a0", id="nbsp-hinten"),
    pytest.param("sk-test-GEHEIM\u20031234567890", id="em-space-innen"),
    pytest.param("sk-test-GEHEIM\u200b1234567890", id="zero-width-space-innen"),
    pytest.param(f"{KEY}\u200b", id="zero-width-space-hinten"),
    pytest.param("sk-test-GEHEIM-\u00e41234567890", id="umlaut"),
    pytest.param("sk-test-GEHEIM-\u20ac1234567890", id="euro"),
    pytest.param("sk-test-GEHEIM\x001234567890", id="nul"),
    pytest.param("sk-test-GEHEIM\x7f1234567890", id="del"),
    pytest.param("sk-test-GEHEIM\x011234567890", id="steuerzeichen-01"),
    pytest.param("sk-test-GEHEIM\x1b1234567890", id="escape"),
]
# Ohne NUL: Umgebungsvariablen können kein `\x00` enthalten (`ValueError` beim Setzen).
NON_ASCII_ENV_KEYS = [p for p in NON_ASCII_KEYS if p.id != "nul"]


@pytest.fixture(autouse=True)
def _isolated(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Keine echte Umgebung und keine echte `.env`: leeres Arbeitsverzeichnis, Key entfernt."""
    monkeypatch.delenv(ENV_NAME, raising=False)
    monkeypatch.chdir(tmp_path)


def _env_file(directory: Path, content: str, name: str = "test.env") -> Path:
    path = directory / name
    path.write_bytes(content.encode("utf-8"))
    return path.resolve()


def _dotenv_line(key: str) -> str:
    """`.env`-Zeile, die den Key exakt erhält (doppelte Anführungszeichen, `\\n` als Escape)."""
    escaped = key.replace("\\", "\\\\").replace('"', '\\"')
    escaped = escaped.replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t")
    return f'{ENV_NAME}="{escaped}"\n'


def _leaks(secret: str, *texts: str) -> list[str]:
    """Teile des Geheimnisses, die in einem Text vorkommen (ganzer Wert und markante Teile).

    Teile sind die Stücke zwischen Zeichen außerhalb von 0x21-0x7E, ab 8 Zeichen Länge.
    """
    parts = {secret, *(p for p in re.split(r"[^\x21-\x7e]+", secret) if len(p) >= 8)}
    return [p for p in parts if any(p in t for t in texts)]


def _error_texts(exc: ValidationError) -> tuple[str, str]:
    return str(exc), repr(exc)


# --- Laden (Garantie 1) ---------------------------------------------------------------------


def test_key_is_read_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ENV_NAME, KEY)
    settings = ClaudeSettings(_env_file=None)
    assert settings.anthropic_api_key.get_secret_value() == KEY


def test_key_is_read_from_explicit_env_file(tmp_path: Path) -> None:
    path = _env_file(tmp_path, f"{ENV_NAME}={KEY}\n")
    settings = ClaudeSettings(_env_file=path)
    assert settings.anthropic_api_key.get_secret_value() == KEY


def test_key_is_read_from_env_file_with_utf8_comment(tmp_path: Path) -> None:
    path = _env_file(tmp_path, f"# Schlüssel für Größenmessung\n{ENV_NAME}={KEY}\n")
    settings = ClaudeSettings(_env_file=path)
    assert settings.anthropic_api_key.get_secret_value() == KEY


def test_environment_takes_precedence_over_env_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    path = _env_file(tmp_path, f"{ENV_NAME}={OTHER_KEY}\n")
    monkeypatch.setenv(ENV_NAME, KEY)
    settings = ClaudeSettings(_env_file=path)
    assert settings.anthropic_api_key.get_secret_value() == KEY


def test_init_argument_takes_precedence_over_environment_and_env_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    path = _env_file(tmp_path, f"{ENV_NAME}=sk-test-DATEI-1111111111\n")
    monkeypatch.setenv(ENV_NAME, OTHER_KEY)
    settings = ClaudeSettings(anthropic_api_key=SecretStr(KEY), _env_file=path)
    assert settings.anthropic_api_key.get_secret_value() == KEY


def test_missing_env_file_is_fine_when_environment_has_key(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv(ENV_NAME, KEY)
    missing = (tmp_path / "gibt-es-nicht.env").resolve()
    assert not missing.exists()
    settings = ClaudeSettings(_env_file=missing)
    assert settings.anthropic_api_key.get_secret_value() == KEY


def test_missing_key_everywhere_is_validation_error(tmp_path: Path) -> None:
    missing = (tmp_path / "gibt-es-nicht.env").resolve()
    with pytest.raises(ValidationError):
        ClaudeSettings(_env_file=missing)


def test_missing_key_without_env_file_is_validation_error() -> None:
    with pytest.raises(ValidationError):
        ClaudeSettings(_env_file=None)


def test_env_file_without_key_is_validation_error(tmp_path: Path) -> None:
    path = _env_file(tmp_path, f"OTHER_SECRET={FOREIGN_VALUE}\n")
    with pytest.raises(ValidationError):
        ClaudeSettings(_env_file=path)


def test_env_file_in_working_directory_is_not_read_by_default(tmp_path: Path) -> None:
    """Kein `env_file` in `model_config`: eine `.env` im Arbeitsverzeichnis bleibt unbeachtet."""
    _env_file(tmp_path, f"{ENV_NAME}={KEY}\n", name=".env")
    with pytest.raises(ValidationError):
        ClaudeSettings()


def test_foreign_keys_in_env_file_are_ignored(tmp_path: Path) -> None:
    path = _env_file(
        tmp_path, f"OTHER_SECRET={FOREIGN_VALUE}\n{ENV_NAME}={KEY}\nANTHROPIC_BASE_URL=x\n"
    )
    settings = ClaudeSettings(_env_file=path)
    assert settings.anthropic_api_key.get_secret_value() == KEY
    assert set(type(settings).model_fields) == {"anthropic_api_key"}


def test_settings_are_frozen(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ENV_NAME, KEY)
    settings = ClaudeSettings(_env_file=None)
    field = "anthropic_api_key"  # über setattr, weil mypy die Zuweisung schon statisch ablehnt
    with pytest.raises(ValidationError):
        setattr(settings, field, SecretStr(OTHER_KEY))
    assert settings.anthropic_api_key.get_secret_value() == KEY


# --- Prüfung des Keys (Garantie 1) ----------------------------------------------------------


@pytest.mark.parametrize("key", INVALID_KEYS)
def test_invalid_key_from_init_argument_is_rejected(key: str) -> None:
    with pytest.raises(ValidationError):
        ClaudeSettings(anthropic_api_key=SecretStr(key), _env_file=None)


@pytest.mark.parametrize("key", INVALID_KEYS)
def test_invalid_key_from_environment_is_rejected(
    monkeypatch: pytest.MonkeyPatch, key: str
) -> None:
    monkeypatch.setenv(ENV_NAME, key)
    with pytest.raises(ValidationError):
        ClaudeSettings(_env_file=None)


@pytest.mark.parametrize("key", INVALID_KEYS)
def test_invalid_key_from_env_file_is_rejected(tmp_path: Path, key: str) -> None:
    path = _env_file(tmp_path, _dotenv_line(key))
    with pytest.raises(ValidationError):
        ClaudeSettings(_env_file=path)


@pytest.mark.parametrize(
    "key",
    [
        "x",
        "!",
        "~",
        "sk-ant-api03-abc_DEF-123",
        "ohne-praefix-0123456789",
        "a" * 300,
        string.punctuation,
    ],
    ids=[
        "ein-zeichen",
        "grenze-0x21",
        "grenze-0x7e",
        "sk-ant",
        "ohne-praefix",
        "lang",
        "satzzeichen",
    ],
)
def test_any_nonempty_visible_ascii_key_is_accepted(
    monkeypatch: pytest.MonkeyPatch, key: str
) -> None:
    """Keine Prüfung auf den Präfix `sk-ant-` (Abschnitt 3)."""
    monkeypatch.setenv(ENV_NAME, key)
    settings = ClaudeSettings(_env_file=None)
    assert settings.anthropic_api_key.get_secret_value() == key


@pytest.mark.parametrize("key", NON_ASCII_KEYS)
def test_key_outside_visible_ascii_from_init_argument_is_rejected_without_leak(key: str) -> None:
    with pytest.raises(ValidationError) as info:
        ClaudeSettings(anthropic_api_key=SecretStr(key), _env_file=None)
    texts = _error_texts(info.value)
    assert _leaks(key, *texts) == []
    assert all("GEHEIM" not in t for t in texts)


@pytest.mark.parametrize("key", NON_ASCII_ENV_KEYS)
def test_key_outside_visible_ascii_from_environment_is_rejected_without_leak(
    monkeypatch: pytest.MonkeyPatch, key: str
) -> None:
    monkeypatch.setenv(ENV_NAME, key)
    with pytest.raises(ValidationError) as info:
        ClaudeSettings(_env_file=None)
    texts = _error_texts(info.value)
    assert _leaks(key, *texts) == []
    assert all("GEHEIM" not in t for t in texts)


@pytest.mark.parametrize("key", NON_ASCII_KEYS)
def test_key_outside_visible_ascii_from_env_file_is_rejected_without_leak(
    tmp_path: Path, key: str
) -> None:
    """Geprüft: python-dotenv reicht diese Werte in Anführungszeichen unverändert durch."""
    path = _env_file(tmp_path, _dotenv_line(key))
    with pytest.raises(ValidationError) as info:
        ClaudeSettings(_env_file=path)
    texts = _error_texts(info.value)
    assert _leaks(key, *texts) == []
    assert all("GEHEIM" not in t for t in texts)


# --- Geheimhaltung (Garantie 2) -------------------------------------------------------------


def test_valid_settings_never_show_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ENV_NAME, KEY)
    settings = ClaudeSettings(_env_file=None)
    outputs = (repr(settings), str(settings), settings.model_dump_json())
    assert _leaks(KEY, *outputs) == []
    assert all("GEHEIM" not in o for o in outputs)


def test_valid_settings_from_env_file_never_show_key_or_foreign_value(tmp_path: Path) -> None:
    path = _env_file(tmp_path, f"OTHER_SECRET={FOREIGN_VALUE}\n{ENV_NAME}={KEY}\n")
    settings = ClaudeSettings(_env_file=path)
    outputs = (repr(settings), str(settings), settings.model_dump_json())
    assert _leaks(KEY, *outputs) == []
    assert all(FOREIGN_VALUE not in o for o in outputs)


@pytest.mark.parametrize("key", MARKED_INVALID_KEYS)
def test_error_for_invalid_key_from_environment_never_shows_key(
    monkeypatch: pytest.MonkeyPatch, key: str
) -> None:
    monkeypatch.setenv(ENV_NAME, key)
    with pytest.raises(ValidationError) as info:
        ClaudeSettings(_env_file=None)
    texts = _error_texts(info.value)
    assert _leaks(key, *texts) == []
    assert all("GEHEIM" not in t for t in texts)


@pytest.mark.parametrize("key", MARKED_INVALID_KEYS)
def test_error_for_invalid_key_from_env_file_never_shows_key(tmp_path: Path, key: str) -> None:
    path = _env_file(tmp_path, _dotenv_line(key))
    with pytest.raises(ValidationError) as info:
        ClaudeSettings(_env_file=path)
    texts = _error_texts(info.value)
    assert _leaks(key, *texts) == []
    assert all("GEHEIM" not in t for t in texts)


@pytest.mark.parametrize("key", MARKED_INVALID_KEYS)
def test_error_for_invalid_key_from_init_argument_never_shows_key(key: str) -> None:
    with pytest.raises(ValidationError) as info:
        ClaudeSettings(anthropic_api_key=SecretStr(key), _env_file=None)
    texts = _error_texts(info.value)
    assert _leaks(key, *texts) == []
    assert all("GEHEIM" not in t for t in texts)


def test_error_with_invalid_key_never_shows_foreign_env_file_value(tmp_path: Path) -> None:
    path = _env_file(
        tmp_path, f"OTHER_SECRET={FOREIGN_VALUE}\n" + _dotenv_line(f"{KEY} ") + "EXTRA=wert-123\n"
    )
    with pytest.raises(ValidationError) as info:
        ClaudeSettings(_env_file=path)
    texts = _error_texts(info.value)
    assert all(FOREIGN_VALUE not in t for t in texts)
    assert _leaks(KEY, *texts) == []


def test_error_for_missing_key_never_shows_foreign_env_file_value(tmp_path: Path) -> None:
    path = _env_file(tmp_path, f"OTHER_SECRET={FOREIGN_VALUE}\n")
    with pytest.raises(ValidationError) as info:
        ClaudeSettings(_env_file=path)
    assert all(FOREIGN_VALUE not in t for t in _error_texts(info.value))


# --- Property-based -------------------------------------------------------------------------

_KEY_CHARS = st.text(alphabet=string.ascii_letters + string.digits + "-_", min_size=1, max_size=40)
_WHITESPACE = st.text(alphabet=string.whitespace, min_size=1, max_size=3)


@st.composite
def _keys_with_whitespace(draw: st.DrawFn) -> str:
    """Markanter Key (`GEHEIM` + Zufallsteil) mit Leerraum vorne, hinten oder innen."""
    core = "sk-GEHEIM-" + draw(_KEY_CHARS)
    position = draw(st.integers(min_value=0, max_value=len(core)))
    return core[:position] + draw(_WHITESPACE) + core[position:]


# Die autouse-Fixture setzt nur Umgebung und Arbeitsverzeichnis; für alle Beispiele gleich.
_FIXTURE_OK = settings(suppress_health_check=[HealthCheck.function_scoped_fixture])


def _neutral_key(key: str) -> str:
    """Key derselben Form: jedes sichtbare Zeichen durch `x` ersetzt, Leerraum bleibt."""
    return re.sub(r"[!-~]", "x", key)


def _leaks_beyond_baseline(key: str, texts: tuple[str, ...]) -> list[str]:
    """Wie `_leaks`, aber ohne Teile, die schon im Fehlertext eines neutralen Keys stehen.

    Zufallsteile können Wörter der festen Meldung treffen (z. B. `anthropi` aus dem
    Feldnamen `anthropic_api_key`). Das ist kein Leck: Der Text steht dort auch ohne den Key.
    Der ganze Key und jeder Teil mit `GEHEIM` kann in der Vergleichsmeldung nicht vorkommen,
    zählt also weiter streng.
    """
    with pytest.raises(ValidationError) as info:
        ClaudeSettings(anthropic_api_key=SecretStr(_neutral_key(key)), _env_file=None)
    baseline = _error_texts(info.value)
    return [p for p in _leaks(key, *texts) if not any(p in t for t in baseline)]


@_FIXTURE_OK
@given(key=_keys_with_whitespace())
# Gegenbeispiel 2026-12-07: `anthropi` steht im Feldnamen, Fehlalarm des alten Tests.
@example(key="sk-GEHEIM- anthropi")
def test_property_key_with_whitespace_is_rejected_without_leak(key: str) -> None:
    with pytest.raises(ValidationError) as info:
        ClaudeSettings(anthropic_api_key=SecretStr(key), _env_file=None)
    texts = _error_texts(info.value)
    assert _leaks_beyond_baseline(key, texts) == []
    assert all("GEHEIM" not in t for t in texts)


_VISIBLE_ASCII = "".join(chr(c) for c in range(0x21, 0x7F))
# Jedes Zeichen außerhalb von 0x21-0x7E (ohne Surrogate, die kein gültiger Text sind).
_FORBIDDEN_CHAR = st.characters(
    exclude_categories=["Cs"],
    exclude_characters=_VISIBLE_ASCII,
)


@st.composite
def _keys_with_forbidden_char(draw: st.DrawFn) -> str:
    """Markanter Key mit mindestens einem Zeichen außerhalb von 0x21-0x7E an beliebiger Stelle.

    Der Zufallsteil besteht nur aus Ziffern, damit kein Teil zufällig wie ein Wort der
    Fehlermeldung aussieht.
    """
    core = "sk-GEHEIM-" + draw(st.text(alphabet=string.digits, max_size=20))
    extra = draw(st.text(alphabet=_FORBIDDEN_CHAR, min_size=1, max_size=3))
    position = draw(st.integers(min_value=0, max_value=len(core)))
    tail = draw(st.text(alphabet=_FORBIDDEN_CHAR | st.sampled_from(string.digits), max_size=5))
    return core[:position] + extra + core[position:] + tail


@_FIXTURE_OK
@given(key=_keys_with_forbidden_char())
def test_property_key_with_char_outside_visible_ascii_is_rejected_without_leak(key: str) -> None:
    with pytest.raises(ValidationError) as info:
        ClaudeSettings(anthropic_api_key=SecretStr(key), _env_file=None)
    texts = _error_texts(info.value)
    assert _leaks(key, *texts) == []
    assert all("GEHEIM" not in t for t in texts)


@_FIXTURE_OK
@given(key=st.text(alphabet=_FORBIDDEN_CHAR, min_size=1, max_size=10))
def test_property_key_only_of_forbidden_chars_is_rejected(key: str) -> None:
    with pytest.raises(ValidationError):
        ClaudeSettings(anthropic_api_key=SecretStr(key), _env_file=None)


@_FIXTURE_OK
@given(key=st.text(alphabet=_VISIBLE_ASCII, min_size=1, max_size=200))
def test_property_any_visible_ascii_key_is_accepted(key: str) -> None:
    settings = ClaudeSettings(anthropic_api_key=SecretStr(key), _env_file=None)
    assert settings.anthropic_api_key.get_secret_value() == key


@_FIXTURE_OK
@given(key=_KEY_CHARS)
def test_property_key_without_whitespace_is_accepted_and_hidden(key: str) -> None:
    secret = f"sk-GEHEIM-{key}"
    settings = ClaudeSettings(anthropic_api_key=SecretStr(secret), _env_file=None)
    assert settings.anthropic_api_key.get_secret_value() == secret
    for output in (repr(settings), str(settings), settings.model_dump_json()):
        assert "GEHEIM" not in output
