"""Plan erstellen: Schleife Entwurf → Probelauf → Korrektur (SPEC-PLAN-ERSTELLEN, Abschnitt 6).

Integration von `draft_request`, `parse_draft`, `correction_request` und `cost_of` mit Fake-Claude
und Fake-Probelauf. Festgelegt im Auftrag zu Baustein 18:
- erster Aufruf `draft_request`, jeder weitere `correction_request`;
- Kosten je Antwort über `cost_of`; vor jedem Aufruf: Kosten >= Deckel → „Kostendeckel erreicht“;
- ein ungültiger Entwurf (DraftError) zählt als Runde und geht ohne Probelauf mit der Meldung
  zurück an Claude;
- Erfolg, sobald alle Prüfabfragen stimmen; `rounds` = Zahl der Korrekturen;
- höchstens `max_rounds + 1` Aufrufe, danach „Keine erfolgreiche Version nach N Korrekturen“;
- `anthropic.APIError` → „Claude nicht erreichbar“; kein Request enthält echte Werte.
"""

from __future__ import annotations

from collections.abc import Callable
from decimal import Decimal

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from plancreate_fakes import (
    PROGRAM,
    REAL_RAW,
    REAL_VALUES,
    SONNET,
    FakeClaude,
    FakeProber,
    anonymized,
    claude_connection_error,
    claude_server_error,
    draft_reply,
    dumped,
    feedback,
    invalid_draft_reply,
    leaked,
    make_draft,
    plain,
    sonnet_cost,
    usage,
    user_text,
)

from click_agent.plancreate import (
    MAX_ROUNDS,
    Anonymized,
    FoundValue,
    correction_request,
    create_plan,
    draft_request,
)

COST_CAP = "Kostendeckel erreicht"
UNREACHABLE = "Claude nicht erreichbar"
NO_CHECKS = "Keine Prüfabfragen"


def exhausted(rounds: int) -> str:
    return f"Keine erfolgreiche Version nach {rounds} Korrekturen"


# --- Erfolg ---------------------------------------------------------------------------------------


def test_first_draft_that_passes_the_probe_is_accepted() -> None:
    claude, prober = FakeClaude(draft_reply()), FakeProber(feedback(True))
    result = create_plan(anonymized(), PROGRAM, claude, prober, SONNET)
    assert result.status == "ok"
    assert result.rounds == 0
    assert result.cost_usd == sonnet_cost()
    assert result.draft == make_draft()
    assert prober.drafts == [make_draft()]
    assert claude.requests == [plain(draft_request(anonymized(), PROGRAM, SONNET))]


def test_failed_probe_leads_to_correction_with_feedback() -> None:
    failed = feedback(False, screenshot=b"\x89PNG\r\n\x1a\nbild")
    claude = FakeClaude(draft_reply(), draft_reply())
    prober = FakeProber(failed, feedback(True))
    result = create_plan(anonymized(), PROGRAM, claude, prober, SONNET)
    assert result.status == "ok"
    assert result.rounds == 1
    assert result.cost_usd == 2 * sonnet_cost()
    assert len(claude.requests) == 2
    expected = correction_request(anonymized(), PROGRAM, make_draft(), failed, None, SONNET)
    assert claude.requests[1] == plain(expected)


def test_invalid_draft_counts_as_round_and_skips_the_probe() -> None:
    claude = FakeClaude(invalid_draft_reply(), draft_reply())
    prober = FakeProber(feedback(True))
    result = create_plan(anonymized(), PROGRAM, claude, prober, SONNET)
    assert result.status == "ok"
    assert result.rounds == 1
    assert result.cost_usd == 2 * sonnet_cost()
    assert len(prober.drafts) == 1
    assert NO_CHECKS in user_text(claude.requests[1])


def test_correction_after_invalid_draft_is_a_correction_request() -> None:
    """Annahme: nach DraftError zählt Meldung + erzwungenes Tool; der alte Entwurf ist offen."""
    claude = FakeClaude(invalid_draft_reply(), draft_reply())
    create_plan(anonymized(), PROGRAM, claude, FakeProber(feedback(True)), SONNET)
    second = claude.requests[1]
    first = claude.requests[0]
    assert second["tools"] == first["tools"]
    assert second["tool_choice"] == first["tool_choice"]
    assert second != first


def test_success_on_last_allowed_round() -> None:
    claude = FakeClaude(*(draft_reply() for _ in range(MAX_ROUNDS + 1)))
    prober = FakeProber(*(feedback(False) for _ in range(MAX_ROUNDS)), feedback(True))
    result = create_plan(anonymized(), PROGRAM, claude, prober, SONNET)
    assert result.status == "ok"
    assert result.rounds == MAX_ROUNDS
    assert len(claude.requests) == MAX_ROUNDS + 1


# --- Grenzen --------------------------------------------------------------------------------------


def test_gives_up_after_max_rounds_corrections() -> None:
    claude = FakeClaude(*(draft_reply() for _ in range(MAX_ROUNDS + 1)))
    prober = FakeProber(*(feedback(False) for _ in range(MAX_ROUNDS + 1)))
    result = create_plan(anonymized(), PROGRAM, claude, prober, SONNET)
    assert result.status == "gescheitert"
    assert result.reason == exhausted(MAX_ROUNDS)
    assert result.rounds == MAX_ROUNDS
    assert result.cost_usd == (MAX_ROUNDS + 1) * sonnet_cost()
    assert len(claude.requests) == MAX_ROUNDS + 1


def test_only_invalid_drafts_also_give_up() -> None:
    claude = FakeClaude(*(invalid_draft_reply() for _ in range(MAX_ROUNDS + 1)))
    prober = FakeProber()
    result = create_plan(anonymized(), PROGRAM, claude, prober, SONNET)
    assert result.status == "gescheitert"
    assert result.reason == exhausted(MAX_ROUNDS)
    assert prober.drafts == []


@pytest.mark.parametrize("max_rounds", [0, 1, 2])
def test_max_rounds_limits_the_number_of_calls(max_rounds: int) -> None:
    claude = FakeClaude(*(draft_reply() for _ in range(max_rounds + 1)))
    prober = FakeProber(*(feedback(False) for _ in range(max_rounds + 1)))
    result = create_plan(anonymized(), PROGRAM, claude, prober, SONNET, max_rounds=max_rounds)
    assert len(claude.requests) == max_rounds + 1
    assert result.reason == exhausted(max_rounds)


def test_zero_cost_cap_makes_no_call() -> None:
    claude, prober = FakeClaude(), FakeProber()
    result = create_plan(anonymized(), PROGRAM, claude, prober, SONNET, max_cost=Decimal(0))
    assert result.status == "gescheitert"
    assert result.reason == COST_CAP
    assert result.cost_usd == Decimal(0)
    assert claude.requests == []


def test_cost_reaching_cap_exactly_stops_before_next_call() -> None:
    claude = FakeClaude(draft_reply(), draft_reply())
    prober = FakeProber(feedback(False), feedback(True))
    result = create_plan(anonymized(), PROGRAM, claude, prober, SONNET, max_cost=sonnet_cost())
    assert result.status == "gescheitert"
    assert result.reason == COST_CAP
    assert result.cost_usd == sonnet_cost()
    assert len(claude.requests) == 1


def test_cost_just_below_cap_allows_next_call() -> None:
    claude = FakeClaude(draft_reply(), draft_reply())
    prober = FakeProber(feedback(False), feedback(True))
    cap = sonnet_cost() + Decimal("0.000001")
    result = create_plan(anonymized(), PROGRAM, claude, prober, SONNET, max_cost=cap)
    assert result.status == "ok"
    assert len(claude.requests) == 2


def test_expensive_answer_hits_default_cap() -> None:
    expensive = usage(1000, 100_000)  # 1,002 $ > 1,00 $
    claude = FakeClaude(draft_reply(usage_data=expensive), draft_reply())
    prober = FakeProber(feedback(False), feedback(True))
    result = create_plan(anonymized(), PROGRAM, claude, prober, SONNET)
    assert result.status == "gescheitert"
    assert result.reason == COST_CAP
    assert result.cost_usd == sonnet_cost(1000, 100_000)
    assert len(claude.requests) == 1


def test_successful_expensive_answer_is_still_accepted() -> None:
    """Der Deckel gilt vor jedem Aufruf; eine erfolgreiche teure Antwort wird nicht verworfen."""
    claude = FakeClaude(draft_reply(usage_data=usage(1000, 100_000)))
    result = create_plan(anonymized(), PROGRAM, claude, FakeProber(feedback(True)), SONNET)
    assert result.status == "ok"
    assert result.cost_usd == sonnet_cost(1000, 100_000)


def test_cost_is_decimal() -> None:
    claude = FakeClaude(draft_reply())
    result = create_plan(anonymized(), PROGRAM, claude, FakeProber(feedback(True)), SONNET)
    assert isinstance(result.cost_usd, Decimal)


# --- Fehler von Claude ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "error", [claude_connection_error, claude_server_error], ids=["verbindung", "server"]
)
def test_api_error_on_first_call_fails(error: Callable[[], Exception]) -> None:
    claude, prober = FakeClaude(error()), FakeProber()
    result = create_plan(anonymized(), PROGRAM, claude, prober, SONNET)
    assert result.status == "gescheitert"
    assert result.reason == UNREACHABLE
    assert result.cost_usd == Decimal(0)
    assert prober.drafts == []


def test_api_error_on_correction_keeps_cost_so_far() -> None:
    claude = FakeClaude(draft_reply(), claude_server_error())
    prober = FakeProber(feedback(False))
    result = create_plan(anonymized(), PROGRAM, claude, prober, SONNET)
    assert result.status == "gescheitert"
    assert result.reason == UNREACHABLE
    assert result.cost_usd == sonnet_cost()
    assert len(claude.requests) == 2


# --- Keine echten Werte ---------------------------------------------------------------------------


def test_no_request_contains_real_values() -> None:
    claude = FakeClaude(invalid_draft_reply(), *(draft_reply() for _ in range(MAX_ROUNDS)))
    prober = FakeProber(*(feedback(False, screenshot=b"png") for _ in range(MAX_ROUNDS)))
    create_plan(anonymized(), PROGRAM, claude, prober, SONNET)
    assert len(claude.requests) == MAX_ROUNDS + 1
    for request in claude.requests:
        assert leaked(dumped(request), [*REAL_RAW, *REAL_VALUES]) == []


MARKER = st.from_regex(r"ZQ[JKVWXY]{2,6}QZ", fullmatch=True)


@st.composite
def secret_tasks(draw: st.DrawFn) -> Anonymized:
    text_raw = draw(MARKER)
    euros = draw(st.integers(1000, 99999))
    year = draw(st.integers(2030, 2099))
    values = (
        FoundValue(name="zweck", typ="text", raw=text_raw, value=text_raw),
        FoundValue(name="datum", typ="datum", raw=f"1.2.{year}", value=f"01.02.{year}"),
        FoundValue(name="betrag", typ="betrag", raw=f"{euros} €", value=f"{euros},00"),
    )
    return anonymized(values=values)


@settings(max_examples=25)
@given(secret_tasks(), st.lists(st.booleans(), min_size=MAX_ROUNDS + 1, max_size=MAX_ROUNDS + 1))
def test_no_request_contains_real_values_property(anon: Anonymized, valid: list[bool]) -> None:
    replies = [draft_reply() if ok else invalid_draft_reply() for ok in valid]
    claude = FakeClaude(*replies)
    prober = FakeProber(*(feedback(False, screenshot=b"png") for ok in valid if ok))
    create_plan(anon, PROGRAM, claude, prober, SONNET)
    secrets = [item for value in anon.values for item in (value.raw, value.value)]
    for request in claude.requests:
        assert leaked(dumped(request), secrets) == []
