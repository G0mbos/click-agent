"""SDK-Fehler mit Fake-Client (docs/SPEC-GUI-OWL-ADAPTER.md, Abschnitt 8).

Die `openai`-Ausnahmen werden direkt gebaut; der Weg über echte HTTP-Statuscodes und die Retries
des SDK steht in `test_gui_owl_client.py`.
"""

from __future__ import annotations

from collections.abc import Callable

import httpx2
import openai
import pytest
from gui_owl_fakes import answer, completion, context, make_decider

from click_agent.core.protocols import DecisionError
from click_agent.deciders.gui_owl import GuiOwlFatalError
from click_agent.domain.actions import Wait

URL = "http://127.0.0.1:8000/v1/chat/completions"
KEY = "sk-test-GUIOWL-GEHEIM-1234567890"  # gitleaks:allow (Test-Dummy, kein echter Key)


def _request() -> httpx2.Request:
    return httpx2.Request("POST", URL, headers={"authorization": f"Bearer {KEY}"})


def _status_error(cls: type[openai.APIStatusError], status: int) -> Callable[[], Exception]:
    def build() -> Exception:
        body = {"error": {"message": f"Incorrect API key provided: {KEY}", "code": status}}
        response = httpx2.Response(status, request=_request(), json=body)
        return cls(f"Error code: {status} - {body}", response=response, body=body)

    return build


TRANSIENT: list[tuple[str, Callable[[], Exception]]] = [
    ("408", _status_error(openai.APIStatusError, 408)),
    ("409", _status_error(openai.ConflictError, 409)),
    ("429", _status_error(openai.RateLimitError, 429)),
    ("500", _status_error(openai.InternalServerError, 500)),
    ("502", _status_error(openai.InternalServerError, 502)),
    ("503", _status_error(openai.InternalServerError, 503)),
    ("504", _status_error(openai.InternalServerError, 504)),
    ("connection", lambda: openai.APIConnectionError(request=_request())),
    ("timeout", lambda: openai.APITimeoutError(request=_request())),
]

FATAL: list[tuple[str, Callable[[], Exception]]] = [
    ("400", _status_error(openai.BadRequestError, 400)),
    ("401", _status_error(openai.AuthenticationError, 401)),
    ("403", _status_error(openai.PermissionDeniedError, 403)),
    ("404", _status_error(openai.NotFoundError, 404)),
]


@pytest.mark.parametrize("build", [b for _, b in TRANSIENT], ids=[n for n, _ in TRANSIENT])
def test_transient_error_is_decision_error(build: Callable[[], Exception]) -> None:
    decider, _, _ = make_decider([build()])
    with pytest.raises(DecisionError):
        decider.decide(context())


@pytest.mark.parametrize("build", [b for _, b in FATAL], ids=[n for n, _ in FATAL])
def test_permanent_error_is_fatal(build: Callable[[], Exception]) -> None:
    decider, _, _ = make_decider([build()])
    with pytest.raises(GuiOwlFatalError):
        decider.decide(context())


def test_fatal_error_is_not_a_decision_error() -> None:
    """Sonst würde der Laufkern es als Fehlversuch zählen statt mit CRASH zu enden."""
    assert not issubclass(GuiOwlFatalError, DecisionError)


@pytest.mark.parametrize(
    "build", [b for _, b in TRANSIENT + FATAL], ids=[n for n, _ in TRANSIENT + FATAL]
)
def test_error_message_never_contains_the_key(build: Callable[[], Exception]) -> None:
    decider, _, _ = make_decider([build()])
    with pytest.raises((DecisionError, GuiOwlFatalError)) as info:
        decider.decide(context())
    assert KEY not in str(info.value)
    assert KEY not in repr(info.value)
    assert "GEHEIM" not in str(info.value)


def test_decider_works_again_after_transient_error() -> None:
    decider, _, _ = make_decider(
        [openai.APIConnectionError(request=_request()), answer("Wait.", "wait", time=2)]
    )
    with pytest.raises(DecisionError):
        decider.decide(context())
    assert decider.decide(context()).action == Wait(seconds=2)


def test_api_error_during_retry_after_format_error_is_still_mapped() -> None:
    decider, _, _ = make_decider([completion("kaputt"), _status_error(openai.NotFoundError, 404)()])
    with pytest.raises(GuiOwlFatalError):
        decider.decide(context())


NAMED: list[tuple[str, str, Callable[[], Exception]]] = [
    ("timeout", "APITimeoutError", lambda: openai.APITimeoutError(request=_request())),
    ("connection", "APIConnectionError", lambda: openai.APIConnectionError(request=_request())),
    ("429", "RateLimitError", _status_error(openai.RateLimitError, 429)),
    ("503", "InternalServerError", _status_error(openai.InternalServerError, 503)),
    ("404", "NotFoundError", _status_error(openai.NotFoundError, 404)),
    ("401", "AuthenticationError", _status_error(openai.AuthenticationError, 401)),
]


@pytest.mark.parametrize(
    ("name", "build"), [(n, b) for _, n, b in NAMED], ids=[i for i, _, _ in NAMED]
)
def test_error_message_names_the_sdk_exception_type(
    name: str, build: Callable[[], Exception]
) -> None:
    """Zur Fehlersuche nennt die Meldung die SDK-Klasse, aber weiterhin nie den Key."""
    decider, _, _ = make_decider([build()])
    with pytest.raises((DecisionError, GuiOwlFatalError)) as info:
        decider.decide(context())
    assert name in str(info.value)
    assert "NoneType" not in str(info.value)
    assert KEY not in str(info.value)


@pytest.mark.parametrize(
    ("status", "build"),
    [
        (429, _status_error(openai.RateLimitError, 429)),
        (503, _status_error(openai.InternalServerError, 503)),
        (404, _status_error(openai.NotFoundError, 404)),
    ],
    ids=["429", "503", "404"],
)
def test_status_error_message_names_the_status_code(
    status: int, build: Callable[[], Exception]
) -> None:
    decider, _, _ = make_decider([build()])
    with pytest.raises((DecisionError, GuiOwlFatalError)) as info:
        decider.decide(context())
    assert str(status) in str(info.value)
