"""Fehlerfälle des Pillow-ImageScalers (docs/SPEC-IMAGE-SCALER.md, Abschnitte 3.1 bis 3.3, 5, 6).

Für jeden Fall gilt: Es kommt `ImageScaleError`, die Meldung enthält keine Eingabe-Bytes, und keine
Warnung dringt nach außen. Große Bilder nur als handgebaute Kopfdaten, nie wirklich dekodiert.
"""

from __future__ import annotations

import io
import random
import struct
import time
import warnings
import zlib
from collections.abc import Callable

import pytest
from PIL import Image, ImageFile
from png_tools import (
    assert_no_input_bytes,
    assert_only_core_chunks,
    assert_solid,
    decode,
    encode,
    encode_as,
    header_only_png,
    make_chunk,
    noise_image,
    parse_chunks,
    solid_png,
    with_chunk_before_idat,
)

from click_agent.deciders.image_scaler import MAX_INPUT_PIXELS, ImageScaleError, PillowImageScaler
from click_agent.domain.geometry import ImageSize

_MARKER = "GEHEIM-MARKER-7f3a9c"


def _scale_error(data: bytes) -> ImageScaleError:
    """Ruft `scale` auf und liefert den `ImageScaleError`; keine Warnung darf entweichen."""
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        with pytest.raises(ImageScaleError) as info:
            PillowImageScaler().scale(data, ImageSize(width=16, height=10))
    assert [str(w.message) for w in caught] == [], "Warnung nach außen gedrungen"
    return info.value


def _valid_png() -> bytes:
    """Rauschbild (großes IDAT) mit Text-Chunk, der eine erkennbare Markierung trägt."""
    marker_chunk = make_chunk(b"tEXt", b"Comment\x00" + _MARKER.encode())
    return with_chunk_before_idat(encode(noise_image(64, 48, seed=11)), marker_chunk)


def _first_idat_offset_and_length(png: bytes) -> tuple[int, int]:
    idat = next(c for c in parse_chunks(png) if c.kind == b"IDAT")
    return idat.offset, len(idat.data)


def _set_crc(data: bytearray, offset: int, length: int) -> None:
    """Rechnet die CRC des Chunks bei `offset` neu (damit nur der Inhalt kaputt ist)."""
    crc = zlib.crc32(bytes(data[offset + 4 : offset + 8 + length]))
    data[offset + 8 + length : offset + 12 + length] = struct.pack(">I", crc)


# --- Eingaben, die kein (gültiges) PNG sind --------------------------------------------------


def _empty() -> bytes:
    return b""


def _random_bytes() -> bytes:
    return random.Random(7).randbytes(512)  # noqa: S311 (Testdaten, kein Krypto)


def _random_after_signature() -> bytes:
    return b"\x89PNG\r\n\x1a\n" + random.Random(8).randbytes(256)  # noqa: S311 (Testdaten)


def _jpeg() -> bytes:
    return encode_as(noise_image(20, 20), "JPEG")


def _gif() -> bytes:
    return encode_as(noise_image(20, 20), "GIF")


def _bmp() -> bytes:
    return encode_as(noise_image(20, 20), "BMP")


def _signature_only() -> bytes:
    return _valid_png()[:8]


def _cut_in_signature() -> bytes:
    return _valid_png()[:5]


def _cut_in_ihdr() -> bytes:
    return _valid_png()[:20]


def _cut_in_idat() -> bytes:
    png = _valid_png()
    offset, length = _first_idat_offset_and_length(png)
    return png[: offset + 8 + length // 2]


def _ihdr_wrong_crc() -> bytes:
    data = bytearray(_valid_png())
    data[8 + 8 + 12] ^= 0xFF  # letztes Byte der IHDR-Daten, CRC bleibt alt
    return bytes(data)


def _ihdr_invalid_bit_depth() -> bytes:
    data = bytearray(_valid_png())
    data[8 + 8 + 8] = 3  # Bittiefe 3 gibt es nicht; CRC passt
    _set_crc(data, 8, 13)
    return bytes(data)


def _idat_invalid_chunk_type() -> bytes:
    png = _valid_png()
    offset, _ = _first_idat_offset_and_length(png)
    data = bytearray(png)
    data[offset + 4 : offset + 8] = b"\xfe\xed\x01G"
    return bytes(data)


def _chunk_length_beyond_file() -> bytes:
    png = _valid_png()
    offset, _ = _first_idat_offset_and_length(png)
    data = bytearray(png)
    data[offset : offset + 4] = struct.pack(">I", 0x7FFF_FFF0)
    return bytes(data)


def _idat_broken_compressed_data() -> bytes:
    png = _valid_png()
    offset, length = _first_idat_offset_and_length(png)
    data = bytearray(png)
    for index in range(offset + 8 + length // 3, offset + 8 + length // 3 + 16):
        data[index] ^= 0xFF
    _set_crc(data, offset, length)
    return bytes(data)


def _idat_broken_zlib_header() -> bytes:
    png = _valid_png()
    offset, length = _first_idat_offset_and_length(png)
    data = bytearray(png)
    data[offset + 8 : offset + 10] = b"\x00\x00"
    _set_crc(data, offset, length)
    return bytes(data)


def _no_idat() -> bytes:
    return header_only_png(64, 48)


# --- Andere Formate, die die Chunk-Prüfung bestehen (Abschnitt 3.1) ---------------------------
# Unter 16 Byte gibt es ab Offset 8 keinen vollständigen Chunk-Kopf: Die Längenprüfung (7.7)
# findet nichts. Abgelehnt werden diese Bilder also nur, weil allein PNG geöffnet wird.


def _tiny_ppm() -> bytes:
    return b"P6 1 1 255\n\x10\x20\x30"


def _tiny_pgm() -> bytes:
    return b"P5 1 1 255\n\x80"


_OTHER_FORMATS: dict[str, Callable[[], bytes]] = {
    "ppm-winzig": _tiny_ppm,
    "pgm-winzig": _tiny_pgm,
}


# --- Chunk-Längen an den Grenzen (Abschnitt 7.7) ----------------------------------------------
# Angehängt nach IEND: Pillow liest dort nichts mehr und lädt das Bild allein ohne Fehler.


def _solid_reference() -> bytes:
    return solid_png(64, 48, (70, 140, 210))


def _trailing_head_without_data() -> bytes:
    """Genau 8 Byte Chunk-Kopf am Dateiende, Länge 5, keine Daten."""
    return _solid_reference() + struct.pack(">I", 5) + b"teSt"


def _trailing_length_over_end_by(overrun: int) -> bytes:
    data_length = 10
    head = struct.pack(">I", data_length + overrun) + b"teSt"
    return _solid_reference() + head + b"\x00" * data_length


def _trailing_length_over_end_by_one() -> bytes:
    return _trailing_length_over_end_by(1)


def _trailing_length_over_end_by_five() -> bytes:
    return _trailing_length_over_end_by(5)


def _trailing_length_over_end_by_sixteen() -> bytes:
    return _trailing_length_over_end_by(16)


def _trailing_length_at_least_2_pow_31() -> bytes:
    """Länge 0xFFFFFFF0 (>= 2^31) am Ende.

    Davor ein leerer Zusatz-Chunk mit CRC-Feld 0. Wer die Länge mit Vorzeichen liest (-16),
    springt 4 Byte zurück, liest dort eine Länge 0 und endet sauber am Dateiende, statt
    zufällig an anderer Stelle zu scheitern. Die Datei ist trotzdem kaputt: Die Länge reicht
    weit über das Ende hinaus.
    """
    empty_extra = struct.pack(">I", 0) + b"zzZz" + b"\x00\x00\x00\x00"
    huge_head = struct.pack(">I", 0xFFFF_FFF0) + b"teSt"
    return _solid_reference() + empty_extra + huge_head


_CHUNK_LENGTH_EDGES: dict[str, Callable[[], bytes]] = {
    "kopf-ohne-daten-am-ende": _trailing_head_without_data,
    "laenge-1-byte-ueber-ende": _trailing_length_over_end_by_one,
    "laenge-5-byte-ueber-ende": _trailing_length_over_end_by_five,
    "laenge-16-byte-ueber-ende": _trailing_length_over_end_by_sixteen,
    "laenge-ab-2-hoch-31": _trailing_length_at_least_2_pow_31,
}


_BAD_INPUTS: dict[str, Callable[[], bytes]] = {
    "leer": _empty,
    "zufallsbytes": _random_bytes,
    "zufall-nach-signatur": _random_after_signature,
    "jpeg": _jpeg,
    "gif": _gif,
    "bmp": _bmp,
    "nur-signatur": _signature_only,
    "abgeschnitten-in-signatur": _cut_in_signature,
    "abgeschnitten-in-ihdr": _cut_in_ihdr,
    "abgeschnitten-in-idat": _cut_in_idat,
    "ihdr-falsche-crc": _ihdr_wrong_crc,
    "ihdr-ungueltige-bittiefe": _ihdr_invalid_bit_depth,
    "idat-ungueltiger-chunk-typ": _idat_invalid_chunk_type,
    "chunk-laenge-ueber-dateiende": _chunk_length_beyond_file,
    "idat-kaputte-komprimierte-daten": _idat_broken_compressed_data,
    "idat-kaputter-zlib-kopf": _idat_broken_zlib_header,
    "ohne-idat": _no_idat,
    **_OTHER_FORMATS,
    **_CHUNK_LENGTH_EDGES,
}


@pytest.fixture(params=sorted(_BAD_INPUTS))
def bad_input(request: pytest.FixtureRequest) -> bytes:
    name = request.param
    assert isinstance(name, str)
    return _BAD_INPUTS[name]()


def test_bad_input_raises_image_scale_error(bad_input: bytes) -> None:
    _scale_error(bad_input)


def test_bad_input_error_keeps_original_exception_as_cause(bad_input: bytes) -> None:
    """Abschnitt 5: `raise … from err`, die ursprüngliche Ausnahme bleibt erhalten."""
    error = _scale_error(bad_input)
    assert isinstance(error.__cause__, Exception)
    assert not isinstance(error.__cause__, ImageScaleError)


def test_bad_input_error_message_contains_no_input_bytes(bad_input: bytes) -> None:
    message = str(_scale_error(bad_input))
    assert message.strip(), "Meldung ist leer"
    assert _MARKER not in message
    assert_no_input_bytes(message, bad_input)


def test_bad_input_is_not_reported_as_too_large(bad_input: bytes) -> None:
    """Das Schlüsselwort „zu groß“ ist der Pixelgrenze vorbehalten (Abschnitt 3.2)."""
    assert "zu groß" not in str(_scale_error(bad_input))


def test_valid_reference_png_is_accepted() -> None:
    """Gegenprobe: Die kaputten Varianten oben stammen von einem gültigen PNG ab."""
    out = PillowImageScaler().scale(_valid_png(), ImageSize(width=16, height=10))
    assert Image.open(io.BytesIO(out), formats=["PNG"]).size == (16, 10)


@pytest.mark.parametrize("name", sorted(_OTHER_FORMATS))
def test_other_format_is_readable_by_pillow_without_format_restriction(name: str) -> None:
    """Vorbedingung: Pillow würde das Bild ohne `formats` öffnen und laden."""
    data = _OTHER_FORMATS[name]()
    assert len(data) < 16, "ab Offset 8 darf kein vollständiger Chunk-Kopf stehen"
    image = Image.open(io.BytesIO(data))
    image.load()
    assert image.format != "PNG"
    assert image.size == (1, 1)


@pytest.mark.parametrize("name", sorted(_OTHER_FORMATS))
def test_other_format_readable_by_pillow_is_rejected(name: str) -> None:
    """Abschnitt 3.1: nur PNG öffnen, auch wenn Pillow das Format sonst lesen könnte."""
    _scale_error(_OTHER_FORMATS[name]())


@pytest.mark.parametrize("name", sorted(_CHUNK_LENGTH_EDGES))
def test_chunk_length_edge_case_is_loadable_by_pillow_alone(name: str) -> None:
    """Vorbedingung: Pillow selbst lädt diese Bilder; nur die eigene Längenprüfung lehnt ab."""
    image = decode(_CHUNK_LENGTH_EDGES[name]())
    assert image.size == (64, 48)


@pytest.mark.parametrize("name", sorted(_CHUNK_LENGTH_EDGES))
def test_chunk_length_beyond_file_end_is_rejected(name: str) -> None:
    """Abschnitt 7.7: Eine Chunk-Länge über das Dateiende hinaus ist ein kaputter Chunk."""
    error = _scale_error(_CHUNK_LENGTH_EDGES[name]())
    assert isinstance(error.__cause__, Exception)


# --- Tolerierte Abweichungen (Klarstellungen 1.1, Abschnitte 7.1 und 7.2) -------------------

_SOLID = (70, 140, 210)


def _assert_scaled_normally(png: bytes) -> None:
    out = PillowImageScaler().scale(png, ImageSize(width=16, height=10))
    assert_only_core_chunks(out)
    image = decode(out)
    assert image.mode == "RGB"
    assert image.size == (16, 10)
    assert_solid(image, _SOLID)


def test_png_without_iend_but_complete_pixels_is_scaled_normally() -> None:
    """Abschnitt 7.2: fehlendes IEND bei vollständigen Pixeln wird akzeptiert."""
    png = solid_png(64, 48, _SOLID)
    assert parse_chunks(png)[-1].kind == b"IEND"
    without_iend = png[:-12]
    assert not without_iend.endswith(make_chunk(b"IEND", b""))
    _assert_scaled_normally(without_iend)


def test_png_with_wrong_idat_crc_but_readable_data_is_scaled_normally() -> None:
    """Abschnitt 7.1: Der Scaler prüft die IDAT-CRC nicht selbst; lesbare Daten zählen."""
    png = solid_png(64, 48, _SOLID)
    offset, length = _first_idat_offset_and_length(png)
    data = bytearray(png)
    data[offset + 8 + length] ^= 0xFF  # erstes Byte der IDAT-CRC
    _assert_scaled_normally(bytes(data))


def test_chunk_data_ending_exactly_at_file_end_without_crc_is_scaled_normally() -> None:
    """Abschnitte 7.2 und 7.7: IEND ohne CRC, Daten (Länge 0) enden genau am Dateiende."""
    png = solid_png(64, 48, _SOLID)
    assert parse_chunks(png)[-1].kind == b"IEND"
    without_crc = png[:-4]
    assert without_crc.endswith(struct.pack(">I", 0) + b"IEND")
    assert decode(without_crc).size == (64, 48), "Vorbedingung: Pillow lädt es"
    _assert_scaled_normally(without_crc)


def test_last_chunk_with_data_ending_exactly_at_file_end_is_scaled_normally() -> None:
    """Abschnitt 7.7: Zusatz-Chunk nach IEND mit Daten bis genau ans Ende, ohne CRC."""
    png = solid_png(64, 48, _SOLID) + struct.pack(">I", 6) + b"teSt" + b"\x00" * 6
    assert decode(png).size == (64, 48), "Vorbedingung: Pillow lädt es"
    _assert_scaled_normally(png)


def test_truncated_png_does_not_enable_load_truncated_images() -> None:
    _scale_error(_cut_in_idat())
    assert ImageFile.LOAD_TRUNCATED_IMAGES is False


# --- Pixelgrenze (Abschnitt 3.2) -------------------------------------------------------------


@pytest.mark.parametrize(
    ("width", "height"),
    [
        pytest.param(7681, 4320, id="8k-eine-spalte-mehr"),
        pytest.param(4320, 7681, id="8k-hochformat-eine-zeile-mehr"),
        pytest.param(MAX_INPUT_PIXELS + 1, 1, id="produkt-max-plus-1-breit"),
        pytest.param(1, MAX_INPUT_PIXELS + 1, id="produkt-max-plus-1-hoch"),
        pytest.param(15360, 8640, id="16k-ueber-pillows-warnschwelle"),
    ],
)
def test_header_over_pixel_limit_is_rejected_fast_as_too_large(width: int, height: int) -> None:
    data = header_only_png(width, height)
    started = time.perf_counter()
    error = _scale_error(data)
    elapsed = time.perf_counter() - started
    message = str(error)
    assert "zu groß" in message
    assert str(width) in message
    assert str(height) in message
    assert_no_input_bytes(message, data)
    assert elapsed < 2.0, f"Grenzprüfung dauerte {elapsed:.2f} s, offenbar wurde dekodiert"


def test_header_beyond_pillow_bomb_limit_is_image_scale_error() -> None:
    """Pillow wirft hier schon beim Öffnen `DecompressionBombError` (Abschnitt 5)."""
    data = header_only_png(2**31 - 1, 2**31 - 1)
    started = time.perf_counter()
    message = str(_scale_error(data))
    assert time.perf_counter() - started < 2.0
    assert_no_input_bytes(message, data)


@pytest.mark.parametrize(
    ("width", "height"),
    [
        pytest.param(7680, 4320, id="8k-quer"),
        pytest.param(4320, 7680, id="8k-hochformat"),
        pytest.param(MAX_INPUT_PIXELS, 1, id="max-mal-1"),
        pytest.param(1, MAX_INPUT_PIXELS, id="1-mal-max"),
    ],
)
def test_header_exactly_at_pixel_limit_is_not_rejected_as_too_large(
    width: int, height: int
) -> None:
    """Genau `MAX_INPUT_PIXELS` ist erlaubt (Abschnitt 3.2).

    Die handgebaute Datei hat keine Pixeldaten und scheitert deshalb beim Dekodieren; die
    Meldung darf dann aber nicht die Pixelgrenze nennen.
    """
    error = _scale_error(header_only_png(width, height))
    assert "zu groß" not in str(error)
