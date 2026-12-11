"""Structural C2PA fixtures. The payloads do not contain real signatures."""

from zlib import crc32

import pytest

from c2pa import has_c2pa

SOI = b"\xff\xd8"
PNG = b"\x89PNG\r\n\x1a\n"
UUID_TAIL = bytes.fromhex("00110010800000aa00389b71")


def box(kind: bytes, payload: bytes) -> bytes:
    return (len(payload) + 8).to_bytes(4, "big") + kind + payload


def superbox(code: bytes, label: bytes, contents: bytes) -> bytes:
    desc = box(b"jumd", code + UUID_TAIL + b"\x03" + label + b"\0")
    return box(b"jumb", desc + contents)


def store(manifest_type: bytes = b"c2ma") -> bytes:
    assertion = superbox(b"cbor", b"c2pa.actions", box(b"cbor", b"\xa0"))
    parts = (
        superbox(b"c2as", b"c2pa.assertions", assertion)
        + superbox(b"c2cl", b"c2pa.claim.v2", box(b"cbor", b"\xa0"))
        + superbox(b"c2cs", b"c2pa.signature", box(b"cbor", b"\x80"))
    )
    return superbox(b"c2pa", b"c2pa", superbox(manifest_type, b"urn:c2pa:example", parts))


def app11(data: bytes, number: int = 1, instance: int = 1) -> bytes:
    payload = b"JP" + instance.to_bytes(2, "big") + number.to_bytes(4, "big") + data
    return b"\xff\xeb" + (len(payload) + 2).to_bytes(2, "big") + payload


def chunk(data: bytes, kind: bytes = b"caBX") -> bytes:
    return len(data).to_bytes(4, "big") + kind + data + crc32(kind + data).to_bytes(4, "big")


@pytest.mark.parametrize("code", [b"c2ma", b"c2um", b"c2md"])
def test_detect_store(code: bytes) -> None:
    assert has_c2pa(SOI + b"\xff\xe0\x00\x02\xff" + app11(store(code)))
    assert has_c2pa(PNG + chunk(bytes(13), b"IHDR") + chunk(store(code)))


def test_compressed_manifest() -> None:
    compressed = superbox(b"c2cm", b"urn:c2pa:example", box(b"brob", b"payload"))
    assert has_c2pa(PNG + chunk(superbox(b"c2pa", b"c2pa", compressed)))
    assert not has_c2pa(PNG + chunk(store(b"c2cm")))
    damaged = superbox(b"c2cm", b"urn:c2pa:partial", box(b"brob", b"payload") + b"x")
    assert not has_c2pa(PNG + chunk(superbox(b"c2pa", b"c2pa", damaged + compressed)))


def test_skip_unrelated_boxes_and_segments() -> None:
    extension = superbox(b"test", b"example", box(b"json", b"{}"))
    manifest = superbox(b"c2cm", b"urn:c2pa:example", box(b"brob", b"payload"))
    data = superbox(b"c2pa", b"c2pa", extension + manifest + extension)
    assert has_c2pa(SOI + app11(extension) + app11(data, instance=9))


def test_jpeg_segments_must_be_contiguous_and_in_sequence() -> None:
    data = store()
    start, rest = SOI + app11(data[:60]), data[:8] + data[60:]
    assert has_c2pa(start + app11(rest, 2))
    assert not has_c2pa(start)
    assert not has_c2pa(start + app11(rest, 3))
    assert not has_c2pa(start + app11(rest, 2, 7))
    assert not has_c2pa(start + app11(bytes(4) + rest[4:], 2))
    assert not has_c2pa(start + b"\xff\xe0\x00\x02" + app11(rest, 2))


def test_extended_box_length_in_segments() -> None:
    data = store()
    header = b"\0\0\0\x01jumb" + (len(data) + 8).to_bytes(8, "big")
    start = SOI + app11(header + data[8:60])
    assert has_c2pa(start + app11(header + data[60:], 2))
    assert not has_c2pa(start + app11(header[:8] + data[60:], 2))
    assert not has_c2pa(start + app11(header[:8] + bytes(8) + data[60:], 2))


def test_reject_invalid_container() -> None:
    segment, png_chunk = app11(store()), chunk(store())
    for i in range(len(segment)):
        assert not has_c2pa(SOI + segment[:i])
    for i in range(len(png_chunk)):
        assert not has_c2pa(PNG + png_chunk[:i])
    assert not has_c2pa(SOI + segment.replace(b"JP", b"XX"))
    assert not has_c2pa(SOI + segment.replace(b"\xff\xeb", b"\xff\xe1"))
    assert not has_c2pa(SOI + b"\xff\xeb\x00\x01" + segment)
    assert not has_c2pa(SOI + b"\xff\xda" + segment)
    assert not has_c2pa(PNG + chunk(store(), b"tEXt"))
    assert not has_c2pa(PNG + chunk(b"", b"IDAT") + png_chunk)
    assert not has_c2pa(PNG + png_chunk[:-1] + bytes([png_chunk[-1] ^ 1]))
    assert not has_c2pa(store())


@pytest.mark.parametrize(
    "invalid",
    [
        b"jumbc2pa",
        store()[:-1],
        store() + b"extra",
        store().replace(b"jumb", b"free", 1),
        store().replace(b"jumd", b"jumb", 1),
        store().replace(b"\x00\x00\x00\x1ejumd", bytes(4) + b"jumd", 1),
        store().replace(UUID_TAIL, bytes(12), 1),
        store().replace(b"\x03c2pa\0", b"\x01c2pa\0", 1),
        store().replace(b"c2pa\0", b"c2paX", 1),
        store().replace(b"c2pa\0", b"fake\0", 1),
        superbox(b"c2pa", b"c2pa", b""),
        store(b"fake"),
        store().replace(b"c2cl", b"c2as", 1),
        store().replace(b"c2cs", b"fake", 1),
        store().replace(b"jumdcbor", b"xxxxcbor", 1),
        store().replace(b"\x09cbor\xa0", b"\x99cbor\xa0", 1),
        store().replace(b"example", b"exampl\xff"),
        store().replace(b"example", b"exam\xef\xbb\xbf"),
        store().replace(b"example", b"exam\xef\xbf\xbf"),
        store().replace(b"actions", b"act/ons"),
    ],
)
def test_reject_invalid_store(invalid: bytes) -> None:
    assert not has_c2pa(SOI + app11(invalid))
    assert not has_c2pa(PNG + chunk(invalid))
