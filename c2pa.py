"""Detect embedded C2PA manifest stores without verifying claims or signatures."""

import re
from collections.abc import Iterator
from zlib import crc32

# C2PA 2.5, section 11.5, table 2. Each type UUID starts with a four-byte code.
_UUID_SUFFIX = bytes.fromhex("00110010800000aa00389b71")
_INVALID_LABEL = re.compile(r"[\x00-\x1f\x7f-\x9f\ufeff\uffff/;?#]")
_PARTS = {
    b"c2as": ((b"c2pa.assertions",), b"jumb"),
    b"c2cl": ((b"c2pa.claim", b"c2pa.claim.v2"), b"cbor"),
    b"c2cs": ((b"c2pa.signature",), b"cbor"),
}


def _boxes(data: bytes) -> Iterator[tuple[bytes, bytes]]:
    """Read complete JUMBF boxes within the bounds of their parent."""
    start = 0
    while start < len(data):
        size = int.from_bytes(data[start : start + 4], "big")
        header = 8
        if size == 1:
            header = 16
            size = int.from_bytes(data[start + 8 : start + 16], "big")
        if size < header or start + size > len(data):
            raise ValueError("Invalid JUMBF box length")
        yield data[start + 4 : start + 8], data[start + header : start + size]
        start += size


def _superbox(data: bytes) -> tuple[bytes, bytes, Iterator[tuple[bytes, bytes]]]:
    children = _boxes(data)
    kind, desc = next(children, (b"", b""))
    if kind != b"jumd" or len(desc) < 19 or desc[16] & 3 != 3:
        raise ValueError("Missing requestable JUMBF description and label")
    label, terminator, _ = desc[17:].partition(b"\0")
    if not label or not terminator or _INVALID_LABEL.search(label.decode("utf-8")):
        raise ValueError("Invalid JUMBF label")
    code = desc[:4] if desc[4:16] == _UUID_SUFFIX else b""
    return code, label, children


def _has_content(boxes: Iterator[tuple[bytes, bytes]], expected: bytes) -> bool:
    # Consume every header to catch truncated trailing boxes. Contents stay opaque.
    count = 0
    for kind, value in boxes:
        if kind != expected:
            continue
        if not value:
            return False
        if kind == b"jumb":
            # Assertion content types vary. Validate their framing, not their payloads.
            _, _, contents = _superbox(value)
            if not sum(bool(payload) for _, payload in contents):
                return False
        count += 1
    return count >= 1 if expected == b"jumb" else count == 1


def _has_manifest(children: Iterator[tuple[bytes, bytes]]) -> bool:
    seen = set()
    for kind, payload in children:
        if kind != b"jumb":
            continue
        code, label, content = _superbox(payload)
        if code not in _PARTS:
            continue
        labels, expected = _PARTS[code]
        if code in seen or label not in labels or not _has_content(content, expected):
            return False
        seen.add(code)
    return seen == _PARTS.keys()


def _is_store(data: bytes) -> bool:
    try:
        ((kind, payload),) = _boxes(data)
        if kind != b"jumb":
            return False
        code, label, children = _superbox(payload)
        if code != b"c2pa" or label != b"c2pa":
            return False
        found = False
        for kind, payload in children:
            if kind != b"jumb":
                continue
            code, _, contents = _superbox(payload)
            if code == b"c2cm":
                if not _has_content(contents, b"brob"):
                    return False
            elif code in (b"c2ma", b"c2um", b"c2md"):
                if not _has_manifest(contents):
                    return False
            else:
                continue
            found = True
        return found
    except ValueError:
        return False


def _jpeg(blob: bytes) -> bool:
    pos = 2
    packet = bytearray()
    instance = b""
    sequence = 0
    while pos + 4 <= len(blob) and blob[pos] == 0xFF:
        marker = blob[pos + 1]
        if marker == 0xFF:  # Fill byte
            pos += 1
            continue
        if marker in (0xD9, 0xDA):  # End of image or start of scan
            break
        length = int.from_bytes(blob[pos + 2 : pos + 4], "big")
        end = pos + 2 + length
        if length < 2 or end > len(blob):
            break
        part = blob[pos + 4 : end]
        pos = end
        if marker != 0xEB or len(part) <= 16 or part[:2] != b"JP" or part[12:16] != b"jumb":
            packet.clear()
            continue
        # Contiguous APP11 segments repeat the instance ID and box header.
        size = int.from_bytes(part[8:12], "big")
        header = 16 if size == 1 else 8
        if header == 16:
            size = int.from_bytes(part[16:24], "big")
        if len(part) <= 8 + header or size < header:
            packet.clear()
            continue
        index = int.from_bytes(part[4:8], "big")
        if index == 1:
            instance = part[2:4]
            packet = bytearray(part[8:])
        elif (
            index == sequence + 1
            and instance == part[2:4]
            and packet[:header] == part[8 : 8 + header]
        ):
            packet.extend(part[8 + header :])
        else:
            packet.clear()
            continue
        sequence = index
        if len(packet) >= size:
            if _is_store(bytes(packet)):
                return True
            packet.clear()
    return False


def _png(blob: bytes) -> bool:
    pos = 8
    while pos + 12 <= len(blob):
        end = pos + 8 + int.from_bytes(blob[pos : pos + 4], "big")
        kind = blob[pos + 4 : pos + 8]
        if end + 4 > len(blob) or kind in (b"IDAT", b"IEND"):
            break
        if kind == b"caBX":
            checksum = int.from_bytes(blob[end : end + 4], "big")
            return crc32(blob[pos + 4 : end]) == checksum and _is_store(blob[pos + 8 : end])
        pos = end + 4
    return False


def has_c2pa(blob: bytes) -> bool:
    """Recognize a C2PA manifest in JPEG APP11 or PNG caBX (C2PA 2.5, annex A.3)."""
    if blob.startswith(b"\xff\xd8"):
        return _jpeg(blob)
    if blob.startswith(b"\x89PNG\r\n\x1a\n"):
        return _png(blob)
    return False
