"""Beispiel-, Rand-, Fehler- und Validierungstests für `click_agent.domain.geometry`.

Spezifikation: docs/SPEC-GEOMETRIE.md (Version 1). Property-Tests stehen in
`test_geometry_properties.py`. Domänenobjekte entstehen nur in Funktionen, nie auf
Modulebene (docs/TEST-STRATEGIE.md, mutmut).
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from click_agent.domain.actions import Point
from click_agent.domain.geometry import (
    MAX_IMAGE_SIZE,
    ImagePoint,
    ImageSize,
    OutOfImageError,
    ScreenGeometry,
    fit_image,
)
from click_agent.domain.task import ScreenSize


def geometry_1080p() -> ScreenGeometry:
    """Beispiel aus Abschnitt 5: 1920x1080 → 1280x720 (Faktor 1,5)."""
    return ScreenGeometry(
        screen=ScreenSize(width=1920, height=1080), image=ImageSize(width=1280, height=720)
    )


# --- Typen und Validierung (Abschnitt 3) -------------------------------------------------------


def test_max_image_size_is_1280_by_800() -> None:
    assert ImageSize(width=1280, height=800) == MAX_IMAGE_SIZE


def test_image_size_accepts_one_by_one() -> None:
    size = ImageSize(width=1, height=1)
    assert (size.width, size.height) == (1, 1)


@pytest.mark.parametrize(("width", "height"), [(0, 10), (10, 0), (-1, 10), (10, -1), (0, 0)])
def test_image_size_rejects_non_positive_dimensions(width: int, height: int) -> None:
    with pytest.raises(ValidationError):
        ImageSize(width=width, height=height)


@pytest.mark.parametrize(("x", "y"), [(0, 0), (-1, -5), (99999, -3)])
def test_image_point_accepts_any_integers_including_negative(x: int, y: int) -> None:
    point = ImagePoint(x=x, y=y)
    assert (point.x, point.y) == (x, y)


def test_image_size_is_frozen() -> None:
    size = ImageSize(width=10, height=10)
    with pytest.raises(ValidationError):
        size.width = 20  # type: ignore[misc]  # frozen: Zuweisung muss scheitern


def test_image_point_is_frozen() -> None:
    point = ImagePoint(x=1, y=2)
    with pytest.raises(ValidationError):
        point.x = 3  # type: ignore[misc]  # frozen: Zuweisung muss scheitern


def test_screen_geometry_is_frozen() -> None:
    geometry = geometry_1080p()
    with pytest.raises(ValidationError):
        geometry.image = ImageSize(width=10, height=10)  # type: ignore[misc]  # frozen


def test_image_size_forbids_extra_fields() -> None:
    with pytest.raises(ValidationError):
        ImageSize.model_validate({"width": 10, "height": 10, "depth": 3})


def test_image_point_forbids_extra_fields() -> None:
    with pytest.raises(ValidationError):
        ImagePoint.model_validate({"x": 1, "y": 2, "z": 3})


def test_screen_geometry_forbids_extra_fields() -> None:
    with pytest.raises(ValidationError):
        ScreenGeometry.model_validate(
            {
                "screen": {"width": 100, "height": 100},
                "image": {"width": 50, "height": 50},
                "scale": 2,
            }
        )


def test_screen_geometry_accepts_image_equal_to_screen() -> None:
    geometry = ScreenGeometry(
        screen=ScreenSize(width=800, height=600), image=ImageSize(width=800, height=600)
    )
    assert geometry.image == ImageSize(width=800, height=600)


@pytest.mark.parametrize(
    ("image_width", "image_height"),
    [(1921, 1080), (1920, 1081), (1921, 1081), (3840, 2160)],
)
def test_screen_geometry_rejects_image_larger_than_screen(
    image_width: int, image_height: int
) -> None:
    with pytest.raises(ValidationError):
        ScreenGeometry(
            screen=ScreenSize(width=1920, height=1080),
            image=ImageSize(width=image_width, height=image_height),
        )


# --- fit_image: Tabelle aus Abschnitt 4 --------------------------------------------------------


@pytest.mark.parametrize(
    ("screen_w", "screen_h", "image_w", "image_h"),
    [
        (1920, 1080, 1280, 720),
        (1920, 1200, 1280, 800),
        (2560, 1440, 1280, 720),
        (1366, 768, 1280, 719),
        (1024, 768, 1024, 768),
        (3840, 1080, 1280, 360),
    ],
)
def test_fit_image_matches_spec_table(
    screen_w: int, screen_h: int, image_w: int, image_h: int
) -> None:
    result = fit_image(ScreenSize(width=screen_w, height=screen_h))
    assert result == ImageSize(width=image_w, height=image_h)


@pytest.mark.parametrize(
    ("screen_w", "screen_h", "image_w", "image_h"),
    [
        # Bei diesen Größen liefert eine float-Rechnung eine Seite um 1 zu klein.
        (1952, 1220, 1280, 800),
        (1960, 1225, 1280, 800),
        (2088, 1305, 1280, 800),
        (2139, 1080, 1280, 646),
        (2144, 1206, 1280, 720),
    ],
)
def test_fit_image_computes_exactly_without_float_rounding(
    screen_w: int, screen_h: int, image_w: int, image_h: int
) -> None:
    result = fit_image(ScreenSize(width=screen_w, height=screen_h))
    assert result == ImageSize(width=image_w, height=image_h)


# --- fit_image: Randfälle ----------------------------------------------------------------------


def test_fit_image_one_by_one_screen_stays_one_by_one() -> None:
    assert fit_image(ScreenSize(width=1, height=1)) == ImageSize(width=1, height=1)


def test_fit_image_screen_equal_to_max_size_is_unchanged() -> None:
    assert fit_image(ScreenSize(width=1280, height=800)) == ImageSize(width=1280, height=800)


def test_fit_image_very_wide_screen_keeps_height_at_least_one() -> None:
    assert fit_image(ScreenSize(width=8000, height=1)) == ImageSize(width=1280, height=1)


def test_fit_image_very_tall_screen_keeps_width_at_least_one() -> None:
    assert fit_image(ScreenSize(width=1, height=8000)) == ImageSize(width=1, height=800)


def test_fit_image_width_fits_but_height_does_not() -> None:
    assert fit_image(ScreenSize(width=1000, height=1600)) == ImageSize(width=500, height=800)


def test_fit_image_height_fits_but_width_does_not() -> None:
    assert fit_image(ScreenSize(width=1600, height=700)) == ImageSize(width=1280, height=560)


def test_fit_image_uses_given_max_size() -> None:
    max_size = ImageSize(width=640, height=480)
    assert fit_image(ScreenSize(width=1920, height=1080), max_size) == ImageSize(
        width=640, height=360
    )


def test_fit_image_never_enlarges_small_screen_even_with_large_max_size() -> None:
    max_size = ImageSize(width=3000, height=3000)
    assert fit_image(ScreenSize(width=300, height=200), max_size) == ImageSize(
        width=300, height=200
    )


# --- for_screen --------------------------------------------------------------------------------


def test_for_screen_uses_default_max_size() -> None:
    screen = ScreenSize(width=1920, height=1080)
    geometry = ScreenGeometry.for_screen(screen)
    assert geometry.screen == screen
    assert geometry.image == ImageSize(width=1280, height=720)


def test_for_screen_uses_given_max_size() -> None:
    screen = ScreenSize(width=1920, height=1080)
    geometry = ScreenGeometry.for_screen(screen, ImageSize(width=960, height=960))
    assert geometry.image == ImageSize(width=960, height=540)


# --- Umrechnung: Beispiel aus Abschnitt 5 ------------------------------------------------------


@pytest.mark.parametrize(
    ("image_xy", "screen_xy"),
    [((0, 0), (0, 0)), ((1, 1), (2, 2)), ((1279, 719), (1919, 1079))],
)
def test_to_display_matches_spec_example(
    image_xy: tuple[int, int], screen_xy: tuple[int, int]
) -> None:
    result = geometry_1080p().to_display(ImagePoint(x=image_xy[0], y=image_xy[1]))
    assert result == Point(x=screen_xy[0], y=screen_xy[1])


@pytest.mark.parametrize(
    ("screen_xy", "image_xy"),
    [((0, 0), (0, 0)), ((2, 2), (1, 1)), ((1919, 1079), (1279, 719)), ((1, 1), (1, 1))],
)
def test_to_image_matches_formula_on_1080p(
    screen_xy: tuple[int, int], image_xy: tuple[int, int]
) -> None:
    # (1, 1): x = ((2·1 + 1) · 1280) // (2 · 1920) = 3840 // 3840 = 1
    result = geometry_1080p().to_image(Point(x=screen_xy[0], y=screen_xy[1]))
    assert result == ImagePoint(x=image_xy[0], y=image_xy[1])


def test_to_display_on_very_wide_screen_stays_in_single_row() -> None:
    geometry = ScreenGeometry(
        screen=ScreenSize(width=8000, height=1), image=ImageSize(width=1280, height=1)
    )
    assert geometry.to_display(ImagePoint(x=1279, y=0)) == Point(x=7996, y=0)
    assert geometry.to_display(ImagePoint(x=0, y=0)) == Point(x=3, y=0)


def test_one_by_one_geometry_maps_origin_to_origin() -> None:
    geometry = ScreenGeometry.for_screen(ScreenSize(width=1, height=1))
    assert geometry.to_display(ImagePoint(x=0, y=0)) == Point(x=0, y=0)
    assert geometry.to_image(Point(x=0, y=0)) == ImagePoint(x=0, y=0)


# --- in_image ----------------------------------------------------------------------------------


@pytest.mark.parametrize(("x", "y"), [(0, 0), (1279, 719), (0, 719), (1279, 0), (640, 360)])
def test_in_image_true_for_points_inside(x: int, y: int) -> None:
    assert geometry_1080p().in_image(ImagePoint(x=x, y=y)) is True


@pytest.mark.parametrize(("x", "y"), [(-1, 0), (0, -1), (1280, 0), (0, 720), (1280, 720)])
def test_in_image_false_for_points_directly_outside(x: int, y: int) -> None:
    assert geometry_1080p().in_image(ImagePoint(x=x, y=y)) is False


# --- Außerhalb: ablehnen (Abschnitt 6) ---------------------------------------------------------


def test_out_of_image_error_is_value_error() -> None:
    assert issubclass(OutOfImageError, ValueError)


@pytest.mark.parametrize(("x", "y"), [(-1, 0), (0, -1), (1280, 0), (0, 720), (1280, 720)])
def test_to_display_rejects_point_directly_outside_image(x: int, y: int) -> None:
    with pytest.raises(OutOfImageError, match="außerhalb"):
        geometry_1080p().to_display(ImagePoint(x=x, y=y))


def test_to_display_error_names_point_and_image_size() -> None:
    # Spezifikation 1.1: Die Meldung nennt die Größe, gegen die geprüft wurde (hier das Bild).
    with pytest.raises(OutOfImageError) as info:
        geometry_1080p().to_display(ImagePoint(x=2000, y=333))
    message = str(info.value)
    assert "außerhalb" in message
    assert "2000" in message
    assert "333" in message
    assert "1280" in message
    assert "720" in message


@pytest.mark.parametrize(("x", "y"), [(1920, 0), (0, 1080), (1920, 1080), (5000, 5000)])
def test_to_image_rejects_point_outside_screen(x: int, y: int) -> None:
    with pytest.raises(OutOfImageError, match="außerhalb"):
        geometry_1080p().to_image(Point(x=x, y=y))


def test_to_image_error_names_point_and_screen_size() -> None:
    # Spezifikation 1.1: Die Meldung nennt die Größe, gegen die geprüft wurde (hier der Bildschirm).
    with pytest.raises(OutOfImageError) as info:
        geometry_1080p().to_image(Point(x=5000, y=444))
    message = str(info.value)
    assert "außerhalb" in message
    assert "5000" in message
    assert "444" in message
    assert "1920" in message
    assert "1080" in message
