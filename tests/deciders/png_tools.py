"""Hilfen für die Tests des Pillow-ImageScalers (docs/SPEC-IMAGE-SCALER.md, Abschnitt 6).

- Ein eigener, kleiner PNG-Chunk-Parser **ohne Pillow** (Signatur, Länge, Typ, CRC).
- Bausteine für handgebaute PNG-Dateien (nur Kopfdaten, kaputte Chunks).
- Testbilder werden nur in Funktionen erzeugt, nie auf Modulebene (mutmut-Regel).

Name `png_tools` statt `fakes` o. ä.: Die Testverzeichnisse haben kein `__init__.py`, Modulnamen
müssen deshalb im ganzen Testbaum eindeutig sein.
"""

from __future__ import annotations

import io
import random
import struct
import zlib
from collections.abc import Sequence
from dataclasses import dataclass

from PIL import Image

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


@dataclass(frozen=True)
class Chunk:
    """Ein PNG-Chunk mit Typ, Daten und Position (Beginn des Längenfelds) in der Datei."""

    kind: bytes
    data: bytes
    offset: int


@dataclass(frozen=True)
class Header:
    """Felder der IHDR (PNG-Spezifikation, Abschnitt 11.2.2)."""

    width: int
    height: int
    bit_depth: int
    color_type: int
    interlace: int


def parse_chunks(png: bytes) -> list[Chunk]:
    """Zerlegt ein PNG in Chunks und prüft dabei Signatur, Länge, Typ und CRC.

    Wirft `AssertionError`, wenn die Datei nicht sauber aus Chunks besteht, eine CRC falsch ist
    oder nach `IEND` noch Bytes folgen.
    """
    assert png[:8] == PNG_SIGNATURE, "PNG-Signatur fehlt"
    chunks: list[Chunk] = []
    pos = 8
    while pos < len(png):
        assert pos + 12 <= len(png), "Chunk-Kopf abgeschnitten"
        (length,) = struct.unpack(">I", png[pos : pos + 4])
        assert length < 2**31, "Chunk-Länge über 2^31 - 1"
        kind = png[pos + 4 : pos + 8]
        assert all(65 <= c <= 90 or 97 <= c <= 122 for c in kind), f"ungültiger Typ {kind!r}"
        end = pos + 8 + length
        assert end + 4 <= len(png), "Chunk-Daten abgeschnitten"
        data = png[pos + 8 : end]
        (crc,) = struct.unpack(">I", png[end : end + 4])
        assert crc == zlib.crc32(kind + data), f"CRC von {kind!r} falsch"
        chunks.append(Chunk(kind=kind, data=data, offset=pos))
        pos = end + 4
        if kind == b"IEND":
            break
    assert pos == len(png), "Bytes nach IEND"
    return chunks


def chunk_kinds(png: bytes) -> list[bytes]:
    return [c.kind for c in parse_chunks(png)]


def assert_only_core_chunks(png: bytes) -> None:
    """Abschnitt 4: genau `IHDR`, ein oder mehrere `IDAT`, `IEND`, in dieser Reihenfolge."""
    kinds = chunk_kinds(png)
    assert len(kinds) >= 3, kinds
    assert kinds[0] == b"IHDR", kinds
    assert kinds[-1] == b"IEND", kinds
    assert all(k == b"IDAT" for k in kinds[1:-1]), kinds


def header_of(png: bytes) -> Header:
    first = parse_chunks(png)[0]
    assert first.kind == b"IHDR"
    width, height, bit_depth, color_type, _, _, interlace = struct.unpack(">IIBBBBB", first.data)
    return Header(
        width=width,
        height=height,
        bit_depth=bit_depth,
        color_type=color_type,
        interlace=interlace,
    )


def make_chunk(kind: bytes, data: bytes) -> bytes:
    """Ein korrekt gebauter Chunk (Länge, Typ, Daten, CRC)."""
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


def header_only_png(width: int, height: int) -> bytes:
    """Signatur, IHDR (8 Bit RGB) und IEND, **ohne** Pixeldaten (kein IDAT)."""
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return PNG_SIGNATURE + make_chunk(b"IHDR", ihdr) + make_chunk(b"IEND", b"")


def with_chunk_before_idat(png: bytes, extra: bytes) -> bytes:
    """Fügt einen fertigen Chunk direkt vor dem ersten IDAT ein."""
    first_idat = next(c for c in parse_chunks(png) if c.kind == b"IDAT")
    return png[: first_idat.offset] + extra + png[first_idat.offset :]


def encode(image: Image.Image, **save_options: object) -> bytes:
    """Speichert ein Pillow-Bild als PNG-Bytes."""
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", **save_options)
    return buffer.getvalue()


def encode_as(image: Image.Image, image_format: str) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format=image_format)
    return buffer.getvalue()


def decode(png: bytes) -> Image.Image:
    """Öffnet PNG-Bytes mit Pillow (nur PNG) und lädt die Pixel."""
    image = Image.open(io.BytesIO(png), formats=["PNG"])
    image.load()
    return image


def solid_png(width: int, height: int, color: tuple[int, int, int] = (40, 120, 200)) -> bytes:
    return encode(Image.new("RGB", (width, height), color))


def noise_image(width: int, height: int, seed: int = 1) -> Image.Image:
    """Bild mit Zufallspixeln aus festem Seed (unterscheidet Filter, komprimiert schlecht)."""
    data = random.Random(seed).randbytes(width * height * 3)  # noqa: S311 (Testdaten, kein Krypto)
    return Image.frombytes("RGB", (width, height), data)


def rgb_at(image: Image.Image, xy: tuple[int, int]) -> tuple[int, int, int]:
    """RGB-Pixel; `getpixel` liefert eine Union und wird hier eingegrenzt."""
    pixel = image.getpixel(xy)
    assert isinstance(pixel, tuple), f"Tupel erwartet, nicht {pixel!r}"
    assert len(pixel) == 3
    r, g, b = pixel
    assert isinstance(r, int)
    assert isinstance(g, int)
    assert isinstance(b, int)
    return (r, g, b)


def all_rgb(image: Image.Image) -> list[tuple[int, int, int]]:
    """Alle Pixel eines RGB-Bildes (ohne das veraltete `getdata()`)."""
    assert image.mode == "RGB"
    raw = image.tobytes()
    return [(raw[i], raw[i + 1], raw[i + 2]) for i in range(0, len(raw), 3)]


def assert_solid(image: Image.Image, color: Sequence[int], tolerance: int = 1) -> None:
    """Jedes Pixel weicht je Kanal höchstens um `tolerance` von `color` ab."""
    expected = tuple(color)
    for pixel in set(all_rgb(image)):
        assert all(abs(p - e) <= tolerance for p, e in zip(pixel, expected, strict=True)), (
            f"Pixel {pixel} weicht von {expected} ab"
        )


def assert_no_input_bytes(message: str, data: bytes) -> None:
    """Die Fehlermeldung enthält keine Auszüge der Eingabe (Abschnitt 5).

    Geprüft werden Fenster von 8 Bytes (als `repr`, Hex und Latin-1) und Fenster von 4 Bytes mit
    mindestens einem nicht druckbaren Byte (als `repr`, z. B. ein kaputter Chunk-Typ).
    """
    sample = data[:2048] + data[-2048:]
    for index in range(len(sample) - 3):
        window = sample[index : index + 4]
        if any(c < 32 or c > 126 for c in window):
            assert repr(window)[2:-1] not in message, f"Bytes {window!r} in der Meldung"
    for index in range(len(sample) - 7):
        window = sample[index : index + 8]
        assert repr(window)[2:-1] not in message, f"Bytes {window!r} in der Meldung"
        assert window.hex() not in message.lower(), f"Hex von {window!r} in der Meldung"
        assert window.decode("latin-1") not in message, f"Text {window!r} in der Meldung"
