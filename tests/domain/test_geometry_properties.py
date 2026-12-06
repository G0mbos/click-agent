"""Property-Tests für `click_agent.domain.geometry` (docs/SPEC-GEOMETRIE.md, Abschnitte 4 und 5).

Bildschirmgrößen 1-8000 je Seite, Höchstmaße 1-3000 je Seite (Abschnitt 7). Domänenobjekte
entstehen nur in Strategien bzw. Testfunktionen, nie auf Modulebene (docs/TEST-STRATEGIE.md).
"""

from __future__ import annotations

from fractions import Fraction
from math import floor

import pytest
from hypothesis import given
from hypothesis import strategies as st

from click_agent.domain.actions import Point
from click_agent.domain.geometry import (
    ImagePoint,
    ImageSize,
    OutOfImageError,
    ScreenGeometry,
    fit_image,
)
from click_agent.domain.task import ScreenSize

screen_sides = st.integers(min_value=1, max_value=8000)
max_sides = st.integers(min_value=1, max_value=3000)


@st.composite
def screens(draw: st.DrawFn) -> ScreenSize:
    return ScreenSize(width=draw(screen_sides), height=draw(screen_sides))


@st.composite
def max_sizes(draw: st.DrawFn) -> ImageSize:
    return ImageSize(width=draw(max_sides), height=draw(max_sides))


@st.composite
def geometries(draw: st.DrawFn) -> ScreenGeometry:
    """Beliebige gültige Geometrie: Bild höchstens so groß wie der Bildschirm."""
    width = draw(screen_sides)
    height = draw(screen_sides)
    image_width = draw(st.integers(min_value=1, max_value=width))
    image_height = draw(st.integers(min_value=1, max_value=height))
    return ScreenGeometry(
        screen=ScreenSize(width=width, height=height),
        image=ImageSize(width=image_width, height=image_height),
    )


def image_points(geometry: ScreenGeometry) -> st.SearchStrategy[ImagePoint]:
    return st.builds(
        ImagePoint,
        x=st.integers(min_value=0, max_value=geometry.image.width - 1),
        y=st.integers(min_value=0, max_value=geometry.image.height - 1),
    )


def screen_points(geometry: ScreenGeometry) -> st.SearchStrategy[Point]:
    return st.builds(
        Point,
        x=st.integers(min_value=0, max_value=geometry.screen.width - 1),
        y=st.integers(min_value=0, max_value=geometry.screen.height - 1),
    )


# --- Abschnitt 4: fit_image --------------------------------------------------------------------


@given(screen=screens(), max_size=max_sizes())
def test_fit_image_fits_into_max_size_and_screen(screen: ScreenSize, max_size: ImageSize) -> None:
    image = fit_image(screen, max_size)
    assert 1 <= image.width <= min(max_size.width, screen.width)
    assert 1 <= image.height <= min(max_size.height, screen.height)


@given(screen=screens(), max_size=max_sizes())
def test_fit_image_keeps_screen_size_when_it_fits(screen: ScreenSize, max_size: ImageSize) -> None:
    image = fit_image(screen, max_size)
    fits = screen.width <= max_size.width and screen.height <= max_size.height
    assert (image == ImageSize(width=screen.width, height=screen.height)) == fits


@given(data=st.data(), max_size=max_sizes())
def test_fit_image_returns_screen_size_for_every_screen_inside_max_size(
    data: st.DataObject, max_size: ImageSize
) -> None:
    screen = ScreenSize(
        width=data.draw(st.integers(min_value=1, max_value=max_size.width)),
        height=data.draw(st.integers(min_value=1, max_value=max_size.height)),
    )
    assert fit_image(screen, max_size) == ImageSize(width=screen.width, height=screen.height)


@given(screen=screens(), max_size=max_sizes())
def test_fit_image_follows_exact_formula_when_downscaling(
    screen: ScreenSize, max_size: ImageSize
) -> None:
    if screen.width <= max_size.width and screen.height <= max_size.height:
        return
    factor = min(Fraction(max_size.width, screen.width), Fraction(max_size.height, screen.height))
    expected = ImageSize(
        width=max(1, floor(screen.width * factor)),
        height=max(1, floor(screen.height * factor)),
    )
    assert fit_image(screen, max_size) == expected


@given(screen=screens(), max_size=max_sizes())
def test_fit_image_hits_max_size_on_at_least_one_side_when_downscaling(
    screen: ScreenSize, max_size: ImageSize
) -> None:
    if screen.width <= max_size.width and screen.height <= max_size.height:
        return
    image = fit_image(screen, max_size)
    assert image.width == max_size.width or image.height == max_size.height


@given(screen=screens(), max_size=max_sizes())
def test_fit_image_keeps_aspect_ratio_up_to_rounding(
    screen: ScreenSize, max_size: ImageSize
) -> None:
    # Ohne Abrundung gälte w/W == h/H. Abrundung (und max(1, …)) verschiebt jede Seite
    # um weniger als ein Pixel: |w·H - h·W| < W + H.
    image = fit_image(screen, max_size)
    deviation = abs(image.width * screen.height - image.height * screen.width)
    assert deviation < screen.width + screen.height


@given(screen=screens(), max_size=max_sizes())
def test_for_screen_uses_fit_image(screen: ScreenSize, max_size: ImageSize) -> None:
    geometry = ScreenGeometry.for_screen(screen, max_size)
    assert geometry.screen == screen
    assert geometry.image == fit_image(screen, max_size)


@given(screen=screens())
def test_for_screen_default_matches_fit_image_default(screen: ScreenSize) -> None:
    assert ScreenGeometry.for_screen(screen).image == fit_image(screen)


# --- Abschnitt 5: Garantien --------------------------------------------------------------------


@given(data=st.data(), geometry=geometries())
def test_guarantee_1_to_display_lands_on_screen(
    data: st.DataObject, geometry: ScreenGeometry
) -> None:
    point = geometry.to_display(data.draw(image_points(geometry)))
    assert 0 <= point.x < geometry.screen.width
    assert 0 <= point.y < geometry.screen.height


@given(data=st.data(), geometry=geometries())
def test_guarantee_2_image_to_screen_and_back_is_exact(
    data: st.DataObject, geometry: ScreenGeometry
) -> None:
    q = data.draw(image_points(geometry))
    assert geometry.to_image(geometry.to_display(q)) == q


@given(data=st.data(), geometry=geometries())
def test_guarantee_3_screen_to_image_and_back_deviates_at_most_half_image_pixel(
    data: st.DataObject, geometry: ScreenGeometry
) -> None:
    p = data.draw(screen_points(geometry))
    back = geometry.to_display(geometry.to_image(p))
    big_w, small_w = geometry.screen.width, geometry.image.width
    big_h, small_h = geometry.screen.height, geometry.image.height
    # 2 · |X' - X| <= W/w + 1, mit w multipliziert, damit exakt in ganzen Zahlen.
    assert 2 * abs(back.x - p.x) * small_w <= big_w + small_w
    assert 2 * abs(back.y - p.y) * small_h <= big_h + small_h


@given(data=st.data(), screen=screens())
def test_guarantee_4_equal_size_is_identity(data: st.DataObject, screen: ScreenSize) -> None:
    geometry = ScreenGeometry(
        screen=screen, image=ImageSize(width=screen.width, height=screen.height)
    )
    q = data.draw(image_points(geometry))
    assert geometry.to_display(q) == Point(x=q.x, y=q.y)
    assert geometry.to_image(Point(x=q.x, y=q.y)) == q


@given(data=st.data(), geometry=geometries())
def test_guarantee_5_to_display_is_monotonic(data: st.DataObject, geometry: ScreenGeometry) -> None:
    a = data.draw(image_points(geometry))
    b = data.draw(image_points(geometry))
    pa, pb = geometry.to_display(a), geometry.to_display(b)
    if a.x <= b.x:
        assert pa.x <= pb.x
    if a.y <= b.y:
        assert pa.y <= pb.y


@given(data=st.data(), geometry=geometries())
def test_guarantee_5_to_image_is_monotonic(data: st.DataObject, geometry: ScreenGeometry) -> None:
    a = data.draw(screen_points(geometry))
    b = data.draw(screen_points(geometry))
    qa, qb = geometry.to_image(a), geometry.to_image(b)
    if a.x <= b.x:
        assert qa.x <= qb.x
    if a.y <= b.y:
        assert qa.y <= qb.y


@given(data=st.data(), geometry=geometries())
def test_guarantee_6_every_screen_point_has_image_counterpart(
    data: st.DataObject, geometry: ScreenGeometry
) -> None:
    q = geometry.to_image(data.draw(screen_points(geometry)))
    assert geometry.in_image(q)


@given(data=st.data(), geometry=geometries())
def test_to_display_follows_center_formula(data: st.DataObject, geometry: ScreenGeometry) -> None:
    q = data.draw(image_points(geometry))
    big_w, small_w = geometry.screen.width, geometry.image.width
    big_h, small_h = geometry.screen.height, geometry.image.height
    expected = Point(
        x=((2 * q.x + 1) * big_w) // (2 * small_w),
        y=((2 * q.y + 1) * big_h) // (2 * small_h),
    )
    assert geometry.to_display(q) == expected


@given(data=st.data(), geometry=geometries())
def test_to_image_follows_center_formula(data: st.DataObject, geometry: ScreenGeometry) -> None:
    p = data.draw(screen_points(geometry))
    big_w, small_w = geometry.screen.width, geometry.image.width
    big_h, small_h = geometry.screen.height, geometry.image.height
    expected = ImagePoint(
        x=((2 * p.x + 1) * small_w) // (2 * big_w),
        y=((2 * p.y + 1) * small_h) // (2 * big_h),
    )
    assert geometry.to_image(p) == expected


# --- Abschnitt 6: außerhalb wird abgelehnt, nie geklemmt ---------------------------------------


@given(
    geometry=geometries(),
    offset_x=st.integers(min_value=-10_000, max_value=10_000),
    offset_y=st.integers(min_value=-10_000, max_value=10_000),
)
def test_in_image_matches_bounds(geometry: ScreenGeometry, offset_x: int, offset_y: int) -> None:
    q = ImagePoint(x=offset_x, y=offset_y)
    inside = 0 <= q.x < geometry.image.width and 0 <= q.y < geometry.image.height
    assert geometry.in_image(q) is inside


@given(
    geometry=geometries(),
    x=st.integers(min_value=-10_000, max_value=20_000),
    y=st.integers(min_value=-10_000, max_value=20_000),
)
def test_to_display_rejects_every_point_outside_image(
    geometry: ScreenGeometry, x: int, y: int
) -> None:
    q = ImagePoint(x=x, y=y)
    if geometry.in_image(q):
        return
    with pytest.raises(OutOfImageError, match="außerhalb") as info:
        geometry.to_display(q)
    # Spezifikation 1.1: Punkt und Bildgröße stehen in der Meldung.
    message = str(info.value)
    for number in (q.x, q.y, geometry.image.width, geometry.image.height):
        assert str(number) in message


@given(
    geometry=geometries(),
    x=st.integers(min_value=0, max_value=20_000),
    y=st.integers(min_value=0, max_value=20_000),
)
def test_to_image_rejects_every_point_outside_screen(
    geometry: ScreenGeometry, x: int, y: int
) -> None:
    if x < geometry.screen.width and y < geometry.screen.height:
        return
    p = Point(x=x, y=y)
    with pytest.raises(OutOfImageError, match="außerhalb") as info:
        geometry.to_image(p)
    # Spezifikation 1.1: Punkt und Bildschirmgröße stehen in der Meldung.
    message = str(info.value)
    for number in (p.x, p.y, geometry.screen.width, geometry.screen.height):
        assert str(number) in message
