"""Koordinaten zwischen Bildschirm und Modellbild (Spezifikation: docs/SPEC-GEOMETRIE.md).

Alles ist exakte Ganzzahl-Rechnung (kein float). Punkte außerhalb werden abgelehnt, nie geklemmt.
"""

from __future__ import annotations

from fractions import Fraction
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from click_agent.domain.actions import Point
from click_agent.domain.task import ScreenSize


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class OutOfImageError(ValueError):
    """Ein Punkt liegt außerhalb des Bildes."""


class ImageSize(_Model):
    width: int = Field(gt=0)
    height: int = Field(gt=0)


class ImagePoint(_Model):
    x: int
    y: int


MAX_IMAGE_SIZE = ImageSize(width=1280, height=800)


def fit_image(screen: ScreenSize, max_size: ImageSize = MAX_IMAGE_SIZE) -> ImageSize:
    """Bildgröße für das Modell: unverändert, wenn sie passt, sonst exakt verkleinert."""
    if screen.width <= max_size.width and screen.height <= max_size.height:
        return ImageSize(width=screen.width, height=screen.height)
    factor = min(Fraction(max_size.width, screen.width), Fraction(max_size.height, screen.height))
    return ImageSize(
        width=max(1, int(screen.width * factor)),
        height=max(1, int(screen.height * factor)),
    )


def _check_not_larger(screen: ScreenSize, image: ImageSize) -> None:
    """Das Bild wird nie größer als der Bildschirm."""
    if image.width > screen.width or image.height > screen.height:
        msg = (
            f"Bild {image.width}x{image.height} ist größer als der "
            f"Bildschirm {screen.width}x{screen.height}"
        )
        raise ValueError(msg)


def _scale(value: int, numerator: int, denominator: int) -> int:
    """Mitte des Pixels `value` von Größe `denominator` nach `numerator`, abgerundet."""
    return ((2 * value + 1) * numerator) // (2 * denominator)


class ScreenGeometry(_Model):
    screen: ScreenSize
    image: ImageSize

    @model_validator(mode="after")
    def _image_fits_screen(self) -> Self:
        _check_not_larger(self.screen, self.image)
        return self

    @classmethod
    def for_screen(cls, screen: ScreenSize, max_size: ImageSize = MAX_IMAGE_SIZE) -> ScreenGeometry:
        return cls(screen=screen, image=fit_image(screen, max_size))

    def in_image(self, p: ImagePoint) -> bool:
        return 0 <= p.x < self.image.width and 0 <= p.y < self.image.height

    def to_display(self, p: ImagePoint) -> Point:
        if not self.in_image(p):
            msg = (
                f"Punkt ({p.x}, {p.y}) liegt außerhalb des Bildes "
                f"{self.image.width}x{self.image.height}"
            )
            raise OutOfImageError(msg)
        return Point(
            x=_scale(p.x, self.screen.width, self.image.width),
            y=_scale(p.y, self.screen.height, self.image.height),
        )

    def to_image(self, p: Point) -> ImagePoint:
        if p.x >= self.screen.width or p.y >= self.screen.height:
            msg = (
                f"Punkt ({p.x}, {p.y}) liegt außerhalb des Bildschirms "
                f"{self.screen.width}x{self.screen.height}"
            )
            raise OutOfImageError(msg)
        return ImagePoint(
            x=_scale(p.x, self.image.width, self.screen.width),
            y=_scale(p.y, self.image.height, self.screen.height),
        )
