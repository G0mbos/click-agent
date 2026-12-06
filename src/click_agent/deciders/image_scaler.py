"""Pillow-ImageScaler: bringt einen PNG-Screenshot auf die Bildgröße, die das Modell sieht.

Spezifikation: docs/SPEC-IMAGE-SCALER.md.
"""

from __future__ import annotations

import struct
import warnings
from io import BytesIO
from typing import Final

from PIL import Image

from click_agent.domain.geometry import ImageSize

MAX_INPUT_PIXELS: Final = 7680 * 4320
RESAMPLE: Final = Image.Resampling.LANCZOS

# Alles, was Pillow bei kaputten Eingaben wirft (Spezifikation, Abschnitt 5).
# MemoryError gehört bewusst nicht dazu. UnidentifiedImageError und
# DecompressionBombError sind Unterklassen von OSError bzw. Exception und werden
# hier ausdrücklich genannt, damit die Liste vollständig lesbar bleibt.
_PILLOW_ERRORS: Final = (
    OSError,
    SyntaxError,
    ValueError,
    struct.error,
    Image.DecompressionBombError,
)


_PNG_SIGNATURE_SIZE: Final = 8
_CHUNK_HEAD_SIZE: Final = 8  # 4 Byte Länge, 4 Byte Typ
_CRC_SIZE: Final = 4


class ImageScaleError(Exception):
    """Einziger Fehler, der aus `PillowImageScaler.scale` herauskommt."""


def _open_png(png: bytes) -> Image.Image:
    """Öffnet nur PNG und prüft die Pixelgrenze anhand der Kopfdaten, ohne zu dekodieren."""
    # Pillow warnt in `Image.open` schon ab ca. 89 Mio. Pixeln (DecompressionBombWarning),
    # also vor unserer eigenen Grenze. Der Filter gilt nur in diesem Block und wird danach
    # wiederhergestellt, `warnings.filters` bleibt global unverändert.
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        image = Image.open(BytesIO(png), formats=["PNG"])
    width, height = image.size
    if width * height > MAX_INPUT_PIXELS:
        image.close()
        raise ImageScaleError(
            f"Bild zu groß: {width}x{height} Pixel, erlaubt sind höchstens {MAX_INPUT_PIXELS}."
        )
    return image


def _check_chunk_lengths(png: bytes) -> None:
    """Prüft, dass jede angegebene Chunk-Länge in die Eingabe passt.

    Pillow liest bei einer zu großen IDAT-Länge einfach weiter und liefert ein scheinbar
    gültiges Bild. Hier wird nur die Länge geprüft, nicht die CRC (Spezifikation 7.1), und
    ein fehlendes oder verkürztes Ende nach dem letzten ganzen Chunk bleibt erlaubt (7.2).
    """
    position = _PNG_SIGNATURE_SIZE
    while position + _CHUNK_HEAD_SIZE <= len(png):
        (length,) = struct.unpack(">I", png[position : position + 4])
        if position + _CHUNK_HEAD_SIZE + length > len(png):
            raise ValueError("Chunk-Länge reicht über das Dateiende hinaus.")
        position += _CHUNK_HEAD_SIZE + length + _CRC_SIZE


def _encode(image: Image.Image) -> bytes:
    """Kodiert als PNG ohne Metadaten (nur IHDR, IDAT, IEND)."""
    image.info.clear()
    buffer = BytesIO()
    image.save(buffer, format="PNG", compress_level=6, optimize=False, icc_profile=None)
    return buffer.getvalue()


class PillowImageScaler:
    """Skaliert PNG-Bytes mit Pillow auf genau `size` (Spezifikation: docs/SPEC-IMAGE-SCALER.md)."""

    def scale(self, png: bytes, size: ImageSize) -> bytes:
        """Liefert ein einheitliches RGB-PNG in der Größe `size` (Spezifikation, Abschnitt 3)."""
        try:
            with _open_png(png) as opened:
                _check_chunk_lengths(png)
                opened.load()
                rgb = opened.convert("RGB")
            return _encode(rgb.resize((size.width, size.height), RESAMPLE))
        except _PILLOW_ERRORS as err:
            # Feste Meldung: Pillows Text könnte Bytes der Eingabe enthalten.
            raise ImageScaleError("Das Bild lässt sich nicht als PNG skalieren.") from err
