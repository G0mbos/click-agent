"""Koordinaten 0-1000 → Bildschirm (docs/SPEC-GUI-OWL-ADAPTER.md, Abschnitt 6).

`X = min(W - 1, x * W // 1000)`, `Y` analog. Ablehnen statt klemmen (SPEC-GEOMETRIE).
"""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from click_agent.deciders.gui_owl import to_screen
from click_agent.domain.actions import Point
from click_agent.domain.task import ScreenSize

NORMALIZED = st.integers(min_value=0, max_value=1000)
SIDES = st.integers(min_value=1, max_value=8000)


def _screen(width: int = 1280, height: int = 800) -> ScreenSize:
    return ScreenSize(width=width, height=height)


@pytest.mark.parametrize(
    ("coordinate", "expected"),
    [
        ([0, 0], (0, 0)),
        ([1000, 1000], (1279, 799)),
        ([500, 500], (640, 400)),
        ([250, 750], (320, 600)),
        ([999, 1], (1278, 0)),
    ],
)
def test_known_values_on_1280x800(coordinate: object, expected: tuple[int, int]) -> None:
    assert to_screen(coordinate, _screen()) == Point(x=expected[0], y=expected[1])


def test_scale_is_relative_to_screen_not_image() -> None:
    assert to_screen([500, 500], _screen(2560, 1600)) == Point(x=1280, y=800)


def test_float_with_zero_fraction_is_accepted() -> None:
    assert to_screen([500.0, 250.0], _screen()) == Point(x=640, y=200)


@pytest.mark.parametrize(
    "coordinate",
    [
        pytest.param([500.5, 100], id="nachkomma-x"),
        pytest.param([100, 0.1], id="nachkomma-y"),
        pytest.param([-1, 0], id="negativ-x"),
        pytest.param([0, -1], id="negativ-y"),
        pytest.param([1001, 0], id="zu-gross-x"),
        pytest.param([0, 1001], id="zu-gross-y"),
        pytest.param([-0.5, 0], id="negativ-kommazahl"),
        pytest.param([1000.5, 0], id="zu-gross-kommazahl"),
        pytest.param([1, 2, 3], id="drei-werte"),
        pytest.param([1], id="ein-wert"),
        pytest.param([], id="leer"),
        pytest.param(None, id="none"),
        pytest.param("500,500", id="zeichenkette"),
        pytest.param({"x": 1, "y": 2}, id="objekt"),
        pytest.param(500, id="zahl"),
        pytest.param(["500", "500"], id="zahlen-als-text"),
        pytest.param([True, 0], id="bool-x"),
        pytest.param([0, False], id="bool-y"),
        pytest.param([None, 0], id="none-x"),
        pytest.param([float("nan"), 0], id="nan"),
        pytest.param([float("inf"), 0], id="inf"),
    ],
)
def test_invalid_coordinate_raises_value_error(coordinate: object) -> None:
    with pytest.raises(ValueError):  # noqa: PT011  (Spezifikation: nur ValueError)
        to_screen(coordinate, _screen())


@given(x=NORMALIZED, y=NORMALIZED, width=SIDES, height=SIDES)
def test_result_follows_formula_and_stays_on_screen(
    x: int, y: int, width: int, height: int
) -> None:
    point = to_screen([x, y], _screen(width, height))
    assert point.x == min(width - 1, x * width // 1000)
    assert point.y == min(height - 1, y * height // 1000)
    assert 0 <= point.x < width
    assert 0 <= point.y < height


@given(a=NORMALIZED, b=NORMALIZED, other=NORMALIZED, width=SIDES, height=SIDES)
def test_mapping_is_monotonic(a: int, b: int, other: int, width: int, height: int) -> None:
    low, high = sorted((a, b))
    screen = _screen(width, height)
    assert to_screen([low, other], screen).x <= to_screen([high, other], screen).x
    assert to_screen([other, low], screen).y <= to_screen([other, high], screen).y


@given(width=SIDES, height=SIDES)
def test_corners_map_to_first_and_last_pixel(width: int, height: int) -> None:
    screen = _screen(width, height)
    assert to_screen([0, 0], screen) == Point(x=0, y=0)
    assert to_screen([1000, 1000], screen) == Point(x=width - 1, y=height - 1)


@given(x=NORMALIZED, y=NORMALIZED)
def test_integral_float_equals_int(x: int, y: int) -> None:
    assert to_screen([float(x), float(y)], _screen()) == to_screen([x, y], _screen())
