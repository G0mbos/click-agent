"""Kosten (docs/SPEC-CLAUDE-ADAPTER.md, Abschnitt 7, Garantie 6).

Die innere Struktur von `PRICES` ist offen; getestet wird über `cost_of` und `decide`.
Das Orakel rechnet mit `Fraction` aus der Preistabelle der Spezifikation.
"""

from __future__ import annotations

from decimal import Decimal
from fractions import Fraction

import pytest
from anthropic.types import Usage as SdkUsage
from claude_fakes import context, make_decider, message, sdk_usage, tool_use
from hypothesis import given, settings
from hypothesis import strategies as st

from click_agent.core.protocols import Usage
from click_agent.deciders.claude import PRICES, ClaudeModel, cost_of

# $ pro Million Tokens: Input, Cache 5 min, Cache 1 h, Cache-Lesen, Output (Spezifikation 7).
_SPEC_PRICES: dict[str, tuple[str, str, str, str, str]] = {
    "sonnet": ("2", "2.50", "4", "0.10", "10"),
    "haiku_low": ("0.10", "0.125", "0.20", "0.01", "0.50"),
    "haiku_high": ("0.50", "0.625", "1", "0.05", "2.50"),
}
_HAIKU_LIMIT = 100_000


def _usage(**fields: object) -> SdkUsage:
    return SdkUsage.model_validate(fields)


def _oracle(
    model: ClaudeModel,
    *,
    input_tokens: int,
    c5m: int,
    c1h: int,
    read: int,
    output: int,
) -> Fraction:
    total_input = input_tokens + c5m + c1h + read
    if model == "claude-sonnet-5-5":
        tier = "sonnet"
    else:
        tier = "haiku_low" if total_input <= _HAIKU_LIMIT else "haiku_high"
    p_in, p_5m, p_1h, p_read, p_out = (Fraction(Decimal(p)) for p in _SPEC_PRICES[tier])
    cost = input_tokens * p_in + c5m * p_5m + c1h * p_1h + read * p_read + output * p_out
    return cost / 1_000_000


def test_prices_cover_both_models() -> None:
    assert set(PRICES) == {"claude-sonnet-5-5", "claude-haiku-5-5"}


def test_sonnet_plain_input_and_output() -> None:
    result = cost_of("claude-sonnet-5-5", _usage(input_tokens=1000, output_tokens=500))
    assert result == Usage(input_tokens=1000, output_tokens=500, cost_usd=Decimal("0.007"))


def test_cost_is_decimal_not_float() -> None:
    result = cost_of("claude-sonnet-5-5", _usage(input_tokens=3, output_tokens=7))
    assert type(result.cost_usd) is Decimal
    assert result.cost_usd == Decimal("0.000076")


def test_sonnet_with_split_cache_creation_and_cache_read() -> None:
    usage = _usage(
        input_tokens=100,
        output_tokens=300,
        cache_creation_input_tokens=2000,
        cache_read_input_tokens=10000,
        cache_creation={"ephemeral_5m_input_tokens": 1500, "ephemeral_1h_input_tokens": 500},
    )
    result = cost_of("claude-sonnet-5-5", usage)
    # 100·2 + 1500·2,5 + 500·4 + 10000·0,1 + 300·10 = 9950
    assert result == Usage(input_tokens=12100, output_tokens=300, cost_usd=Decimal("0.00995"))


def test_cache_creation_without_split_counts_as_five_minutes() -> None:
    usage = _usage(
        input_tokens=100,
        output_tokens=0,
        cache_creation_input_tokens=2000,
        cache_read_input_tokens=0,
    )
    result = cost_of("claude-sonnet-5-5", usage)
    # 100·2 + 2000·2,5 = 5200
    assert result == Usage(input_tokens=2100, output_tokens=0, cost_usd=Decimal("0.0052"))


def test_missing_fields_count_as_zero() -> None:
    usage = _usage(
        input_tokens=10,
        output_tokens=1,
        cache_creation_input_tokens=None,
        cache_read_input_tokens=None,
        cache_creation=None,
    )
    result = cost_of("claude-sonnet-5-5", usage)
    assert result == Usage(input_tokens=10, output_tokens=1, cost_usd=Decimal("0.00003"))


def test_haiku_at_exactly_100000_input_tokens_uses_low_tier() -> None:
    result = cost_of("claude-haiku-5-5", _usage(input_tokens=100_000, output_tokens=1000))
    # 100000·0,10 + 1000·0,50 = 10500
    assert result.cost_usd == Decimal("0.0105")
    assert result.input_tokens == 100_000


def test_haiku_at_100001_input_tokens_uses_high_tier() -> None:
    result = cost_of("claude-haiku-5-5", _usage(input_tokens=100_001, output_tokens=1000))
    # 100001·0,50 + 1000·2,50 = 52500,5
    assert result.cost_usd == Decimal("0.0525005")


def test_haiku_tier_counts_cache_tokens_as_input() -> None:
    usage = _usage(
        input_tokens=50_000,
        output_tokens=0,
        cache_read_input_tokens=50_001,
    )
    result = cost_of("claude-haiku-5-5", usage)
    # gesamt 100001 > 100000: 50000·0,50 + 50001·0,05 = 27500,05
    assert result.cost_usd == Decimal("0.02750005")
    assert result.input_tokens == 100_001


@pytest.mark.parametrize("model", ["claude-sonnet-5-5", "claude-haiku-5-5"])
def test_zero_usage_costs_nothing(model: ClaudeModel) -> None:
    assert cost_of(model, _usage(input_tokens=0, output_tokens=0)) == Usage()


_tokens = st.integers(min_value=0, max_value=2_000_000)


@settings(max_examples=300, deadline=None)
@given(
    model=st.sampled_from(["claude-sonnet-5-5", "claude-haiku-5-5"]),
    input_tokens=_tokens,
    c5m=_tokens,
    c1h=_tokens,
    read=_tokens,
    output=_tokens,
    split=st.booleans(),
)
def test_cost_matches_specification_exactly(
    model: ClaudeModel,
    input_tokens: int,
    c5m: int,
    c1h: int,
    read: int,
    output: int,
    split: bool,
) -> None:
    fields: dict[str, object] = {
        "input_tokens": input_tokens,
        "output_tokens": output,
        "cache_creation_input_tokens": c5m + c1h,
        "cache_read_input_tokens": read,
    }
    if split:
        fields["cache_creation"] = {
            "ephemeral_5m_input_tokens": c5m,
            "ephemeral_1h_input_tokens": c1h,
        }
    else:  # ohne Aufteilung gilt alles als 5 Minuten
        c5m, c1h = c5m + c1h, 0
    result = cost_of(model, _usage(**fields))
    assert type(result.cost_usd) is Decimal
    assert Fraction(result.cost_usd) == _oracle(
        model, input_tokens=input_tokens, c5m=c5m, c1h=c1h, read=read, output=output
    )
    assert result.input_tokens == input_tokens + c5m + c1h + read
    assert result.output_tokens == output


# --- Kosten über decide ----------------------------------------------------------------------


def test_decision_carries_cost_of_answer() -> None:
    decider, _, _ = make_decider(
        [
            message(
                [tool_use("left_click", {"coordinate": [10, 20]})],
                usage=sdk_usage(
                    100,
                    300,
                    cache_creation_input_tokens=2000,
                    cache_read_input_tokens=10000,
                    cache_creation={
                        "ephemeral_5m_input_tokens": 1500,
                        "ephemeral_1h_input_tokens": 500,
                    },
                ),
            )
        ]
    )
    decision = decider.decide(context())
    assert decision.usage == Usage(
        input_tokens=12100, output_tokens=300, cost_usd=Decimal("0.00995")
    )


def test_decision_uses_price_of_configured_model() -> None:
    decider, _, _ = make_decider(
        [
            message(
                [tool_use("left_click", {"coordinate": [10, 20]})],
                usage=sdk_usage(100_001, 1000),
                model="claude-haiku-5-5",
            )
        ],
        model="claude-haiku-5-5",
    )
    assert decider.decide(context()).usage.cost_usd == Decimal("0.0525005")


def test_screenshot_usage_sums_both_requests_exactly() -> None:
    decider, _, _ = make_decider(
        [
            message(
                [tool_use("screenshot", {}, block_id="toolu_s")],
                usage=sdk_usage(60_000, 100),
                model="claude-haiku-5-5",
            ),
            message(
                [tool_use("left_click", {"coordinate": [10, 20]})],
                usage=sdk_usage(60_000, 100),
                model="claude-haiku-5-5",
            ),
        ],
        model="claude-haiku-5-5",
    )
    usage = decider.decide(context()).usage
    # Haiku-Stufe gilt pro Request: zweimal 60000 (je ≤ 100k), nicht einmal 120000.
    # je Request 60000·0,10 + 100·0,50 = 6050 → zusammen 12100
    assert usage == Usage(input_tokens=120_000, output_tokens=200, cost_usd=Decimal("0.0121"))
