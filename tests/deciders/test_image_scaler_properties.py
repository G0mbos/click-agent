"""Property-Tests für den Pillow-ImageScaler (docs/SPEC-IMAGE-SCALER.md, Abschnitte 4, 6).

Eingabe: Quellgröße 1 bis 64 je Seite, Zielgröße 1 bis 64 je Seite, zufällige Farbe (bei RGBA mit
zufälligem Alpha). Die Strategien liefern nur reine Daten; Bilder entstehen erst im Test.
"""

from __future__ import annotations

from hypothesis import given, settings
from hypothesis import strategies as st
from PIL import Image
from png_tools import (
    assert_only_core_chunks,
    assert_solid,
    decode,
    encode,
    header_of,
    noise_image,
)

from click_agent.deciders.image_scaler import PillowImageScaler
from click_agent.domain.geometry import ImageSize

_side = st.integers(min_value=1, max_value=64)
_channel = st.integers(min_value=0, max_value=255)
_color = st.tuples(_channel, _channel, _channel)


@settings(max_examples=150, deadline=None)
@given(
    source=st.tuples(_side, _side),
    target=st.tuples(_side, _side),
    color=_color,
    alpha=st.one_of(st.none(), _channel),
)
def test_output_has_size_mode_chunks_and_keeps_solid_color(
    source: tuple[int, int],
    target: tuple[int, int],
    color: tuple[int, int, int],
    alpha: int | None,
) -> None:
    if alpha is None:
        png = encode(Image.new("RGB", source, color))
    else:
        png = encode(Image.new("RGBA", source, (*color, alpha)))
    out = PillowImageScaler().scale(png, ImageSize(width=target[0], height=target[1]))

    assert_only_core_chunks(out)
    header = header_of(out)
    assert (header.width, header.height, header.bit_depth, header.color_type) == (
        *target,
        8,
        2,
    )
    image = decode(out)
    assert image.mode == "RGB"
    assert image.size == target
    assert_solid(image, color)


@settings(max_examples=100, deadline=None)
@given(source=st.tuples(_side, _side), target=st.tuples(_side, _side), color=_color)
def test_scaling_twice_equals_scaling_once(
    source: tuple[int, int], target: tuple[int, int], color: tuple[int, int, int]
) -> None:
    scaler = PillowImageScaler()
    size = ImageSize(width=target[0], height=target[1])
    once = scaler.scale(encode(Image.new("RGB", source, color)), size)
    assert scaler.scale(once, size) == once


@settings(max_examples=60, deadline=None)
@given(
    source=st.tuples(_side, _side),
    target=st.tuples(_side, _side),
    seed=st.integers(min_value=0, max_value=2**16),
)
def test_noise_image_is_idempotent_and_deterministic(
    source: tuple[int, int], target: tuple[int, int], seed: int
) -> None:
    png = encode(noise_image(*source, seed=seed))
    size = ImageSize(width=target[0], height=target[1])
    once = PillowImageScaler().scale(png, size)
    assert PillowImageScaler().scale(png, size) == once
    assert PillowImageScaler().scale(once, size) == once
