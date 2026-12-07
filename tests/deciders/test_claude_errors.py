"""API-Fehler mit Fake-Client (docs/SPEC-CLAUDE-ADAPTER.md 1.1, Abschnitt 8).

Die SDK-Ausnahmen werden direkt gebaut; der Weg über echte HTTP-Statuscodes steht in
`test_claude_http_contract.py`.
"""

from __future__ import annotations

import base64
from collections.abc import Callable

import anthropic
import httpx2
import pytest
from claude_fakes import API_URL, FAKE_PNG, context, make_decider, message, tool_use

from click_agent.core.protocols import DecisionError
from click_agent.deciders.claude import ClaudeFatalError
from click_agent.domain.actions import Click, Point


def _request() -> httpx2.Request:
    return httpx2.Request("POST", API_URL)


def _status_error(
    cls: type[anthropic.APIStatusError], status: int, error_type: str
) -> Callable[[], Exception]:
    def build() -> Exception:
        response = httpx2.Response(
            status,
            request=_request(),
            json={"type": "error", "error": {"type": error_type, "message": "Test"}},
        )
        body = {"type": "error", "error": {"type": error_type, "message": "Test"}}
        return cls(f"Error code: {status}", response=response, body=body)

    return build


TRANSIENT: list[tuple[str, Callable[[], Exception]]] = [
    ("429", _status_error(anthropic.RateLimitError, 429, "rate_limit_error")),
    ("529", _status_error(anthropic.OverloadedError, 529, "overloaded_error")),
    ("500", _status_error(anthropic.InternalServerError, 500, "api_error")),
    ("502", _status_error(anthropic.InternalServerError, 502, "api_error")),
    ("503", _status_error(anthropic.ServiceUnavailableError, 503, "api_error")),
    ("504", _status_error(anthropic.GatewayTimeoutError, 504, "timeout_error")),
    ("408", _status_error(anthropic.RequestTimeoutError, 408, "timeout_error")),
    ("499", _status_error(anthropic.ClientClosedRequestError, 499, "api_error")),
    ("connection", lambda: anthropic.APIConnectionError(request=_request())),
    ("timeout", lambda: anthropic.APITimeoutError(request=_request())),
]

FATAL: list[tuple[str, Callable[[], Exception]]] = [
    ("400", _status_error(anthropic.BadRequestError, 400, "invalid_request_error")),
    ("401", _status_error(anthropic.AuthenticationError, 401, "authentication_error")),
    ("403", _status_error(anthropic.PermissionDeniedError, 403, "permission_error")),
    ("413", _status_error(anthropic.ContentTooLargeError, 413, "request_too_large")),
    ("404", _status_error(anthropic.NotFoundError, 404, "not_found_error")),
    ("409", _status_error(anthropic.ConflictError, 409, "api_error")),
    ("422", _status_error(anthropic.UnprocessableEntityError, 422, "invalid_request_error")),
    ("418-generic", _status_error(anthropic.APIStatusError, 418, "api_error")),
]


@pytest.mark.parametrize("build", [b for _, b in TRANSIENT], ids=[name for name, _ in TRANSIENT])
def test_transient_api_error_is_decision_error_without_usage(
    build: Callable[[], Exception],
) -> None:
    decider, _, _ = make_decider([build()])
    with pytest.raises(DecisionError) as info:
        decider.decide(context())
    assert info.value.usage is None


@pytest.mark.parametrize("build", [b for _, b in FATAL], ids=[name for name, _ in FATAL])
def test_permanent_api_error_is_fatal(build: Callable[[], Exception]) -> None:
    decider, _, _ = make_decider([build()])
    with pytest.raises(ClaudeFatalError):
        decider.decide(context())


@pytest.mark.parametrize(
    ("build", "status", "class_name"),
    [
        (
            _status_error(anthropic.RateLimitError, 429, "rate_limit_error"),
            "429",
            "RateLimitError",
        ),
        (
            _status_error(anthropic.OverloadedError, 529, "overloaded_error"),
            "529",
            "OverloadedError",
        ),
        (
            _status_error(anthropic.RequestTimeoutError, 408, "timeout_error"),
            "408",
            "RequestTimeoutError",
        ),
        (
            _status_error(anthropic.AuthenticationError, 401, "authentication_error"),
            "401",
            "AuthenticationError",
        ),
        (
            _status_error(anthropic.BadRequestError, 400, "invalid_request_error"),
            "400",
            "BadRequestError",
        ),
    ],
    ids=["transient-429", "transient-529", "transient-408", "fatal-401", "fatal-400"],
)
def test_error_message_names_status_code_and_sdk_class(
    build: Callable[[], Exception], status: str, class_name: str
) -> None:
    """Spezifikation 12.4: SDK-Klassenname und Statuscode, der API-Typ allein reicht nicht."""
    decider, _, _ = make_decider([build()])
    with pytest.raises((DecisionError, ClaudeFatalError)) as info:
        decider.decide(context())
    text = str(info.value)
    assert status in text
    assert class_name in text


@pytest.mark.parametrize(
    ("build", "class_name"),
    [
        (lambda: anthropic.APIConnectionError(request=_request()), "APIConnectionError"),
        (lambda: anthropic.APITimeoutError(request=_request()), "APITimeoutError"),
    ],
    ids=["connection", "timeout"],
)
def test_error_message_without_status_names_sdk_class(
    build: Callable[[], Exception], class_name: str
) -> None:
    decider, _, _ = make_decider([build()])
    with pytest.raises(DecisionError) as info:
        decider.decide(context())
    assert class_name in str(info.value)


@pytest.mark.parametrize(
    "build",
    [
        _status_error(anthropic.OverloadedError, 529, "overloaded_error"),
        _status_error(anthropic.BadRequestError, 400, "invalid_request_error"),
    ],
    ids=["transient", "fatal"],
)
def test_error_message_contains_no_image_data(build: Callable[[], Exception]) -> None:
    decider, _, _ = make_decider([build()])
    with pytest.raises((DecisionError, ClaudeFatalError)) as info:
        decider.decide(context())
    assert base64.b64encode(FAKE_PNG).decode() not in str(info.value)


def test_decider_recovers_after_transient_error() -> None:
    """Nach einem vorübergehenden Fehler kann der nächste decide normal weitermachen."""
    decider, client, _ = make_decider(
        [
            _status_error(anthropic.OverloadedError, 529, "overloaded_error")(),
            message([tool_use("left_click", {"coordinate": [10, 20]})]),
        ]
    )
    with pytest.raises(DecisionError):
        decider.decide(context())
    assert decider.decide(context()).action == Click(point=Point(x=21, y=41))
    assert len(client.requests) == 2
