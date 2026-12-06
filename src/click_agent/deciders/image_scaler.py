"""Pillow-ImageScaler: bringt einen PNG-Screenshot auf die Bildgröße, die das Modell sieht.

Spezifikation: docs/SPEC-IMAGE-SCALER.md.
"""

from __future__ import annotations

from typing import Final

from PIL import Image

from click_agent.domain.geometry import ImageSize

MAX_INPUT_PIXELS: Final = 7680 * 4320
RESAMPLE: Final = Image.Resampling.LANCZOS


class ImageScaleError(Exception):
    """Einziger Fehler, der aus `PillowImageScaler.scale` herauskommt."""


class PillowImageScaler:
    """Skaliert PNG-Bytes mit Pillow auf genau `size` (Spezifikation: docs/SPEC-IMAGE-SCALER.md)."""

    def scale(self, png: bytes, size: ImageSize) -> bytes:
        """Liefert ein einheitliches RGB-PNG in der Größe `size` (Spezifikation, Abschnitt 3)."""
        raise NotImplementedError
