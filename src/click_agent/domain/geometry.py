"""Koordinaten zwischen Bildschirm und Modellbild (Spezifikation: docs/SPEC-GEOMETRIE.md).

Platzhalter: Deklarationen stehen, Verhalten und der Validator "Bild nicht größer als
Bildschirm" fehlen noch.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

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
    raise NotImplementedError


class ScreenGeometry(_Model):
    screen: ScreenSize
    image: ImageSize

    @classmethod
    def for_screen(cls, screen: ScreenSize, max_size: ImageSize = MAX_IMAGE_SIZE) -> ScreenGeometry:
        raise NotImplementedError

    def to_display(self, p: ImagePoint) -> Point:
        raise NotImplementedError

    def to_image(self, p: Point) -> ImagePoint:
        raise NotImplementedError

    def in_image(self, p: ImagePoint) -> bool:
        raise NotImplementedError
