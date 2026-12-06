"""Property-Tests für den Claude-Adapter (docs/SPEC-CLAUDE-ADAPTER.md, Garantien 1 bis 5, 7, 8).

Die Strategien bauen nur reine Daten (dicts, ints, strings); Domänenobjekte entstehen erst im Test.
"""

from __future__ import annotations

import itertools
from collections.abc import Mapping
from fractions import Fraction

import pytest
from anthropic.types import Message
from claude_fakes import (
    CUSTOM_TOOLS,
    DISABLED_MEMBERS,
    ENABLED_MEMBERS,
    FAKE_PNG,
    TOOLSET_TYPE,
    all_images,
    as_dict,
    as_list,
    blocks_of,
    context,
    make_decider,
    make_task,
    message,
    messages_of,
    observation,
    plain,
    step,
    tool_results,
    tool_use,
)
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from click_agent.core.protocols import DecisionError, StepOutcome, StepRecord
from click_agent.deciders.claude import ClaudeFatalError
from click_agent.domain.actions import (
    Action,
    Click,
    Drag,
    Finish,
    Point,
    RequestInput,
    Scroll,
)
from click_agent.domain.geometry import ScreenGeometry
from click_agent.domain.task import ScreenSize

# --- Strategien (nur Daten) -----------------------------------------------------------------

_json_scalar = st.one_of(
    st.none(),
    st.booleans(),
    st.integers(min_value=-(2**40), max_value=2**40),
    st.floats(allow_nan=False, allow_infinity=False),
    st.text(max_size=20),
)
_json = st.recursive(
    _json_scalar,
    lambda inner: st.one_of(
        st.lists(inner, max_size=4), st.dictionaries(st.text(max_size=8), inner, max_size=4)
    ),
    max_leaves=10,
)
_coordinate = st.one_of(
    st.lists(st.integers(min_value=-50, max_value=3000), min_size=2, max_size=2),
    _json,
)
_field_values: dict[str, st.SearchStrategy[object]] = {
    "coordinate": _coordinate,
    "start_coordinate": _coordinate,
    "text": st.one_of(
        st.sampled_from(["", "ctrl+s", "Return", "shift", "hallo", "hyperkey", "a+a"]), _json
    ),
    "scroll_direction": st.one_of(st.sampled_from(["up", "down", "left", "right"]), _json),
    "scroll_amount": st.one_of(st.integers(min_value=-5, max_value=200), _json),
    "duration": st.one_of(st.integers(min_value=-2, max_value=400), _json),
    "repeat": st.one_of(st.integers(min_value=-1, max_value=3), _json),
    "status": st.one_of(st.sampled_from(["success", "failure"]), _json),
    "reason": st.one_of(st.text(max_size=20), _json),
    "question": st.one_of(st.text(max_size=20), _json),
}
_tool_input = st.fixed_dictionaries({}, optional=_field_values).flatmap(
    lambda known: st.dictionaries(st.text(max_size=6), _json, max_size=2).map(
        lambda extra: {**extra, **known}
    )
)
_tool_name = st.one_of(
    st.sampled_from([*ENABLED_MEMBERS, *DISABLED_MEMBERS, *CUSTOM_TOOLS]),
    st.text(max_size=12),
)
_screen_dims = st.tuples(
    st.integers(min_value=1, max_value=4000), st.integers(min_value=1, max_value=3000)
)
_stop_reason = st.sampled_from(
    [
        "tool_use",
        "end_turn",
        "max_tokens",
        "stop_sequence",
        "pause_turn",
        "refusal",
        "model_context_window_exceeded",
        None,
    ]
)
_text_block = st.builds(lambda t: {"type": "text", "text": t}, st.text(max_size=30))
_thinking_block = st.builds(
    lambda t, s: {"type": "thinking", "thinking": t, "signature": s},
    st.text(max_size=20),
    st.text(min_size=1, max_size=10),
)
_redacted_block = st.builds(
    lambda d: {"type": "redacted_thinking", "data": d}, st.text(min_size=1, max_size=10)
)


@st.composite
def _content(draw: st.DrawFn) -> list[dict[str, object]]:
    """1 bis 5 Blöcke gemischt; tool_use-IDs eindeutig innerhalb der Antwort."""
    count = draw(st.integers(min_value=1, max_value=5))
    blocks: list[dict[str, object]] = []
    for index in range(count):
        kind = draw(st.sampled_from(["tool_use", "text", "thinking", "redacted"]))
        if kind == "tool_use":
            name = draw(_tool_name)
            blocks.append(tool_use(name, draw(_tool_input), block_id=f"toolu_{index}"))
        elif kind == "text":
            blocks.append(draw(_text_block))
        elif kind == "thinking":
            blocks.append(draw(_thinking_block))
        else:
            blocks.append(draw(_redacted_block))
    return blocks


# --- Prüfhilfen ------------------------------------------------------------------------------


def _points(action: Action) -> list[Point]:
    if isinstance(action, Click | Scroll):
        return [action.point]
    if isinstance(action, Drag):
        return [action.start, action.end]
    return []


def _assert_request_shape(request: Mapping[str, object]) -> None:
    """Garantie 8: Toolset, eigene Tools, thinking, effort, Bilder."""
    tools = [as_dict(t) for t in as_list(request["tools"])]
    toolsets = [t for t in tools if t.get("type") == TOOLSET_TYPE]
    assert len(toolsets) == 1
    configs = as_dict(toolsets[0]["configs"])
    for member in DISABLED_MEMBERS:
        assert as_dict(configs[member]).get("enabled") is False
    assert {t.get("name") for t in tools} >= {"finish", "ask_human"}
    assert request["thinking"] == {"type": "adaptive", "display": "summarized"}
    assert request["output_config"] == {"effort": "medium"}
    assert all(img == FAKE_PNG for img in all_images(request))


def _assert_every_tool_use_answered(request: Mapping[str, object]) -> None:
    """Garantie 3: jedes tool_use bekommt in der folgenden Nachricht genau ein tool_result."""
    messages = messages_of(request)
    answered: list[object] = []
    asked: list[object] = []
    for index, msg in enumerate(messages):
        if msg["role"] != "assistant":
            continue
        uses = [b for b in blocks_of(msg) if b.get("type") == "tool_use"]
        if not uses:
            continue
        assert index + 1 < len(messages), "auf tool_use folgt keine Nachricht"
        following = messages[index + 1]
        assert following["role"] == "user"
        results = tool_results(following)
        assert [r["tool_use_id"] for r in results] == [u["id"] for u in uses]
        for use, result in zip(uses, results, strict=True):
            if use.get("toolset_name") == "computer":
                assert result["toolset_name"] == "computer"
            else:
                assert "toolset_name" not in result
        asked.extend(u["id"] for u in uses)
    for msg in messages:
        if msg["role"] == "user":
            answered.extend(r["tool_use_id"] for r in tool_results(msg))
    assert sorted(map(str, answered)) == sorted(map(str, asked)), "tool_result ohne tool_use"


def _assert_prefix(earlier: dict[str, object], later: dict[str, object]) -> None:
    """Garantie 4: Request n ist Präfix von Request n+1 (außer cache_control oben)."""
    skip = ("cache_control", "messages")
    assert {k: v for k, v in earlier.items() if k not in skip} == {
        k: v for k, v in later.items() if k not in skip
    }
    old, new = messages_of(earlier), messages_of(later)
    assert len(new) > len(old)
    assert new[: len(old)] == old


# --- Garantien 1, 2, 7: beliebige Antworten --------------------------------------------------


@settings(max_examples=300, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(
    dims=_screen_dims,
    content=_content(),
    stop_reason=_stop_reason,
)
def test_any_answer_yields_valid_action_or_expected_error(
    dims: tuple[int, int], content: list[dict[str, object]], stop_reason: str | None
) -> None:
    screen = ScreenSize(width=dims[0], height=dims[1])
    # Verlangt Claude einen screenshot, fragt der Adapter genau einmal erneut (Spezifikation,
    # Abschnitt 5, Punkt 5); dafür eine Füll-Antwort bereithalten.
    padding = message([tool_use("wait", {"duration": 1}, block_id="toolu_pad")])
    decider, client, _ = make_decider([message(content, stop_reason=stop_reason), padding])
    try:
        decision = decider.decide(context(task=make_task(screen), obs=observation(screen)))
    except (DecisionError, ClaudeFatalError):
        decision = None
    assert len(client.requests) <= 2, "höchstens ein interner screenshot pro decide"
    if decision is None:
        return
    for point in _points(decision.action):
        assert 0 <= point.x < screen.width
        assert 0 <= point.y < screen.height
    has_tool_use = any(b["type"] == "tool_use" for b in content)
    if not has_tool_use:  # Garantie 7: reiner Text wird nie zu Finish
        assert not isinstance(decision.action, Finish)


@settings(max_examples=300, deadline=None)
@given(
    dims=_screen_dims,
    name=st.sampled_from(["left_click", "right_click", "double_click", "scroll"]),
    fx=st.fractions(min_value=0, max_value=1),
    fy=st.fractions(min_value=0, max_value=1),
)
def test_coordinates_inside_image_map_onto_screen(
    dims: tuple[int, int], name: str, fx: Fraction, fy: Fraction
) -> None:
    screen = ScreenSize(width=dims[0], height=dims[1])
    image = ScreenGeometry.for_screen(screen).image
    x = min(int(fx * image.width), image.width - 1)
    y = min(int(fy * image.height), image.height - 1)
    tool_input: dict[str, object] = {"coordinate": [x, y]}
    if name == "scroll":
        tool_input |= {"scroll_direction": "down", "scroll_amount": 1}
    decider, _, _ = make_decider([message([tool_use(name, tool_input)])])
    action = decider.decide(context(task=make_task(screen), obs=observation(screen))).action
    points = _points(action)
    assert points
    for point in points:
        assert 0 <= point.x < screen.width
        assert 0 <= point.y < screen.height


@settings(max_examples=200, deadline=None)
@given(texts=st.lists(st.text(max_size=40), min_size=1, max_size=4))
def test_text_only_answer_is_never_finish(texts: list[str]) -> None:
    decider, _, _ = make_decider(
        [message([{"type": "text", "text": t} for t in texts], stop_reason="end_turn")]
    )
    if all(not t.strip() for t in texts):  # Spezifikation 12.2: nur Leerraum gilt als leer
        with pytest.raises(DecisionError):
            decider.decide(context())
        return
    assert isinstance(decider.decide(context()).action, RequestInput)


# --- Garantien 3, 4, 5, 8: Verlauf über mehrere Schritte -------------------------------------

_continue_outcome = st.sampled_from(
    [
        StepOutcome.EXECUTED,
        StepOutcome.DENIED,
        StepOutcome.REJECTED,
        StepOutcome.EXECUTION_ERROR,
    ]
)


@settings(max_examples=150, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(
    answers=st.lists(st.tuples(_content(), _stop_reason), min_size=2, max_size=4),
    outcomes=st.lists(_continue_outcome, min_size=4, max_size=4),
    details=st.lists(st.text(max_size=20), min_size=4, max_size=4),
)
def test_history_invariants_over_several_steps(
    answers: list[tuple[list[dict[str, object]], str | None]],
    outcomes: list[StepOutcome],
    details: list[str],
) -> None:
    # Fatale stop_reasons beenden den Lauf; für den Verlauf nur fortsetzbare Antworten.
    replies: list[Message] = [
        message(content, stop_reason=reason, message_id=f"msg_{i}")
        for i, (content, reason) in enumerate(answers)
        if reason != "model_context_window_exceeded"
    ]
    if len(replies) < 2:
        return
    # Reserve, falls Claude einmal einen screenshot verlangt.
    padding = [message([tool_use("wait", {"duration": 1}, block_id="toolu_pad")])] * 4
    decider, client, scaler = make_decider([*replies, *padding])
    image = ScreenGeometry.for_screen(make_task().screen).image

    history: list[StepRecord] = []
    for index in range(len(replies)):
        before = len(client.requests)
        try:
            action: Action | None = decider.decide(context(history)).action
        except DecisionError:
            action = None
        if isinstance(action, RequestInput) or (
            isinstance(action, Finish) and action.claimed == "failure"
        ):
            break  # andere Ausgänge beenden den Lauf, kein weiteres decide
        assert len(client.requests) > before
        if action is None:
            outcome = StepOutcome.DECISION_ERROR
        elif isinstance(action, Finish):
            outcome = StepOutcome.GOAL_NOT_MET
        else:
            outcome = outcomes[index]
        history.append(step(index + 1, action, outcome, details[index]))

    requests = client.requests
    for request in requests:
        _assert_request_shape(request)
        _assert_every_tool_use_answered(request)
    for earlier, later in itertools.pairwise(requests):
        _assert_prefix(earlier, later)
    _assert_answers_unchanged(requests, [*replies, *padding])
    assert {size for _, size in scaler.calls} == {image}, "Bilder in geometry.image"


def _assert_answers_unchanged(requests: list[dict[str, object]], answers: list[Message]) -> None:
    """Garantie 5: Antwort i steht in Request i+1 unverändert als Assistant-Nachricht.

    Ausnahme (Spezifikation 12.2): Antworten ohne Blöcke oder nur mit leerem Text kommen nicht in
    den Verlauf; dann folgt direkt eine Nutzer-Nachricht.
    """
    for index, (earlier, later) in enumerate(itertools.pairwise(requests)):
        following = messages_of(later)[len(messages_of(earlier))]
        content = answers[index].content
        if all(b.type == "text" and not b.text.strip() for b in content):
            assert following["role"] == "user"
            continue
        assert following["role"] == "assistant"
        assert blocks_of(following) == plain(content)
